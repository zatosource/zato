# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from typing import NamedTuple

# Zato
from zato.common.api import CONNECTION, Groups, HTTP_SOAP, SEC_DEF_TYPE, URL_TYPE, Workflow_Handler, ZATO_NONE
from zato.common.const import SECRETS
from zato.common.exception import ServiceMissingException
from zato.common.json_internal import dumps
from zato.common.odb.model import HTTPSOAP, SecurityBase, Service
from zato.common.util.channel import channel_security_key, find_channel_collision, find_channel_conflict, \
     get_channel_collision_items
from zato.common.util.gateway import mcp_service_name
from zato.common.util.rest_invocation import parse_param_rows, validate_jsonata, validate_xpath
from zato.common.util.sql import parse_instance_opaque_attr
from zato.common.util.url_dispatcher import resolve_match_slash
from zato.common.util.workflow_handler import set_start_settings, Start_Settings_HTTP
from zato.server.connection.http_soap import BadRequest
from zato.server.service import AsIs, Boolean, Int
from zato.server.service.internal import AdminService
from zato.server.service.internal.http_soap.delivery_settings import delivery_input
from zato.server.service.internal.workflow_handler import ensure_handler
from zato.server.service.internal.http_soap.health_check import has_health_check_config, \
    has_scheduler_config, validate_run_every

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.ext.bunch import Bunch
    from zato.common.typing_ import any_, anylist, intnone, strdict, strintdict, strnone
    Bunch = Bunch

# ################################################################################################################################
# ################################################################################################################################

class ChannelHandler(NamedTuple):
    """ The service or the workflow that handles a channel, and whether the channel serves its whole URL path.
    """
    service: 'any_'
    workflow_name: 'strnone'
    claims_whole_path: bool

# ################################################################################################################################
# ################################################################################################################################

_GetList_Optional = ('include_wrapper', 'connection', 'transport', 'data_format', 'needs_security_group_names')

# ################################################################################################################################
# ################################################################################################################################

_invocation = HTTP_SOAP.Invocation
_health_check = HTTP_SOAP.HealthCheck

# All the declarative invocation and health check fields, each optional on input and output.
_invocation_fields = []

for _invocation_field_name in _invocation.FieldList + _health_check.FieldList:
    _invocation_fields.append('-' + _invocation_field_name)

# The IDs of the jobs linked to a connection, which arrive as strings, because an empty string means no job.
_job_id_fields = (_invocation.Field_Job_ID, _health_check.Field_Job_ID)

_invocation_input = tuple(_invocation_fields)

_retry = HTTP_SOAP.Retry

# All the retry fields of outgoing connections, each an optional integer on input and output.
_retry_fields = []

for _retry_field_name in _retry.FieldList:
    _retry_fields.append(Int('-' + _retry_field_name))

_retry_input = tuple(_retry_fields)

# The row-based fields whose JSONata-mode values are validated at create/edit time
_row_fields = (
    _invocation.Field_Request_Query_String,
    _invocation.Field_Request_Path_Params,
    _invocation.Field_Request_Headers,
    _invocation.Field_Request_Message,
    _invocation.Field_Request_SOAP_Headers,
)

# Transports that support the declarative invocation profile
_declarative_transports = (URL_TYPE.PLAIN_HTTP, URL_TYPE.SOAP)

# Security types that only outgoing connections use - there is no inbound verification for them,
# so a channel that named one would accept every caller.
_outgoing_only_sec_types = (SEC_DEF_TYPE.NTLM, SEC_DEF_TYPE.SPNEGO)

# ################################################################################################################################
# ################################################################################################################################

def _is_declarative(input:'Bunch') -> 'bool':
    """ Returns True if this connection has the declarative invocation profile,
    i.e. it is an outgoing REST or SOAP connection.
    """
    if input.connection != CONNECTION.OUTGOING:
        return False

    out = input.transport in _declarative_transports
    return out

# ################################################################################################################################

def _normalize_retry_config(input:'Bunch') -> 'None':
    """ Fills in the retry config of an outgoing connection with the shared defaults
    for any field that was not given on input.
    """
    input.max_retries = input.max_retries or _retry.Default_Max_Retries
    input.retry_sleep_time = input.retry_sleep_time or _retry.Default_Sleep_Time
    input.retry_backoff_threshold = input.retry_backoff_threshold or _retry.Default_Backoff_Threshold
    input.retry_backoff_multiplier = input.retry_backoff_multiplier or _retry.Default_Backoff_Multiplier

# ################################################################################################################################

def _validate_expression(service:'AdminService', expression:'str', mode:'str', field_name:'str') -> 'None':
    """ Compiles a JSONata or XPath expression, reporting the field it came from if it is invalid.
    """
    try:
        if mode == _invocation.ResponseMapMode.XPath:
            validate_xpath(expression)
        else:
            validate_jsonata(expression)
    except Exception as e:
        raise BadRequest(service.cid, f'Invalid {mode} expression in `{field_name}` -> `{expression}` -> {e}')

# ################################################################################################################################

def _validate_callback(service:'AdminService', callback_type:'str', callback_name:'str', type_field:'str') -> 'None':
    """ Makes sure a callback is either fully configured or not given at all.
    """

    # No callback at all is valid
    if not callback_type:
        if not callback_name:
            return

    if not callback_type:
        raise BadRequest(service.cid, f'A callback name requires `{type_field}` to be given too')

    if callback_type not in _invocation.CallbackTypeList:
        raise BadRequest(service.cid, f'Callback type `{callback_type}` is not one of `{_invocation.CallbackTypeList}`')

    if not callback_name:
        raise BadRequest(service.cid, f'Callback type `{callback_type}` requires a callback name')

    # A callback service must exist so typos are caught at config time, not at call time
    if callback_type == _invocation.CallbackType.Service:
        if callback_name not in service.server.service_store.name_to_impl_name:
            raise BadRequest(service.cid, f'Callback service `{callback_name}` does not exist')

# ################################################################################################################################

# ################################################################################################################################

def _validate_invocation_config(service:'AdminService', input:'Bunch') -> 'None':
    """ Validates the declarative invocation profile of an outgoing REST or SOAP connection,
    compiling every expression so syntax errors are rejected at config time instead of at call time.
    """

    # Each JSONata-mode row value must compile ..
    for field_name in _row_fields:
        if rows_json := input.get(field_name):
            rows = parse_param_rows(rows_json)
            kept_rows:'anylist' = []

            for row in rows:
                key = row['key']
                key = key.strip()

                if not key:
                    continue

                mode = row['mode']
                if mode not in _invocation.ValueModeList:
                    raise BadRequest(service.cid, f'Value mode `{mode}` in `{field_name}` is not one of `{_invocation.ValueModeList}`')
                if mode == _invocation.ValueMode.JSONata:
                    _validate_expression(service, row['value'], _invocation.ValueMode.JSONata, field_name)

                # The parsed rows are shared through a cache, so the stripped key goes into a copy
                row = dict(row)
                row['key'] = key
                kept_rows.append(row)

            input[field_name] = dumps(kept_rows)

    # .. so must a JSONata-mode body ..
    if input.request_data:
        if input.request_data_mode == _invocation.ValueMode.JSONata:
            _validate_expression(service, input.request_data, _invocation.ValueMode.JSONata, _invocation.Field_Request_Data)

    # .. and a message map that builds a SOAP message ..
    if input.request_message_map:
        _validate_expression(service, input.request_message_map, _invocation.ValueMode.JSONata,
            _invocation.Field_Request_Message_Map)

    # .. and the response map, in whichever mode it is in ..
    if response_map := input.response_map:
        map_mode = input.response_map_mode
        if not map_mode:
            map_mode = _invocation.ResponseMapMode.JSONata
        if map_mode not in _invocation.ResponseMapModeList:
            raise BadRequest(service.cid, f'Response map mode `{map_mode}` is not one of `{_invocation.ResponseMapModeList}`')
        _validate_expression(service, response_map, map_mode, _invocation.Field_Response_Map)

    # .. callbacks must be fully configured or absent ..
    _validate_callback(service, input.callback_type, input.callback_name, _invocation.Field_Callback_Type)

    # .. the scheduler fields must describe a job that can be created ..
    if has_scheduler_config(service, input):
        input.scheduler_run_every = validate_run_every(
            service, input.scheduler_run_every, input.scheduler_run_unit, 'Scheduler')

    # .. and so must the health check fields.
    if has_health_check_config(input):
        input.health_check_run_every = validate_run_every(
            service, input.health_check_run_every, input.health_check_run_unit, 'Health check')

# ################################################################################################################################

# ################################################################################################################################
# ################################################################################################################################

class _HTTPSOAPService:
    """ A common class for various HTTP/SOAP-related services.
    """
    def notify_server(self, params, action):
        """ Notify the server of new or updated parameters.
        """
        params['action'] = action
        self.config_dispatcher.publish(params)

    def _get_optional_id(self, value:'any_') -> 'intnone':
        """ Returns the ID of an object that a connection refers to as an integer, or None if it refers to none.
        The input arrives as a string, because it can also be ZATO_NONE or an empty string.
        """
        if value in (None, '', ZATO_NONE):
            out = None
        else:
            out = int(value)

        return out

    def _set_optional_ids(self, input:'Bunch') -> 'None':
        """ Turns the IDs of the security definition and of the linked jobs on input into integers or None.
        """
        input.security_id = self._get_optional_id(input.security_id)

        for field_name in _job_id_fields:
            input[field_name] = self._get_optional_id(input.get(field_name))

    def _handle_security_info(self, session, security_id, connection, transport):
        """ First checks whether the security type is correct for the given
        connection type. If it is, returns a dictionary of security-related information.
        """
        info = {'security_id': None, 'security_name':None, 'sec_type':None}

        if security_id:

            sec_def = session.query(SecurityBase.name, SecurityBase.sec_type).\
                filter(SecurityBase.id==security_id).\
                one()

            if connection == 'outgoing':

                if transport == URL_TYPE.PLAIN_HTTP and \
                   sec_def.sec_type not in (SEC_DEF_TYPE.BASIC_AUTH, SEC_DEF_TYPE.APIKEY, SEC_DEF_TYPE.OAUTH, SEC_DEF_TYPE.NTLM,
                       SEC_DEF_TYPE.MTLS, SEC_DEF_TYPE.SPNEGO):
                    raise Exception('Unsupported sec_type `{}`'.format(sec_def.sec_type))

            elif connection == CONNECTION.CHANNEL:

                if sec_def.sec_type in _outgoing_only_sec_types:
                    raise Exception('Sec_type `{}` cannot be used with channels'.format(sec_def.sec_type))

            info['security_id'] = security_id
            info['security_name'] = sec_def.name
            info['sec_type'] = sec_def.sec_type

        return info

# ################################################################################################################################

# ################################################################################################################################
# ################################################################################################################################

class _BaseGet(AdminService):
    """ Base class for services returning information about HTTP/SOAP objects.
    """
    output = 'id', 'name', 'is_active', 'is_internal', 'url_path', \
        '-service_id', '-service_name', '-workflow_name', '-workflow_responds', '-workflow_business_key', \
        '-security_id', '-security_name', '-sec_type', '-method', '-soap_action', '-soap_version', '-data_format', '-host', '-ping_method', '-pool_size', \
        '-merge_url_params_req', '-url_params_pri', '-params_pri', '-timeout', \
        '-content_type', \
        Boolean('-match_slash'), '-http_accept', \
        '-should_parse_on_input', '-should_validate', '-should_return_errors', \
        '-data_encoding', '-username', '-is_wrapper', '-wrapper_type', AsIs('-security_groups'), '-security_group_count', \
        '-security_group_member_count', '-needs_security_group_names', Boolean('-validate_tls'), '-gateway_service_list', \
        '-transport', Boolean('-is_audit_log_active'), \
        *_invocation_input, \
        *_retry_input, \
        *delivery_input

# ################################################################################################################################

    def _get_security_groups_info(self, item:'any_', security_groups_member_count:'strintdict') -> 'strdict':

        # Our response to produce
        out:'strdict' = {
            'group_count': 0,
            'member_count': 0,
        }

        if security_groups := item.get('security_groups'):
            for group_id in security_groups:
                member_count = security_groups_member_count.get(group_id) or 0
                out['member_count'] += member_count
                out['group_count'] += 1

        # .. now, return the response to our caller.
        return out

# ################################################################################################################################

# ################################################################################################################################
# ################################################################################################################################

class _CreateEdit(AdminService, _HTTPSOAPService):
    changes_config = True

# ################################################################################################################################

# ################################################################################################################################

    def _raise_error(self, name, url_path, http_accept, http_method, source):
        msg = 'Such a channel already exists ({}); url_path:`{}`, http_accept:`{}`, http_method:`{}` (src:{})'
        raise Exception(msg.format(name, url_path, http_accept, http_method, source))

# ################################################################################################################################

    def ensure_channel_is_unique(
        self,
        session:'any_',
        url_path:'str',
        http_accept:'any_',
        http_method:'any_',
        skip_id:'any_',
        claims_whole_path:'bool',
        ) -> 'None':
        existing_ones = session.query(HTTPSOAP, Service.name).\
            outerjoin(Service, HTTPSOAP.service_id==Service.id).\
            filter(HTTPSOAP.url_path==url_path).\
            filter(HTTPSOAP.connection==CONNECTION.CHANNEL).\
            all()

        # At least one channel with this kind of basic information already exists
        # but it is possible that it requires different HTTP headers (e.g. Accept, Method)
        # so the shared collision rule needs to look at each one.
        existing_items = []

        for item, service_name in existing_ones:
            opaque = parse_instance_opaque_attr(item)
            existing_items.append({
                'id': item.id,
                'name': item.name,
                'url_path': item.url_path,
                'method': item.method,
                'claims_whole_path': service_name == mcp_service_name,
                'http_accept': opaque.get('http_accept'),
            })

        colliding_name = find_channel_collision(url_path, http_accept, http_method, existing_items, skip_id, claims_whole_path)

        if colliding_name:
            self._raise_error(colliding_name, url_path, http_accept, http_method, 'chk1')

# ################################################################################################################################

    def _get_security_groups_to_compare(self, input, existing_items, skip_id):
        """ Returns the security groups the channel will have once saved, as a list of their ids.
        """
        # A throwaway list, since what this preprocessing wants to leave out of the opaque
        # attributes is decided by the one call that goes on to write them
        out = self._preprocess_security_groups(input, [])

        # An input that never mentioned groups leaves the ones the channel already has in place,
        # so those are the ones a save would be judged on
        if out is None:
            out = []

            for item in existing_items:
                if item['id'] == skip_id:
                    _, group_ids = item['security']
                    out = list(group_ids)
                    break

        return out

# ################################################################################################################################

    def ensure_channel_does_not_conflict(self, session, input, skip_id):
        """ Refuses a channel that one request could reach in place of one already there, when the
        two secure that request differently and there is nothing but their names to settle which
        of them answers it.
        """
        existing_items = get_channel_collision_items(session)

        security_groups = self._get_security_groups_to_compare(input, existing_items, skip_id)
        security = channel_security_key(input.security_id, security_groups)

        conflicting_name = find_channel_conflict(
            input.url_path,
            input.http_accept,
            input.method,
            resolve_match_slash(input.match_slash),
            security,
            existing_items,
            skip_id,
        )

        if conflicting_name:
            msg = 'Channel `{}` matches the same requests as `{}` and secures them differently; '
            msg += 'url_path:`{}`, http_accept:`{}`, http_method:`{}`'
            raise Exception(msg.format(input.name, conflicting_name, input.url_path, input.http_accept, input.method))

# ################################################################################################################################

    def _preprocess_security_groups(self, input, skip_opaque):
        """ Turns whatever security groups the input contains into a list of their IDs, or into None
        when the input did not mention them at all.
        """
        # This will contain only IDs
        new_input_security_groups = []

        # Security groups are optional
        input_security_groups = input['security_groups']

        # A request that never mentioned the field arrives with None here, whereas one that sent an
        # empty list means it - the Dashboard sends an empty list once the operator unchecks every
        # group. Only the latter says a channel has no groups, so the former leaves what is stored
        # where it is, the same way username and password are left alone, and travels on to the
        # servers as None so that they keep what they already have too.
        if input_security_groups is None:
            skip_opaque.append('security_groups')
            return None

        if input_security_groups:

            # Get information about security groups which is need to turn group names into group IDs
            existing_security_groups = self.invoke('zato.groups.get-list', group_type=Groups.Type.API_Clients)

            for input_group in input_security_groups:
                group_id = None
                try:
                    input_group = int(input_group)
                except ValueError:
                    for existing_group in existing_security_groups:
                        if input_group == existing_group['name']:
                            group_id = existing_group['id']
                            break
                    else:
                        raise Exception(f'Could not find ID for group `{input_group}`')
                else:
                    group_id = input_group
                finally:
                    if group_id:
                        new_input_security_groups.append(group_id)

        # Return what we have to our caller
        return new_input_security_groups

# ################################################################################################################################

    def _get_channel_handler(self, session:'any_', input:'Bunch') -> 'ChannelHandler':
        """ Returns the service or the workflow that handles a channel, rejecting a channel that does not name
        exactly one of them, or that names a workflow which is not deployed.
        """
        if workflow_name := input.workflow:
            has_service = input.service or input.service_id
            ensure_handler(self, has_service, workflow_name, f'Channel `{input.name}`')
            set_start_settings(input, Start_Settings_HTTP, f'Channel `{input.name}`')

            out = ChannelHandler(None, workflow_name, False)

        # .. a channel without a workflow is handled by a service, which is required.
        else:
            service = self._get_service_from_input(session, input)
            claims_whole_path = service.name == mcp_service_name

            out = ChannelHandler(service, None, claims_whole_path)

        return out

# ################################################################################################################################

    def _set_channel_handler_info(self, input:'Bunch', handler:'ChannelHandler') -> 'None':
        """ Adds the handler of a channel to the message that the servers receive about it.
        """
        input.workflow_name = handler.workflow_name

        # A channel handled by a workflow is served by the service that starts the workflow ..
        if handler.workflow_name:
            input.impl_name = None
            input.service_id = None
            input.service_name = Workflow_Handler.Service_Start

        # .. and any other channel by its own service.
        else:
            service = handler.service
            input.impl_name = service.impl_name
            input.service_id = service.id
            input.service_name = service.name

# ################################################################################################################################

    def _get_service_from_input(self, session, input):

        service = session.query(Service)

        if input.service:
            service = service.filter(Service.name==input.service)
        elif input.service_id:
            service = service.filter(Service.id==input.service_id)
        else:
            raise Exception('Either service or service_id is required on input')

        service = service.first()

        if not service:
            msg = 'Service `{}` does not exist'.format(input.service)
            self.logger.info(msg)
            raise ServiceMissingException(self.cid, msg)
        else:
            return service

# ################################################################################################################################

    def _encrypt_own_password(self, input):
        """ Encrypts the object's own password unless it is encrypted already. This is the password
        that a channel or connection has itself, not the one of a security definition it points to.
        """
        if password := input.get('password'):
            if not password.startswith(SECRETS.PREFIX):
                input['password'] = self.server.encrypt(password)

# ################################################################################################################################
# ################################################################################################################################

# ################################################################################################################################
# ################################################################################################################################
