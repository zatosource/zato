# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from base64 import b64decode, b64encode
from dataclasses import dataclass
from json import dumps
from logging import getLogger
from traceback import format_exc

# SQLAlchemy
from sqlalchemy.exc import DBAPIError

# Zato
from zato.common.api import HTTP_SOAP, PubSub, URL_TYPE
from zato.common.db_env.errors import is_transient
from zato.common.db_env.outage import OutageTracker
from zato.common.facade import PubSubFacade
from zato.common.pubsub.delivery import deliver_with_policy, DeliveryExhausted, SendRejected
from zato.common.pubsub.util import validate_topic_name
from zato.common.util.api import new_msg_id
from zato.common.util.retry import RetryPolicy
from zato.common.util.time_ import utcnow

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.pubsub.sql.backend import PublishResult
    from zato.common.typing_ import any_, anytuple, callable_, strcalldict, stranydict, strdict, strset
    from zato.server.base.parallel import ParallelServer

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# The messages that cannot be queued while the pub/sub database is unavailable
_outage = OutageTracker('Outgoing queue')

strpagedict = dict[str, 'OutgoingPage']

_topic_prefix   = PubSub.Outgoing.Topic_Prefix
_sub_key_prefix = PubSub.Outgoing.Sub_Key_Prefix

_retry = HTTP_SOAP.Retry

# The queue delivers by priority first, so every message it stores has the same one
_queue_priority = PubSub.Message.Priority_Default

Direction_In  = PubSub.Direction.In
Direction_Out = PubSub.Direction.Out

# The keys of the envelope a queue stores
Key_Conn_Type       = 'conn_type'
Key_Conn_ID         = 'conn_id'
Key_Conn_Name       = 'conn_name'
Key_CID             = 'cid'
Key_Msg_ID          = 'msg_id'
Key_Pub_Time        = 'pub_time_iso'
Key_Attempts        = 'attempts'
Key_DLQ_Rounds      = 'dlq_rounds'
Key_DLQ_Rule_Rounds = 'dlq_rule_rounds'
Key_Request         = 'request'

# The keys of the request part - an HTTP type stores a method, a SOAP type an operation, a FHIR type a method and a path,
# a Kafka type a key and a partition, a Kafka channel a service, an HTTP channel a service with the request it received
Key_Method    = 'method'
Key_Operation = 'operation'
Key_Path      = 'path'
Key_Data      = 'data'
Key_Headers   = 'headers'
Key_Params    = 'params'
Key_Key          = 'key'
Key_Partition    = 'partition'
Key_Is_Tombstone = 'is_tombstone'
Key_Service      = 'service'
Key_Data_Format  = 'data_format'
Key_Path_Params  = 'path_params'
Key_Transport    = 'transport'

# Whether the data is base64 text
Key_Is_Base64 = 'is_base64'

Attempts_None = 0
Attempts_Direct = 1

DLQ_Rounds_None = 0

# Delivery handlers, by connection type
delivery_handlers:'strcalldict' = {}

# Connection locators, by connection type
conn_locators:'strcalldict' = {}

# Retry policy builders, by connection type
retry_policy_builders:'strcalldict' = {}

# DLQ settings readers, by connection type
dlq_settings_readers:'strcalldict' = {}

# What the delivery page shows of each connection type
page_descriptions:'strpagedict' = {}

# Connection types whose queue topics write no pub/sub audit events
audit_disabled_conn_types:'strset' = set()

# The direction of each connection type
conn_directions:'strdict' = {}

# Connection types that have a DLQ but no queue of their own
queue_less_conn_types:'strset' = set()

# The Ace modes a message's body is shown in
Body_Mode_JSON = 'json'
Body_Mode_XML  = 'xml'
Body_Mode_HL7  = 'hl7'
Body_Mode_Text = 'text'

_json_openers = ('{', '[')
_xml_opener   = '<'
_hl7_opener   = 'MSH|'

# ################################################################################################################################
# ################################################################################################################################

class OutgoingType:
    """ The kinds of outgoing connection that can be published to.
    """
    REST = 'rest'
    SOAP = 'soap'
    FHIR = 'fhir'
    MLLP = 'mllp'
    SFTP = 'sftp'
    SMB = 'smb'
    FTP = 'ftp'
    KAFKA = 'kafka'

# ################################################################################################################################

class InboundType:
    """ The kinds of channel whose failed messages have a DLQ.
    """
    KAFKA = 'kafka-channel'
    REST  = 'rest-channel'
    SOAP  = 'soap-channel'

# Which kind of outgoing connection an HTTP/SOAP connection is, by its transport
http_soap_outgoing_types = {
    URL_TYPE.PLAIN_HTTP: OutgoingType.REST,
    URL_TYPE.SOAP: OutgoingType.SOAP,
}

# Which kind of channel an HTTP/SOAP channel is, by its transport
http_soap_inbound_types = {
    URL_TYPE.PLAIN_HTTP: InboundType.REST,
    URL_TYPE.SOAP: InboundType.SOAP,
}

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class OutgoingInvoker:
    """ The invoke dialog of one connection type's list page, which the delivery page opens on a message's destination.
    """

    # Where the dialog posts to, the connection's id and a slash follow
    url_prefix: 'str'

    # What the dialog knows the connection as
    connection: 'str'

    # What the history of one connection's invocations is stored under, the connection's id follows
    history_key_prefix: 'str'

    # (request) -> the dialog's options that are the message's own, e.g. its method and query string
    options: 'callable_'

# ################################################################################################################################

@dataclass(init=False)
class OutgoingPage:
    """ What the delivery page shows of one connection type's messages.
    """

    # (wrapper, request) -> the text of the Destination column
    destination: 'callable_'

    # (request) -> the request facts of the details window, each a label and a value, the value a string or a dict
    details_facts: 'callable_'

    # (request) -> the mode the body is shown in
    body_mode: 'callable_'

    # None for a type whose list page has no invoke dialog
    invoker: 'OutgoingInvoker | None' = None

# ################################################################################################################################

def detect_body_mode(data:'str') -> 'str':
    """ The mode a body is shown in, by what it opens with.
    """
    text = data.lstrip()

    if text.startswith(_json_openers):
        out = Body_Mode_JSON

    elif text.startswith(_xml_opener):
        out = Body_Mode_XML

    elif text.startswith(_hl7_opener):
        out = Body_Mode_HL7

    else:
        out = Body_Mode_Text

    return out

# ################################################################################################################################

def invoker_to_dict(invoker:'OutgoingInvoker | None', request:'stranydict | None'=None) -> 'stranydict | None':
    """ An invoker as the page's script receives it, with the options of one message when there is a message.
    """
    if invoker:
        out = {
            'url_prefix': invoker.url_prefix,
            'connection': invoker.connection,
            'history_key_prefix': invoker.history_key_prefix,
        }

        if request:
            out['options'] = invoker.options(request)
    else:
        out = None

    return out

# ################################################################################################################################
# ################################################################################################################################

def get_outgoing_topic_name(conn_type:'str', conn_name:'str') -> 'str':
    """ The name of the topic in front of one outgoing connection.
    """
    out = f'{_topic_prefix}{conn_type}.{conn_name}'
    out = out.lower()

    validate_topic_name(out)

    return out

# ################################################################################################################################

def get_outgoing_sub_key(conn_type:'str', conn_id:'int') -> 'str':
    """ The sub key of the queue in front of one outgoing connection.
    """
    out = f'{_sub_key_prefix}{conn_type}.{conn_id}'
    return out

# ################################################################################################################################

def parse_outgoing_sub_key(sub_key:'str') -> 'anytuple':
    """ Turns a sub key back into the connection type and connection id it was built from.
    """
    remainder = sub_key[len(_sub_key_prefix):]
    conn_type, _, conn_id = remainder.rpartition('.')

    out = (conn_type, int(conn_id))
    return out

# ################################################################################################################################

def get_outgoing_sub_config(sub_key:'str', topic_name:'str') -> 'stranydict':
    """ The push subscription that puts one outgoing connection's queue in front of the delivery service.
    """
    out = {
        'sub_key': sub_key,
        'topic_name': topic_name,
        'push_type': PubSub.Push_Type.Service,
        'push_service_name': PubSub.Outgoing.Delivery_Service,
        'rest_push_endpoint_id': None,
        'push_batch_size': PubSub.Delivery.Push_Batch_Size_Default,
    }

    return out

# ################################################################################################################################

def register_outgoing_conn_type(
    conn_type:'str',
    locator:'callable_',
    handler:'callable_',
    *,
    is_audit_log_active:'bool'=True,
    retry_policy:'callable_ | None'=None,
    dlq_settings:'callable_ | None'=None,
    page:'OutgoingPage | None'=None,
    direction:'str'=Direction_Out,
    has_queue:'bool'=True,
    ) -> 'None':
    """ Registers one type of connection with its locator, handler, retry policy, DLQ settings and what
    the delivery page shows of its messages.
    """
    conn_locators[conn_type] = locator
    delivery_handlers[conn_type] = handler
    conn_directions[conn_type] = direction

    if not has_queue:
        queue_less_conn_types.add(conn_type)

    if retry_policy:
        retry_policy_builders[conn_type] = retry_policy

    if dlq_settings:
        dlq_settings_readers[conn_type] = dlq_settings

    if page:
        page_descriptions[conn_type] = page

    if not is_audit_log_active:
        audit_disabled_conn_types.add(conn_type)

# ################################################################################################################################

def get_direction(conn_type:'str') -> 'str':
    """ The direction of one connection type.
    """
    out = conn_directions[conn_type]
    return out

# ################################################################################################################################

def is_inbound(conn_type:'str') -> 'bool':
    """ Whether one connection type is a channel.
    """
    out = get_direction(conn_type) == Direction_In
    return out

# ################################################################################################################################

def has_queue(conn_type:'str') -> 'bool':
    """ Whether one connection type has a queue of its own in front of its deliveries.
    """
    out = conn_type not in queue_less_conn_types
    return out

# ################################################################################################################################

def decode_payload(payload:'bytes') -> 'anytuple':
    """ A message's payload as the text an envelope stores and whether that text is base64.
    """
    try:
        out = (payload.decode('utf8'), False)
    except UnicodeDecodeError:
        out = (b64encode(payload).decode('ascii'), True)

    return out

# ################################################################################################################################

def encode_payload(request:'stranydict') -> 'bytes':
    """ The bytes a service is invoked with, out of what an envelope stores.
    """
    data = request[Key_Data]

    if request[Key_Is_Base64]:
        out = b64decode(data)
    else:
        out = data.encode('utf8')

    return out

# ################################################################################################################################

def get_page_description(conn_type:'str') -> 'OutgoingPage':
    """ What the delivery page shows of one connection type's messages, raising for a type that has no page.
    """
    page = page_descriptions.get(conn_type)

    if not page:
        raise Exception(f'No delivery page for outgoing connection type `{conn_type}`')

    out = page
    return out

# ################################################################################################################################

def get_dlq_settings(conn_type:'str', wrapper:'any_') -> 'stranydict | None':
    """ The DLQ settings of one connection, or None for a type that has no DLQ.
    """
    reader = dlq_settings_readers.get(conn_type)

    if reader:
        out = reader(wrapper)
    else:
        out = None

    return out

# ################################################################################################################################

def is_dlq_active(conn_type:'str', wrapper:'any_') -> 'bool':
    """ Whether one connection's DLQ switch is on.
    """
    settings = get_dlq_settings(conn_type, wrapper)

    if settings:
        out = settings[HTTP_SOAP.DLQ.Field_Use_DLQ]
    else:
        out = False

    return out

# ################################################################################################################################

def get_retry_policy(conn_type:'str', wrapper:'any_') -> 'RetryPolicy':
    """ The retry policy of one connection, or the default one for a type that has none.
    """
    builder = retry_policy_builders.get(conn_type)

    if builder:
        out = builder(wrapper)
    else:
        out = RetryPolicy.from_config({}, _retry)

    return out

# ################################################################################################################################

def find_outgoing_conn(server:'ParallelServer', conn_type:'str', conn_id:'int') -> 'anytuple':
    """ One outgoing connection by its id, as its current name and its wrapper, or None if there is no such connection.
    """
    locator = conn_locators.get(conn_type)

    if not locator:
        raise Exception(f'No locator for outgoing connection type `{conn_type}`')

    out = locator(server, conn_id)
    return out

# ################################################################################################################################

def locate_outgoing_conn(server:'ParallelServer', conn_type:'str', conn_id:'int', conn_name:'str'='') -> 'anytuple':
    """ One outgoing connection by its id, as its current name and its wrapper, raising if there is no such connection.
    """
    out = find_outgoing_conn(server, conn_type, conn_id)

    if not out:
        raise Exception(f'No outgoing {conn_type} connection with id `{conn_id}` (`{conn_name}`)')

    return out

# ################################################################################################################################
# ################################################################################################################################

def deliver_envelope(server:'ParallelServer', cid:'str', envelope:'stranydict') -> 'None':
    """ Delivers one envelope to its outgoing connection under the connection's retry policy, raising DeliveryExhausted
    when the round ran out of attempts.
    """
    conn_type = envelope[Key_Conn_Type]
    conn_id = envelope[Key_Conn_ID]
    conn_name = envelope[Key_Conn_Name]
    request = envelope[Key_Request]

    # The message travels under the correlation id of the service that sent it
    if envelope[Key_CID]:
        cid = envelope[Key_CID]

    _, wrapper = locate_outgoing_conn(server, conn_type, conn_id, conn_name)
    handler = delivery_handlers[conn_type]
    policy = get_retry_policy(conn_type, wrapper)

    def attempt() -> 'None':
        handler(server, cid, wrapper, request)

    deliver_with_policy(policy, envelope[Key_Attempts], cid, conn_name, attempt)

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class SendResult:
    """ What a send with the queue switch on comes back with.
    """

    # The direct attempt was accepted
    is_ok: 'bool' = False

    # The message is in the queue
    is_in_queue: 'bool' = False

    # The message is in the connection's DLQ
    is_in_dlq: 'bool' = False

    # The message's id in the queue or in the DLQ
    msg_id: 'str' = ''

    # The endpoint's response, if there was one
    response: 'any_' = None

    # Why the message is not delivered
    error: 'str' = ''

    # The endpoint said the message itself is wrong, so it was not queued and the response is its answer
    is_rejected: 'bool' = False

# ################################################################################################################################
# ################################################################################################################################

def build_envelope(
    conn_type:'str',
    conn_id:'int',
    conn_name:'str',
    cid:'str',
    attempts:'int',
    request:'stranydict',
    *,
    dlq_rounds:'int'=DLQ_Rounds_None,
    dlq_rule_rounds:'int'=DLQ_Rounds_None,
) -> 'stranydict':
    """ The envelope the queue stores for one message.
    """
    out = {
        Key_Conn_Type: conn_type,
        Key_Conn_ID: conn_id,
        Key_Conn_Name: conn_name,
        Key_CID: cid,
        Key_Msg_ID: new_msg_id(),
        Key_Pub_Time: utcnow().isoformat(),
        Key_Attempts: attempts,
        Key_DLQ_Rounds: dlq_rounds,
        Key_DLQ_Rule_Rounds: dlq_rule_rounds,
        Key_Request: request,
    }

    return out

# ################################################################################################################################
# ################################################################################################################################

class OutgoingPublisher:
    """ Publishes messages to the topic in front of one outgoing connection.
    """

    def __init__(self, server:'ParallelServer', conn_type:'str', conn_id:'int') -> 'None':
        self.server = server
        self.conn_type = conn_type
        self.conn_id = conn_id
        self.sub_key = get_outgoing_sub_key(conn_type, conn_id)

        # Publications are recorded under the delivery service
        self.pubsub = PubSubFacade(server, PubSub.Outgoing.Delivery_Service)

# ################################################################################################################################

    def __repr__(self) -> 'str':
        return f'OutgoingPublisher({self.conn_type}/{self.conn_id} at {hex(id(self))})'

# ################################################################################################################################

    def publish(self, data:'any_'='', **kwargs:'any_') -> 'PublishResult':
        """ Queues one message for delivery to the connection.
        """

        # Handlers are given the payload as a string
        if not isinstance(data, str):
            data = dumps(data)

        request = {
            Key_Data: data,
        }

        out = self.publish_request('', Attempts_None, request, **kwargs)
        return out

# ################################################################################################################################

    def publish_request(
        self,
        cid:'str',
        attempts:'int',
        request:'stranydict',
        *,
        dlq_rounds:'int'=DLQ_Rounds_None,
        dlq_rule_rounds:'int'=DLQ_Rounds_None,
        **kwargs:'any_',
        ) -> 'PublishResult':
        """ Queues one request for delivery to the connection.
        """
        config_manager = self.server.config_manager

        # Under the connection's publish lock, a rename happens entirely before or entirely after this publication
        with config_manager.get_outgoing_publish_lock(self.conn_type, self.conn_id):

            topic_name, conn_name = config_manager.ensure_outgoing_subscription(self.conn_type, self.conn_id)
            envelope = build_envelope(self.conn_type, self.conn_id, conn_name, cid, attempts, request,
                dlq_rounds=dlq_rounds, dlq_rule_rounds=dlq_rule_rounds)

            # The queue stores the message under the id and the time the envelope contains
            msg_id = envelope[Key_Msg_ID]
            kwargs['msg_id'] = msg_id
            kwargs['pub_time'] = envelope[Key_Pub_Time]
            kwargs['priority'] = _queue_priority

            envelope = dumps(envelope)

            # The depth is raised before the write, or a concurrent send overtakes this message
            depth = config_manager.outgoing_queue_depth
            depth.raise_(self.sub_key)

            if cid:
                kwargs['cid'] = cid

            try:
                pubsub = self.pubsub
                out = pubsub.publish(topic_name, envelope, **kwargs)

            except Exception:
                depth.lower(self.sub_key, 1)
                raise

        # The envelope's id, whichever backend the queue has
        out.msg_id = msg_id

        return out

# ################################################################################################################################

    def send_or_queue(self, cid:'str', request:'stranydict', attempt:'callable_') -> 'SendResult':
        """ Makes the direct attempt if the queue is empty, otherwise or on a rejection queues the message, unless
        the connection has no retries. Never raises.
        """
        config_manager = self.server.config_manager

        # Under the connection's publish lock, one direct attempt at a time reads the depth and either completes
        # or queues its message before the next send reads it
        with config_manager.get_outgoing_publish_lock(self.conn_type, self.conn_id):
            out = self._send_or_queue(cid, request, attempt)

        return out

# ################################################################################################################################

    def _send_or_queue(self, cid:'str', request:'stranydict', attempt:'callable_') -> 'SendResult':
        """ The body of send_or_queue, run under the connection's publish lock.
        """
        out = SendResult()

        depth = self.server.config_manager.outgoing_queue_depth

        # The queue is empty, so the direct attempt is made ..
        if depth.get(self.sub_key) == 0:

            try:
                response = attempt()

            except SendRejected as e:
                out.error = e.error
                out.response = e.response
                error_class = e.__class__.__name__

                # The endpoint said the message itself is wrong, so the queue would only hand it the same answer again
                if e.is_permanent:
                    out.is_rejected = True
                    return out

            except Exception as e:
                out.error = str(e)
                error_class = e.__class__.__name__

            else:
                out.is_ok = True
                out.response = response

                return out

            conn_name, wrapper = locate_outgoing_conn(self.server, self.conn_type, self.conn_id)
            policy = get_retry_policy(self.conn_type, wrapper)

            # .. with no retries the direct attempt was the only one, so the message is not queued,
            # it moves to the DLQ if the connection's DLQ switch is on and is returned to the caller otherwise ..
            if policy.max_retries == 0:
                self._move_to_dlq(cid, conn_name, request, out, error_class)
                return out

            attempts = Attempts_Direct

        # .. otherwise the message goes to the queue.
        else:
            attempts = Attempts_None

        try:
            result = self.publish_request(cid, attempts, request)

        # The caller receives the error in each case. An unavailable database is one outage of the queueing ..
        except DBAPIError as e:
            if is_transient(e):
                _outage.on_failure(e)
            else:
                logger.warning('Could not queue a message for `%s`, cid `%s`, e:`%s`', self.sub_key, cid, format_exc())
            out.error = str(e)

            return out

        # .. while any other error is logged with its traceback.
        except Exception as e:
            logger.warning('Could not queue a message for `%s`, cid `%s`, e:`%s`', self.sub_key, cid, format_exc())
            out.error = str(e)

            return out

        _outage.on_success()

        out.is_in_queue = True
        out.msg_id = result.msg_id

        return out

# ################################################################################################################################

    def _move_to_dlq(self, cid:'str', conn_name:'str', request:'stranydict', result:'SendResult', error_class:'str') -> 'None':
        """ Moves a message whose one attempt failed to the connection's DLQ if the connection's DLQ switch is on.
        """
        envelope = build_envelope(self.conn_type, self.conn_id, conn_name, cid, Attempts_Direct, request)
        exhausted = DeliveryExhausted(result.error, Attempts_Direct, error_class)

        if msg_id := self.server.config_manager.move_to_outgoing_dlq(cid, envelope, exhausted):
            result.is_in_dlq = True
            result.msg_id = msg_id

# ################################################################################################################################
# ################################################################################################################################
