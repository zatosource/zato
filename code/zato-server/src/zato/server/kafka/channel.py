# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The consumers of the Kafka channels of the worker - one lane per partition, each invoking the services
# of its messages one after another and committing each message once it is resolved.

# stdlib
from dataclasses import dataclass
from json import loads
from logging import getLogger
from time import monotonic
from traceback import format_exc
from typing import NamedTuple

# gevent
from gevent import sleep, spawn
from gevent.queue import Queue

# Zato
from zato.common.api import HTTP_SOAP, KAFKA, PubSub, Workflow_Handler
from zato.common.audit_log.common import AuditBody, AuditEvent, AuditOutcome, AuditSource
from zato.common.pubsub.delivery import deliver_with_policy, DeliveryExhausted, DeliveryInterrupted, wait_between_rounds
from zato.common.pubsub.dlq import move_to_dlq
from zato.common.pubsub.outgoing import Attempts_None, build_envelope, decode_payload, encode_payload, InboundType, Key_Headers, \
    Key_Service
from zato.common.util.api import new_cid_server
from zato.common.util.retry import RetryPolicy
from zato.common.util.workflow_handler import get_business_key
from zato.server.queue_bridge.recv import build_channel_request, invoke_channel_service, parse_routing, Route, route_message

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from gevent import Greenlet
    from zato.common.typing_ import any_, anydict, anylist, anytuple, stranydict, strdict, strnone
    from zato.server.base.parallel import ParallelServer
    from zato.server.kafka.engine_client import KafkaEngineClient

    Greenlet = Greenlet
    KafkaEngineClient = KafkaEngineClient

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

_consumer = KAFKA.Consumer
_header = KAFKA.Header
_retry = HTTP_SOAP.Retry

# How long a lane waits after an error of the handling of a message itself
_error_sleep = PubSub.Delivery.Fetch_Error_Sleep

# Why a round of attempts was interrupted
Interrupt_Stopped = 'stopped'

# The payload of a tombstone, which has no value at all
_tombstone_payload = b''

# The value stored under the deduplication key of a delivered message
_dedup_value = '1'

# ################################################################################################################################
# ################################################################################################################################

lane_dict      = dict['anytuple', Queue]
greenlet_list  = list['Greenlet']
channel_dict   = dict[int, 'KafkaChannel']

# ################################################################################################################################
# ################################################################################################################################

class WorkflowStart(NamedTuple):
    """ How a Kafka channel starts a workflow - the field of a message whose value is the key of the start,
    or no field for the place of the message in its topic, and when the offset of the message is committed.
    """
    business_key: str
    offset_commit: str

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class ReceivedMessage:
    """ One message that the Kafka engine consumed for a channel.
    """
    channel_id: 'int'
    topic: 'str'
    partition: 'int'
    offset: 'int'
    payload: 'bytes'
    headers: 'strdict'

# ################################################################################################################################
# ################################################################################################################################

def _audit_kafka_attempt(
    server:'ParallelServer',
    cid:'str',
    service:'str',
    payload:'bytes',
    headers:'strdict',
    start:'float',
    outcome:'str',
    status:'str',
    ) -> 'None':
    """ Records one attempt at a Kafka channel's service - the channel is the object, the topic is the endpoint.
    """
    audit_log = server.service_audit_log

    if not audit_log:
        return

    data, _ = decode_payload(payload)
    duration_ms = int((monotonic() - start) * 1000)

    attrs = {
        _header.Topic: headers.get(_header.Topic, ''),
        _header.Partition: headers.get(_header.Partition, ''),
        _header.Offset: headers.get(_header.Offset, ''),
        Key_Service: service,
    }

    _ = audit_log.insert(
        AuditSource.Kafka_Channel,
        AuditEvent.Message_Received,
        headers.get(_header.Channel, ''),
        cid=cid,
        endpoint=headers.get(_header.Topic, ''),
        size=len(payload),
        outcome=outcome,
        status=status,
        duration_ms=duration_ms,
        attrs=attrs,
        bodies={AuditBody.Request: data},
    )

# ################################################################################################################################

def _workflow_input(payload:'bytes') -> 'any_':
    """ The input of a workflow started by a Kafka message - the parsed JSON of the message, or its text
    when the message is not JSON.
    """
    data, _ = decode_payload(payload)

    try:
        out = loads(data)
    except ValueError:
        out = data

    return out

# ################################################################################################################################

def get_workflow_start(config:'anydict') -> 'WorkflowStart':
    """ Returns how a Kafka channel starts the workflows that its messages are routed to.
    """
    out = WorkflowStart(config[Workflow_Handler.Key_Business_Key], config[Workflow_Handler.Key_Offset_Commit])
    return out

# ################################################################################################################################

def start_kafka_workflow(
    server:'ParallelServer',
    cid:'str',
    workflow:'str',
    payload:'bytes',
    headers:'strdict',
    start:'WorkflowStart',
    ) -> 'any_':
    """ Starts a workflow with a Kafka message, under the business key of the message or else under the topic,
    the partition and the offset of the message as the idempotency key, so that a repeated delivery of the message
    starts no second instance. A channel that commits the offset on completion waits until the instance ends,
    and an instance that does not complete fails the delivery.
    """
    workflow_input = _workflow_input(payload)

    # The key is the value of a field of the message ..
    if start.business_key:
        description = f'Kafka channel `{headers[_header.Channel]}`'
        key = get_business_key(workflow_input, start.business_key, description)

    # .. or the place of the message in its topic.
    else:
        topic = headers[_header.Topic]
        partition = headers[_header.Partition]
        offset = headers[_header.Offset]

        separator = Workflow_Handler.Key_Separator
        key = f'{topic}{separator}{partition}{separator}{offset}'

    if start.offset_commit == Workflow_Handler.Offset_Commit_On_Completion:
        responds = Workflow_Handler.Responds_Result
    else:
        responds = Workflow_Handler.Responds_Instance_ID

    request = {
        Workflow_Handler.Start_Key_Workflow_Name: workflow,
        Workflow_Handler.Start_Key_Key: key,
        Workflow_Handler.Start_Key_Input: workflow_input,
        Workflow_Handler.Start_Key_Responds: responds,
        Workflow_Handler.Start_Key_Open_Key_Prefix: '',
    }

    out = server.invoke(Workflow_Handler.Service_Start, request, cid=cid)
    return out

# ################################################################################################################################

def invoke_kafka_service(
    server:'ParallelServer',
    cid:'str',
    route:'Route',
    payload:'bytes',
    headers:'strdict',
    start_settings:'WorkflowStart',
    ) -> 'any_':
    """ One attempt at the service or the workflow a Kafka channel's message was routed to, recorded in the audit log
    under the message's cid, so that a replay from the DLQ lines up with the first attempts.
    """
    start = monotonic()

    # A message routed to a workflow is recorded under the service that starts it
    if route.workflow:
        service = Workflow_Handler.Service_Start
    else:
        service = route.service

    try:
        if route.workflow:
            out = start_kafka_workflow(server, cid, route.workflow, payload, headers, start_settings)
        else:
            out = invoke_channel_service(server, cid, service, payload, headers)
    except Exception as e:
        _audit_kafka_attempt(server, cid, service, payload, headers, start, AuditOutcome.Error, str(e))
        raise
    else:
        _audit_kafka_attempt(server, cid, service, payload, headers, start, AuditOutcome.OK, '')
        return out

# ################################################################################################################################

def invoke_channel_request(server:'ParallelServer', cid:'str', request:'stranydict') -> 'any_':
    """ Invokes the service of a stored channel message.
    """
    payload = encode_payload(request)

    route = Route(request[Key_Service], request[Workflow_Handler.Key_Workflow])
    start = WorkflowStart(request[Workflow_Handler.Key_Business_Key], request[Workflow_Handler.Key_Offset_Commit])

    out = invoke_kafka_service(server, cid, route, payload, request[Key_Headers], start)
    return out

# ################################################################################################################################
# ################################################################################################################################

class KafkaChannel:
    """ The lanes of one Kafka channel, one per partition, so that a message in its rounds delays its own partition only.
    """

    def __init__(self, server:'ParallelServer', engine:'KafkaEngineClient', config:'anydict') -> 'None':
        self.server = server
        self.engine = engine
        self.channel_id = config['id']

        self.config:'anydict' = {}
        self.routing:'anylist' = []
        self.policy:'RetryPolicy'
        self.update_config(config)

        self._is_stopped = False
        self._lanes:'lane_dict' = {}
        self._lane_greenlets:'greenlet_list' = []

# ################################################################################################################################

    def __repr__(self) -> 'str':
        return f'KafkaChannel({self.channel_id}/{self.config["name"]} at {hex(id(self))})'

# ################################################################################################################################

    def update_config(self, config:'anydict') -> 'None':
        """ Takes the channel's configuration, an edit applies from the next message on.
        """
        self.config = config
        self.policy = RetryPolicy.from_config(config, _retry)
        self.routing = parse_routing(config[_consumer.Field_Routing])

# ################################################################################################################################

    def stop(self) -> 'None':
        self._is_stopped = True

        for greenlet in self._lane_greenlets:
            greenlet.kill()

        self._lane_greenlets.clear()
        self._lanes.clear()

        logger.info('Kafka channel consumer stopped for `%s` (%s)', self.config['name'], self.channel_id)

# ################################################################################################################################

    def dispatch(self, message:'ReceivedMessage') -> 'None':
        """ Hands one message to the lane of its partition, starting the lane with the partition's first message.
        """
        lane_key = (message.topic, message.partition)

        if not (lane := self._lanes.get(lane_key)):
            lane = Queue()
            self._lanes[lane_key] = lane
            self._lane_greenlets.append(spawn(self._run_lane, lane))

        lane.put(message)

# ################################################################################################################################

    def _run_lane(self, lane:'Queue') -> 'None':
        """ Handles the messages of one lane, one after another, until stopped.
        """
        while not self._is_stopped:
            message = lane.get()
            self._handle_message(message)

# ################################################################################################################################

    def _handle_message(self, message:'ReceivedMessage') -> 'None':
        """ Handles one message until it is resolved, an error of the handling itself makes the message wait and go again.
        The first error is logged with its traceback, the ones that follow it as debug entries.
        """
        attempts_failed = 0
        position = f'{message.topic}/{message.partition}/{message.offset}'
        name = self.config['name']

        while not self._is_stopped:
            try:
                self._handle(message)

                if attempts_failed:
                    logger.info('Handled message `%s` of channel `%s` after %d failed attempts', position, name, attempts_failed)

                return

            except DeliveryInterrupted:
                return

            except Exception:
                if attempts_failed:
                    logger.debug('Could not handle message `%s` of channel `%s` again, e:`%s`', position, name, format_exc())
                else:
                    logger.warning('Could not handle message `%s` of channel `%s`, e:`%s`', position, name, format_exc())

                attempts_failed += 1
                sleep(_error_sleep)

# ################################################################################################################################

    def _should_continue(self) -> 'str':
        """ A round of attempts stops between two of them once the channel is stopped.
        """
        if self._is_stopped:
            out = Interrupt_Stopped
        else:
            out = ''

        return out

# ################################################################################################################################

    def _resolve(self, message:'ReceivedMessage') -> 'None':
        """ Marks a message as resolved, so that the engine commits its offset.
        """
        self.engine.commit(self.channel_id, message.topic, message.partition, message.offset)

# ################################################################################################################################

    def _handle(self, message:'ReceivedMessage') -> 'None':
        """ One message of a Kafka channel, from its arrival to its commit.
        """
        config = self.config
        channel_name = config['name']
        topic = message.topic
        partition = message.partition
        offset = message.offset
        payload = message.payload

        headers = message.headers
        headers[_header.Channel] = channel_name

        # A tombstone goes to the service only if the channel says so ..
        if headers[_header.Is_Tombstone] == _header.Is_Tombstone_True:
            if not config[_consumer.Field_Should_Deliver_Tombstones]:
                logger.info('Skipping tombstone from `%s` at %s/%s, channel `%s`', topic, partition, offset, channel_name)
                self._resolve(message)
                return

        # .. a message no rule and no service takes goes nowhere ..
        route = route_message(self.routing, config['service'], config['workflow'], topic, headers)

        if not route.has_handler():
            logger.info('Skipping message from `%s` at %s/%s, channel `%s` has no service or workflow for it',
                topic, partition, offset, channel_name)
            self._resolve(message)
            return

        # .. and a repeat of a message that was already delivered is not delivered again.
        dedup_key = self._get_dedup_key(headers)

        if dedup_key:
            if self.server.config_manager.cache_api.redis.exists(dedup_key):
                logger.info('Skipping duplicate from `%s` at %s/%s, channel `%s`, key `%s`',
                    topic, partition, offset, channel_name, dedup_key)
                self._resolve(message)
                return

        # Each message has a correlation id of its own.
        cid = new_cid_server()

        # How a workflow is started goes with the message, so that a replay from the DLQ starts it the same way.
        start = get_workflow_start(config)

        request = build_channel_request(route, payload, headers)
        request[Workflow_Handler.Key_Business_Key] = start.business_key
        request[Workflow_Handler.Key_Offset_Commit] = start.offset_commit

        def attempt() -> 'None':
            _ = invoke_kafka_service(self.server, cid, route, payload, headers, start)

        # The rounds go on until the message is delivered or moved to the DLQ.
        while not self._is_stopped:

            try:
                deliver_with_policy(self.policy, Attempts_None, cid, channel_name, attempt, self._should_continue)

            except DeliveryExhausted as e:

                envelope = build_envelope(InboundType.KAFKA, self.channel_id, channel_name, cid, e.attempts, request)

                source = {
                    _header.Topic: topic,
                    _header.Partition: partition,
                    _header.Offset: offset,
                }

                if move_to_dlq(self.server, cid, envelope, e, source_topic=topic, source=source):
                    self._resolve(message)
                    return

                logger.warning('Message from `%s` at %s/%s of channel `%s` failed, cid `%s`, next round in %ss: %s',
                    topic, partition, offset, channel_name, cid, PubSub.Delivery.Retry_Round_Wait, e.error)

                wait_between_rounds()

            else:
                if dedup_key:
                    dedup_ttl = self._get_dedup_ttl()
                    _ = self.server.config_manager.cache_api.redis.set(dedup_key, _dedup_value, ex=dedup_ttl)

                self._resolve(message)
                return

# ################################################################################################################################

    def _get_dedup_key(self, headers:'strdict') -> 'strnone':
        """ The Redis key of this message once delivered, or None for a channel without deduplication
        or a message without the header.
        """
        dedup_header = self.config[_consumer.Field_Dedup_Header]

        if not dedup_header:
            return None

        if dedup_header not in headers:
            return None

        out = f'{_consumer.Dedup_Key_Prefix}{self.channel_id}:{headers[dedup_header]}'
        return out

# ################################################################################################################################

    def _get_dedup_ttl(self) -> 'int':
        """ How long a delivered message's dedup value is kept, in seconds.
        """
        out = self.config[_consumer.Field_Dedup_TTL]
        return out

# ################################################################################################################################
# ################################################################################################################################

class KafkaChannelConsumers:
    """ The consumers of every Kafka channel of the worker, by channel ID.
    """

    def __init__(self, server:'ParallelServer', engine:'KafkaEngineClient') -> 'None':
        self.server = server
        self.engine = engine
        self._channels:'channel_dict' = {}

# ################################################################################################################################

    def start(self, config:'anydict') -> 'None':
        """ Starts the consumer of one channel, replacing the one it may already have.
        """
        channel_id = config['id']

        if channel := self._channels.pop(channel_id, None):
            channel.stop()

        channel = KafkaChannel(self.server, self.engine, config)
        self._channels[channel_id] = channel

        logger.info('Kafka channel consumer started for `%s` (%s)', config['name'], channel_id)

# ################################################################################################################################

    def update(self, config:'anydict') -> 'None':
        """ Gives one channel's consumer the edited configuration, starting the consumer if the channel did not have one.
        """
        if channel := self._channels.get(config['id']):
            channel.update_config(config)
        else:
            self.start(config)

# ################################################################################################################################

    def stop(self, channel_id:'int') -> 'None':
        """ Stops the consumer of one channel.
        """
        if channel := self._channels.pop(channel_id, None):
            channel.stop()

# ################################################################################################################################

    def stop_all(self) -> 'None':
        for channel_id in list(self._channels):
            self.stop(channel_id)

# ################################################################################################################################

    def get_channel_ids(self) -> 'anylist':
        """ The IDs of the channels that have a consumer.
        """
        out = list(self._channels)
        return out

# ################################################################################################################################

    def dispatch(self, message:'ReceivedMessage') -> 'None':
        """ Hands one message to the consumer of its channel.
        """
        if channel := self._channels.get(message.channel_id):
            channel.dispatch(message)

        # A message of a channel deleted in the meantime is not committed.
        else:
            logger.info('Dropping message `%s/%s/%s` of channel %s which has no consumer',
                message.topic, message.partition, message.offset, message.channel_id)

# ################################################################################################################################
# ################################################################################################################################

def new_received_message(
    channel_id:'int',
    topic:'str',
    partition:'int',
    offset:'int',
    payload:'bytes | None',
    headers:'strdict',
    ) -> 'ReceivedMessage':
    """ A message out of the event that the engine hands over for it.
    """
    if payload is None:
        payload = _tombstone_payload

    out = ReceivedMessage()
    out.channel_id = channel_id
    out.topic = topic
    out.partition = partition
    out.offset = offset
    out.payload = payload
    out.headers = headers

    return out

# ################################################################################################################################
# ################################################################################################################################
