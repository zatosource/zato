# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The server's listeners for the IBM MQ channels the queue bridge consumes, and the helpers that channels
# of all the transports invoke their services with.

# stdlib
from base64 import b64decode
from json import dumps, loads
from logging import getLogger
from time import monotonic
from traceback import format_exc
from typing import NamedTuple

# gevent
from gevent import sleep, spawn
from gevent.queue import Queue

# Zato
from zato.common.api import DATA_FORMAT, KAFKA, PubSub, Workflow_Handler
from zato.common.pubsub.outgoing import decode_payload, Key_Data, Key_Headers, Key_Is_Base64, Key_Service
from zato.common.typing_ import cast_
from zato.common.util.api import new_cid_server
from zato.common.worker_slot import is_worker_process
from zato.server.queue_bridge.client import get_recv_stream

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from redis import Redis
    from zato.common.typing_ import any_, anydict, anylist, anynone, anytuple, stranydict, strdict, strnone
    from zato.server.base.parallel import ParallelServer

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

_routing = KAFKA.Routing

# The consumer group and consumer every channel listener reads its stream as
Group_Name = 'server-recv'
Consumer_Name = 'server-recv-0'

# The stream ids of pending entries and of new ones
Read_Pending = '0'
Read_New = '>'

# How many entries one read brings back and how long it blocks, in milliseconds
Read_Count = 10
Read_Block_Ms = 1000

# How long the listener waits after an error
_error_sleep = PubSub.Delivery.Fetch_Error_Sleep

# How often, at most, a failing listener logs a reminder, in seconds
_error_log_interval = 60.0

# ################################################################################################################################
# ################################################################################################################################

class Route(NamedTuple):
    """ The handler that a message of a channel goes to, exactly one of a service and a workflow,
    or neither for a message that no rule and no handler of the channel takes.
    """
    service: str
    workflow: str

    def has_handler(self) -> 'bool':
        """ Returns whether the route names a service or a workflow.
        """
        out = bool(self.service) or bool(self.workflow)
        return out

# ################################################################################################################################
# ################################################################################################################################

def build_channel_request(route:'Route', payload:'bytes', headers:'strdict') -> 'stranydict':
    """ The request part of a channel message's envelope.
    """
    data, is_base64 = decode_payload(payload)

    out = {
        Key_Service: route.service,
        Workflow_Handler.Key_Workflow: route.workflow,
        Key_Data: data,
        Key_Is_Base64: is_base64,
        Key_Headers: headers,
    }

    return out

# ################################################################################################################################

def invoke_channel_service(server:'ParallelServer', cid:'str', service:'str', payload:'bytes', headers:'strdict') -> 'any_':
    """ Invokes the service a channel's message was routed to, the headers are what the service reads as self.request.headers.
    """
    request_ctx = {'zato.request.headers': headers}
    out = server.invoke(service, payload, data_format=DATA_FORMAT.JSON, request_ctx=request_ctx, cid=cid)

    return out

# ################################################################################################################################

def parse_routing(value:'strnone') -> 'anylist':
    """ The routing rules of a channel as a list, out of the stored JSON text.
    """
    if not value:
        return []

    out = loads(value)
    return out

# ################################################################################################################################

def route_message(
    rules:'anylist',
    default_service:'str',
    default_workflow:'str',
    topic:'str',
    headers:'strdict',
    ) -> 'Route':
    """ The service or the workflow a message goes to - the first rule it matches picks it,
    otherwise the channel's own handler.
    """
    for rule in rules:

        rule_topic = rule[_routing.Key_Topic]
        if rule_topic and rule_topic != topic:
            continue

        header_name = rule[_routing.Key_Header_Name]
        if header_name:

            if header_name not in headers:
                continue

            header_value = rule[_routing.Key_Header_Value]
            if header_value and headers[header_name] != header_value:
                continue

        out = Route(rule[_routing.Key_Service], rule[_routing.Key_Workflow])
        return out

    out = Route(default_service, default_workflow)
    return out

# ################################################################################################################################
# ################################################################################################################################

class ChannelListener:
    """ One greenlet reading the recv stream of one IBM MQ channel the queue bridge consumes, and one greenlet
    handling its entries in the order they were read in.
    """

    def __init__(self, server:'ParallelServer', config:'anydict') -> 'None':
        self.server = server
        self.channel_id = config['id']
        self.stream = get_recv_stream(self.channel_id)
        self.config = config

        self.redis:'Redis' = server._queue_bridge.new_redis_conn()
        self._greenlet:'anynone' = None
        self._lane_greenlet:'anynone' = None
        self._lane = Queue()
        self._is_stopped = False

# ################################################################################################################################

    def __repr__(self) -> 'str':
        return f'ChannelListener({self.channel_id}/{self.config["name"]} at {hex(id(self))})'

# ################################################################################################################################

    def update_config(self, config:'anydict') -> 'None':
        """ Takes the channel's configuration, an edit applies from the next message on.
        """
        self.config = config

# ################################################################################################################################

    def ensure_group(self) -> 'None':
        """ Creates the stream and its consumer group, from the stream's start.
        """
        self.server._queue_bridge.ensure_stream_group(self.redis, self.stream, Group_Name, Read_Pending)

# ################################################################################################################################

    def start(self) -> 'None':
        self.ensure_group()
        self._lane_greenlet = spawn(self._run_lane)
        self._greenlet = spawn(self._loop)
        logger.info('Channel listener started for `%s` (%s), stream `%s`', self.config['name'], self.channel_id, self.stream)

# ################################################################################################################################

    def stop(self) -> 'None':
        self._is_stopped = True

        if self._greenlet:
            self._greenlet.kill()
            self._greenlet = None

        if self._lane_greenlet:
            self._lane_greenlet.kill()
            self._lane_greenlet = None

        logger.info('Channel listener stopped for `%s` (%s)', self.config['name'], self.channel_id)

# ################################################################################################################################

    def delete_stream(self) -> 'None':
        """ Removes the channel's stream.
        """
        try:
            _ = self.redis.delete(self.stream)
        except Exception:
            logger.warning('Could not delete stream `%s`: %s', self.stream, format_exc())

# ################################################################################################################################

    def _loop(self) -> 'None':
        """ Reads the stream until stopped - first the pending entries, then new ones.
        """
        read_id = Read_Pending

        error_since = 0.0
        last_logged = 0.0

        while not self._is_stopped:
            try:
                result = cast_('anylist', self.redis.xreadgroup(
                    groupname=Group_Name,
                    consumername=Consumer_Name,
                    streams={self.stream: read_id},
                    count=Read_Count,
                    block=Read_Block_Ms,
                ))

                if error_since:
                    logger.info('Channel listener recovered for `%s` (%s)', self.config['name'], self.channel_id)
                    error_since = 0.0

                # No pending entries are left, read new ones from now on ..
                if read_id != Read_New:
                    if not self._has_entries(result):
                        read_id = Read_New
                        continue

                    # .. otherwise, the next read of the pending entries starts after the last entry of this one.
                    read_id = self._get_last_id(result)

                if not result:
                    continue

                for _stream_name, messages in result:
                    for msg_id, fields in messages:

                        if self._is_stopped:
                            return

                        self._lane.put((msg_id, fields))

            except Exception as exc:
                error_since, last_logged = self._on_read_error(exc, error_since, last_logged)
                sleep(_error_sleep)

# ################################################################################################################################

    def _run_lane(self) -> 'None':
        """ Handles the entries one after another, until stopped.
        """
        while not self._is_stopped:
            msg_id, fields = self._lane.get()
            self._handle_entry(msg_id, fields)

# ################################################################################################################################

    def _has_entries(self, result:'any_') -> 'bool':
        """ Whether a read brought any entries back.
        """
        if not result:
            return False

        for _stream_name, messages in result:
            if messages:
                return True

        return False

# ################################################################################################################################

    def _get_last_id(self, result:'any_') -> 'str':
        """ The ID of the last entry that a read of the stream brought back, the read is of this one stream only.
        """
        _stream_name, messages = result[0]
        out = messages[-1][0]

        return out

# ################################################################################################################################

    def _on_read_error(self, exc:'Exception', error_since:'float', last_logged:'float') -> 'anytuple':
        """ A missing stream or group is recreated. Any other error logs the full traceback when the condition starts,
        then a one-line reminder at most once a minute.
        """
        now = monotonic()
        error_text = str(exc)
        is_missing_group = 'NOGROUP' in error_text
        name = self.config['name']

        if not error_since:
            error_since = now
            last_logged = now
            if is_missing_group:
                logger.info('Recreating stream and group for channel `%s` (%s): %s', name, self.channel_id, error_text)
            else:
                logger.warning('Error in channel listener `%s` (%s): %s', name, self.channel_id, format_exc())

        elif now - last_logged >= _error_log_interval:
            last_logged = now
            elapsed = int(now - error_since)
            logger.info('Channel listener `%s` (%s) still failing after %ss: %s', name, self.channel_id, elapsed, exc)

        if is_missing_group:
            try:
                self.ensure_group()
            except Exception:
                pass

        out = (error_since, last_logged)
        return out

# ################################################################################################################################

    def _handle_entry(self, msg_id:'str', fields:'strdict') -> 'None':
        """ Handles one entry until it is resolved, an error of the handling itself makes the entry wait and go again.
        The first error is logged with its traceback, the ones that follow it as debug entries.
        """
        attempts_failed = 0

        while not self._is_stopped:
            try:
                self._handle_ibm_mq(msg_id, fields)

                if attempts_failed:
                    logger.info('Handled entry `%s` of `%s` after %d failed attempts', msg_id, self.stream, attempts_failed)

                return

            except Exception:
                if attempts_failed:
                    logger.debug('Could not handle entry `%s` of `%s` again, e:`%s`', msg_id, self.stream, format_exc())
                else:
                    logger.warning('Could not handle entry `%s` of `%s`, e:`%s`', msg_id, self.stream, format_exc())

                attempts_failed += 1
                sleep(_error_sleep)

# ################################################################################################################################

    def _ack(self, msg_id:'str') -> 'None':
        _ = self.redis.xack(self.stream, Group_Name, msg_id)

# ################################################################################################################################

    def _handle_ibm_mq(self, msg_id:'str', fields:'strdict') -> 'None':
        """ One message of an IBM MQ channel - invoked once.
        """
        service_name = fields['service']
        payload = b64decode(fields['payload'])
        headers = loads(fields['headers'])

        try:
            response = invoke_channel_service(self.server, new_cid_server(), service_name, payload, headers)

            # The response goes back to the reply-to queue, if there is one.
            reply_to_queue = fields['reply_to_queue']
            if reply_to_queue and response:
                if isinstance(response, bytes):
                    reply_data = response
                elif isinstance(response, str):
                    reply_data = response.encode('utf8')
                else:
                    reply_data = dumps(response).encode('utf8')

                _ = self.server._queue_bridge.send_reply(
                    fields['channel_name'],
                    reply_to_queue,
                    fields['reply_to_queue_manager'],
                    fields['message_id'],
                    reply_data,
                )

        except Exception:
            logger.warning('Could not invoke `%s` for IBM MQ channel `%s`, e:`%s`',
                service_name, fields['channel_name'], format_exc())

        self._ack(msg_id)

# ################################################################################################################################
# ################################################################################################################################

class ChannelListeners:
    """ The listeners of every IBM MQ channel the queue bridge consumes, by channel id.
    """

    def __init__(self, server:'ParallelServer') -> 'None':
        self.server = server
        self._listeners:'anydict' = {}

# ################################################################################################################################

    def start(self, config:'anydict') -> 'None':
        """ Starts the listener of one channel, replacing the one it may already have. The worker runs the listeners
        and the config process does not, so that each entry of a recv stream is handled once.
        """
        if not is_worker_process():
            return

        channel_id = config['id']

        if listener := self._listeners.pop(channel_id, None):
            listener.stop()

        listener = ChannelListener(self.server, config)
        self._listeners[channel_id] = listener
        listener.start()

# ################################################################################################################################

    def update(self, config:'anydict') -> 'None':
        """ Gives one channel's listener the edited configuration, starting the listener if the channel did not have one.
        """
        channel_id = config['id']

        if listener := self._listeners.get(channel_id):
            listener.update_config(config)
        else:
            self.start(config)

# ################################################################################################################################

    def stop(self, channel_id:'int', *, needs_stream_delete:'bool'=False) -> 'None':
        """ Stops the listener of one channel.
        """
        if listener := self._listeners.pop(channel_id, None):
            listener.stop()

            if needs_stream_delete:
                listener.delete_stream()

# ################################################################################################################################

    def stop_all(self) -> 'None':
        for channel_id in list(self._listeners):
            self.stop(channel_id)

# ################################################################################################################################

    def sync(self, configs:'anylist') -> 'None':
        """ Makes the listeners match a full list of channels - after a config reload, a channel that is new
        gets a listener, one that is known gets the configuration it has now and one that is gone is stopped.
        """
        current_ids = set()

        for config in configs:
            current_ids.add(config['id'])
            self.update(config)

        for channel_id in list(self._listeners):
            if channel_id not in current_ids:
                self.stop(channel_id)

# ################################################################################################################################
# ################################################################################################################################
