# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from logging import getLogger
from threading import Lock

# Zato
from zato.common.api import CHANNEL, Workflow_Handler
from zato.common.audit_log.api import AuditLog
from zato.common.hl7.exception import HL7ApplicationError
from zato.common.hl7.mllp.fields import Channel_Defaults, Channel_Int_Names, resolve_max_message_size
from zato.common.hl7.mllp.haproxy import resolve_internal_port
from zato.common.hl7.mllp.preprocess import build_channel_tolerance_config
from zato.common.hl7.mllp.router import HL7MessageRouter
from zato.common.hl7.mllp.server import HL7MLLPServer
from zato.common.hl7.mllp.settings import Default_Bind_Address, extract_common_name, ListenerConfig, RouteSettings
from zato.common.hl7.mllp.state import ChannelState
from zato.common.typing_ import cast_
from zato.common.util.api import asbool, hex_sequence_to_bytes, spawn_greenlet
from zato.common.util.workflow_handler import get_hl7_business_key, WorkflowBusinessKeyMissing, \
    WorkflowInstanceNotCompleted
from zato.server.connection.wrapper import Wrapper
from zato.server.destination.channel import new_channel_item, run_for_channel
from zato.server.destination.hook import get_message_text

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, callable_, stranydict
    from zato.server.base.parallel import ParallelServer
    from zato.server.service import Service
    any_ = any_
    anylist = anylist
    callable_ = callable_
    stranydict = stranydict
    ParallelServer = ParallelServer
    Service = Service

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# Defaults applied by the config manager when the create path does not supply a field,
# e.g. when a channel is created directly through zato.generic.connection.create.
channel_config_defaults = Channel_Defaults

# Config keys that must be integers but may arrive as strings from opaque storage
channel_int_config_keys = Channel_Int_Names

# The field of a message whose value is the key of a workflow start when the channel names no business key
_control_id_field = 'MSH-10'

# What a channel is left accepting when the security definition it names cannot be resolved.
# No certificate has this, so the channel refuses everything rather than everything through.
_Unresolvable_Common_Name = '\x00unresolvable'

# The keys of a channel's runtime configuration that are not fields of the channel and so do not go back
# through an edit of it
_runtime_only_keys = ('conn', 'parent', 'secret', 'queue_build_cap', 'auth_url')

# ################################################################################################################################
# ################################################################################################################################

class _SharedMLLPState:
    """ Stores the single shared HL7MLLPServer and HL7MessageRouter instance
    across all MLLP channel wrappers within a server process.
    """

    def __init__(self) -> 'None':
        self.server:'HL7MLLPServer | None' = None
        self.router:'HL7MessageRouter' = HL7MessageRouter()
        self.lock = Lock()
        self.internal_port = 0
        self.listener_config = ListenerConfig()

        # The names of the channels that use the listener, which is what decides when it can stop.
        # A channel that only has a REST bridge never starts one and so is never among them, and
        # a channel built again, which is what a configuration reload does, is among them once.
        self.listener_channels:'set[str]' = set()

# ################################################################################################################################
# ################################################################################################################################

_shared_state = _SharedMLLPState()

# ################################################################################################################################
# ################################################################################################################################

def _iter_channel_states() -> 'anylist':
    """ Returns the live state object of every HL7 MLLP channel in this process, which is what
    both the state contract and the endpoint metrics are two projections of.
    """

    with _shared_state.lock:
        server = _shared_state.server
        channel_names = _shared_state.router.get_channel_names()

    out:'anylist' = []

    for channel_name in channel_names:

        # A running listener keeps the live counters, without one there is nothing
        # to count and a zeroed state says exactly that.
        if server:
            channel_state = server.get_channel_state(channel_name)
        else:
            channel_state = ChannelState(channel_name)

        out.append(channel_state)

    return out

# ################################################################################################################################
# ################################################################################################################################

def get_current_state() -> 'anylist':
    """ Returns the state contract of every HL7 MLLP channel in this process -
    what zato.channel.hl7.get-current-state serves. A channel that has not seen
    any traffic yet reports zero counters, and with no listener running at all
    every channel reports itself as not listening.
    """

    out:'anylist' = [channel_state.get_state() for channel_state in _iter_channel_states()]
    return out

# ################################################################################################################################
# ################################################################################################################################

def get_internal_port() -> 'int':
    """ Returns the internal port the shared MLLP listener is bound to in this process -
    zero when no listener is running, i.e. when no MLLP channel exists.
    """
    with _shared_state.lock:
        out = _shared_state.internal_port

    return out

# ################################################################################################################################
# ################################################################################################################################

def get_listener_bounds() -> 'stranydict':
    """ Returns the two bounds a channel may not exceed, as the listener of this process has them -
    the largest message in bytes and the idle timeout in seconds. They are read from this process's
    environment, which is the one the listener itself is built from, so a channel saved from the
    Dashboard or imported through enmasse is judged against what the listener will enforce.
    """
    listener_config = ListenerConfig.from_env(Default_Bind_Address)

    out = {
        'max_message_size': listener_config.max_message_size,
        'idle_timeout': listener_config.idle_timeout,
    }
    return out

# ################################################################################################################################
# ################################################################################################################################

def is_channel_routed(channel_name:'str') -> 'bool':
    """ Returns whether the named channel is routed by a running listener, which is what a sender
    needs before its messages reach that channel - one that arrives while the listener is up but
    the route is not yet registered matches nothing and is turned away.
    """
    with _shared_state.lock:

        # Without a listener there is nothing routing anything anywhere
        if not _shared_state.server:
            return False

        channel_names = _shared_state.router.get_channel_names()

    out = channel_name in channel_names
    return out

# ################################################################################################################################
# ################################################################################################################################

def get_current_metrics() -> 'stranydict':
    """ Returns the live endpoint metrics of every HL7 MLLP channel in this process,
    keyed by channel name - what the alerting sweep's feed-silent collector runs over.
    """

    out:'stranydict' = {}

    for channel_state in _iter_channel_states():
        out[channel_state.name] = channel_state.get_metrics()

    return out

# ################################################################################################################################
# ################################################################################################################################

class ChannelHL7MLLPWrapper(Wrapper):
    """ Represents an HL7 MLLP channel.
    Each channel is a routing rule registered with the shared MLLP server.
    """
    needs_self_client = False
    wrapper_type = 'HL7 MLLP channel'
    build_if_not_active = True
    is_channel = True

    # The listener is shared, so the delete half of an edit must not stop it - the create half
    # that follows registers this channel on it again
    has_edit_aware_delete = True

    def __init__(self, *args:'any_', **kwargs:'any_') -> 'None':
        super().__init__(*args, **kwargs)

# ################################################################################################################################

    @property
    def parallel_server(self) -> 'ParallelServer':
        """ The server this channel runs on. The base class allows for one built without a server,
        which a channel never is, so this is where that is said once rather than at each use.
        """
        return self.server

# ################################################################################################################################

    def _build_channel_item(self) -> 'stranydict':
        """ What this channel says about itself to everything that runs on its behalf, in the one
        shape a message sent again from the audit log is fanned out by as well.
        """
        out = new_channel_item(self.config)
        return out

# ################################################################################################################################

    def _invoke_service(self, data:'str', cid:'str') -> 'any_':
        """ Invokes the service configured for this channel, passing the HL7 message as the request
        payload, and returns what the service's pipeline produced - which is the answer of the
        destination this channel replies from, when it replies from one of them. The invocation
        runs under the correlation id the message arrived under, so the service's own trail and
        the fan-out that follows it read as one message rather than as several.
        """
        out = self.parallel_server.invoke(
            self.config.service,
            data,
            cid=cid,
            channel=CHANNEL.HL7_MLLP,
            zato_ctx={'zato.channel_item': self._build_channel_item()},
        )

        return out

# ################################################################################################################################

    def _start_workflow(self, data:'any_', cid:'str') -> 'any_':
        """ Starts the workflow that handles this channel with the text of the message, under the business key
        of the message or else under its control ID as the idempotency key, so that a message sent again starts
        no second instance. A channel that acknowledges on completion waits until the instance ends,
        and an instance that does not complete is acknowledged with AE.
        """
        message_text = get_message_text(data)
        description = f'HL7 MLLP channel `{self.config.name}`'

        if business_key := self.config[Workflow_Handler.Key_Business_Key]:
            key = get_hl7_business_key(message_text, business_key, description)
        else:
            key = get_hl7_business_key(message_text, _control_id_field, description)

        if self.config[Workflow_Handler.Key_Ack] == Workflow_Handler.Ack_On_Completion:
            responds = Workflow_Handler.Responds_Result
        else:
            responds = Workflow_Handler.Responds_Instance_ID

        request = {
            Workflow_Handler.Start_Key_Workflow_Name: self.config[Workflow_Handler.Key_Workflow],
            Workflow_Handler.Start_Key_Key: key,
            Workflow_Handler.Start_Key_Input: message_text,
            Workflow_Handler.Start_Key_Responds: responds,
            Workflow_Handler.Start_Key_Open_Key_Prefix: '',
        }

        try:
            _ = self.parallel_server.invoke(Workflow_Handler.Service_Start, request, cid=cid, channel=CHANNEL.HL7_MLLP)
        except (WorkflowBusinessKeyMissing, WorkflowInstanceNotCompleted) as e:
            raise HL7ApplicationError(str(e)) from e

        # The acknowledgment is built from the outcome of the start, the workflow sends no message of its own.
        return None

# ################################################################################################################################

    def _deliver_to_destinations(self, data:'any_', cid:'str') -> 'any_':
        """ Delivers one message to this channel's destinations with nothing between the two, which
        is what a channel that names no service does with everything it accepts. Nothing here looks
        at what the message says - a channel with no service passes bytes through and no more.
        """
        # A channel that parses on input is handed a parsed message, and what a destination
        # receives is the message rather than an object, so the text of it is what goes out
        message_text = get_message_text(data)

        result = run_for_channel(self.parallel_server, self._build_channel_item(), message_text, cid=cid)

        # Our response to produce - a channel that replies from one of its destinations answers
        # with what that destination said, and one that does not has nothing of its own to say
        out = None

        if result:
            if result.has_response:
                out = result.response

        return out

# ################################################################################################################################

    def _get_service_name(self) -> 'str':
        """ Returns the service that each message matching this channel is handed to, which for a channel
        that a workflow handles is the service that starts the workflow.
        """
        if self.config[Workflow_Handler.Key_Workflow]:
            out = Workflow_Handler.Service_Start
        else:
            out = self.config.service

        return out

# ################################################################################################################################

    def _get_callback(self) -> 'callable_':
        """ Returns what each message matching this channel is handed to - the channel's service
        when it names one, and its destinations directly when it does not.
        """
        if self.config[Workflow_Handler.Key_Workflow]:
            out = self._start_workflow
        elif self.config.service:
            out = self._invoke_service
        else:
            out = self._deliver_to_destinations

        return out

# ################################################################################################################################

    def _resolve_max_msg_size(self) -> 'int':
        """ Converts max_msg_size and max_msg_size_unit from config into bytes.
        """
        out = resolve_max_message_size(self.config.max_msg_size, self.config.max_msg_size_unit)
        return out

# ################################################################################################################################

    def _get_security_common_name(self) -> 'str':
        """ Resolves this channel's security definition to the client certificate common name it
        accepts. A channel without one accepts a connection whatever certificate it was made with.

        The common name is the only part of the certificate that reaches the listener, so it is
        taken from the definition's subject distinguished name, of which it is a component.
        """
        security_id = self.config.security_id

        if not security_id:
            return ''

        url_data = self.parallel_server.url_data
        security_definition = url_data.mtls_get_by_id(security_id)

        # A definition that has been deleted since the channel referenced it leaves the channel
        # accepting nothing, which is the safe end of the two
        if not security_definition:
            logger.warning('No mTLS definition with id %s for MLLP channel `%s`', security_id, self.config.name)
            return _Unresolvable_Common_Name

        # Looking a definition up by its id gives the configuration itself, whereas looking one up
        # by name gives an object that has the configuration under an attribute of its own
        subject_dn = security_definition['client_cert_subject_dn']
        common_name = extract_common_name(subject_dn)

        # A definition that only names a fingerprint cannot be matched here, because a fingerprint
        # is not among what the listener is told about the certificate
        if not common_name:
            logger.warning('The mTLS definition for MLLP channel `%s` has no subject DN to take a common name from',
                self.config.name)
            return _Unresolvable_Common_Name

        return common_name

# ################################################################################################################################

    def _build_route_settings(self) -> 'RouteSettings':
        """ Builds how this channel's own messages are framed, read and interpreted, which is what
        the listener applies to each message that matches this channel and to no other.
        """

        out = RouteSettings(
            start_sequence=hex_sequence_to_bytes(self.config.start_seq),
            end_sequence=hex_sequence_to_bytes(self.config.end_seq),

            # The form asks for milliseconds, the socket layer works in seconds
            recv_timeout=self.config.recv_timeout / 1000.0,
            max_message_size=self._resolve_max_msg_size(),
            idle_timeout=self.config.idle_timeout,

            keepalive_idle=self.config.keepalive_idle,
            keepalive_interval=self.config.keepalive_interval,
            keepalive_probe_count=self.config.keepalive_probe_count,

            default_character_encoding=self.config.default_character_encoding,
            should_use_msh18_encoding=asbool(self.config.use_msh18_encoding),
            should_normalize_line_endings=asbool(self.config.normalize_line_endings),
            should_restore_truncated_msh=asbool(self.config.restore_truncated_msh),
            should_split_concatenated_messages=asbool(self.config.split_concatenated_messages),
            should_force_standard_delimiters=asbool(self.config.force_standard_delimiters),

            should_parse_on_input=asbool(self.config.should_parse_on_input),
            should_validate=asbool(self.config.should_validate),
            should_log_messages=asbool(self.config.should_log_messages),
            should_return_errors=asbool(self.config.should_return_errors),

            tolerance_config=build_channel_tolerance_config(self.config),

            dedup_ttl_value=self.config.dedup_ttl_value,
            dedup_ttl_unit=self.config.dedup_ttl_unit,

            security_common_name=self._get_security_common_name(),
            allowed_networks=self.config.allowed_networks,
            should_send_ack=self.config[Workflow_Handler.Key_Ack] != Workflow_Handler.Ack_Disabled,
        )

        # A channel tunes underneath the listener rather than around it, so anything wider
        # than what the listener allows is brought back to it
        out.apply_listener_bounds(_shared_state.listener_config)

        return out

# ################################################################################################################################

    def _ensure_shared_server_built(self) -> 'int':
        """ Builds the shared MLLP server if this is the first channel being created in this
        process, without letting it accept anything yet. Returns the port it is to bind, or
        zero when another channel had already built it and so nothing here has to start it.
        """

        if _shared_state.server:
            return 0

        # The internal port follows from the server's own port, so HAProxy has a line for it before any channel exists
        internal_port = resolve_internal_port(self.parallel_server.port)

        # What one socket can have one of comes from the server's environment rather than
        # from whichever channel happened to be created first
        listener_config = ListenerConfig.from_env(f'127.0.0.1:{internal_port}')
        _shared_state.listener_config = listener_config

        # The shared audit log all audited channels write through -
        # whether a given message is audited is each route's own flag
        audit_log = AuditLog(self.parallel_server.name)

        _shared_state.server = HL7MLLPServer(listener_config, _shared_state.router, audit_log=audit_log)

        return internal_port

# ################################################################################################################################

    def _start_shared_listener(self, internal_port:'int') -> 'None':
        """ Puts the shared listener on its port. This is the last thing the channel that built
        it does, so that the first message to arrive finds the channel the listener exists for
        already routed rather than nothing to be matched against.
        """
        server = cast_('HL7MLLPServer', _shared_state.server)

        _ = spawn_greenlet(server.start)

        # The port is only worth reporting once there is something behind it. The load balancer
        # already points at it, that being a fixed number its own configuration file contains.
        _shared_state.internal_port = internal_port

        logger.info('Started shared MLLP server on %s', _shared_state.listener_config.address)

# ################################################################################################################################

    def _stop_shared_server(self) -> 'None':
        """ Stops the shared MLLP server when the last channel is removed.
        """

        if not _shared_state.server:
            return

        _shared_state.server.stop()
        _shared_state.server = None

        # With the listener gone there is no port to report - a sender that asks now is told
        # there is nothing to send to rather than handed a port that nothing is behind
        _shared_state.internal_port = 0

        logger.info('Stopped shared MLLP server')

# ################################################################################################################################

    def _init_impl(self) -> 'None':

        with _shared_state.lock:

            # .. a channel that only has a REST bridge never reaches the listener at all ..
            rest_only = asbool(self.config.rest_only)

            if rest_only:

                # .. a channel edited from the listener to REST only was the delete half's reason
                # to leave the listener running, and if it was the last user the listener stops now ..
                if not _shared_state.listener_channels:
                    self._stop_shared_server()

                self.is_connected = True
                return

            # .. the listener has to exist before a route can be built against its bounds ..
            internal_port = self._ensure_shared_server_built()

            # .. register this channel's routing rule only if the channel is active ..
            if self.config.is_active:
                _shared_state.router.add_route(
                    channel_name=self.config.name,
                    callback=self._get_callback(),
                    service_name=self._get_service_name(),
                    has_destinations=bool(self.config.destinations),
                    msh3_sending_application=self.config.msh3_sending_app,
                    msh4_sending_facility=self.config.msh4_sending_facility,
                    msh5_receiving_application=self.config.msh5_receiving_app,
                    msh6_receiving_facility=self.config.msh6_receiving_facility,
                    msh9_message_type=self.config.msh9_message_type,
                    msh9_trigger_event=self.config.msh9_trigger_event,
                    msh11_processing_id=self.config.msh11_processing_id,
                    msh12_version_id=self.config.msh12_version_id,
                    is_default=asbool(self.config.is_default),
                    is_audit_log_active=asbool(self.config.is_audit_log_active),
                    is_audit_export_payload_active=asbool(self.config.get('is_audit_export_payload_active', False)),
                    settings=self._build_route_settings(),
                )

            # .. a listener this channel built starts accepting only now, with its own route in place ..
            if internal_port:
                self._start_shared_listener(internal_port)

            _shared_state.listener_channels.add(self.config.name)

            self.is_connected = True

# ################################################################################################################################

    def delete(self, *, is_edit:'bool'=False) -> 'None':
        self._delete(is_edit=is_edit)

# ################################################################################################################################

    def _delete(self, *, is_edit:'bool'=False) -> 'None':

        with _shared_state.lock:

            rest_only = asbool(self.config.rest_only)

            # A channel that never used the listener has nothing to remove from it
            if not rest_only:

                _shared_state.router.remove_route(self.config.name)
                _shared_state.listener_channels.discard(self.config.name)

                # .. the create half of an edit builds this channel again at once, so the listener stays
                # .. up with every connection senders have open on it ..
                if is_edit:
                    return

                # .. stop the shared server if no channels are left using it ..
                if not _shared_state.listener_channels:
                    self._stop_shared_server()

# ################################################################################################################################

    def _ping(self) -> 'None':
        pass

# ################################################################################################################################
# ################################################################################################################################

def delete_rest_channel(service:'Service', rest_channel_id:'int | None') -> 'None':
    """ Deletes the REST channel backing an MLLP channel that has one. This runs in the service that deletes
    the MLLP channel, once, rather than in the teardown of the channel's wrapper - an edit runs that
    teardown too, and an edit keeps the REST channel.
    """
    if not rest_channel_id:
        return

    # A REST channel the Dashboard has already deleted is not an error
    request = {
        'id': rest_channel_id,
        'should_raise_if_missing': False,
    }

    _ = service.invoke('zato.http-soap.delete', request)
    logger.info('Deleted backing REST channel id=%s', rest_channel_id)

# ################################################################################################################################

def clear_other_default_channels(service:'Service', channel_name:'str') -> 'None':
    """ Takes the default flag off every HL7 MLLP channel other than the one named, which has just been saved
    with it. Only one channel receives the messages no other channel claimed - the router clears the flag from
    its other routes when a default route is added, and what is stored follows here, otherwise the list page
    shows two defaults and a restart builds whichever channel comes last as the one the router uses. This runs
    in the service that saves the channel, once, whichever of the Dashboard, enmasse or the API saved it.
    """

    # A snapshot, because the edit of each channel replaces its entry in the configuration
    channel_configs = list(service.server.config_manager.channel_hl7_mllp.values())

    for config in channel_configs:

        if config['name'] == channel_name:
            continue

        # A channel that was never saved with the flag has no such key
        if 'is_default' not in config:
            continue

        if not asbool(config['is_default']):
            continue

        request = {}

        for key, value in config.items():
            if key in _runtime_only_keys:
                continue
            request[key] = value

        request['is_default'] = False

        _ = service.invoke('zato.generic.connection.edit', request)
        logger.info('Cleared the default flag from HL7 MLLP channel `%s`', config['name'])

# ################################################################################################################################
# ################################################################################################################################
