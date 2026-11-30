# -*- coding: utf-8 -*-

"""
Copyright (C) 2023, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import nullcontext
from importlib import import_module
from traceback import format_exc
from typing import NamedTuple

# Bunch
from zato.common.ext.bunch import Bunch

# Zato
from zato.common.api import GENERIC as COMMON_GENERIC, HL7, HTTP_SOAP, LDAP, ZATO_NONE
from zato.common.broker_message import GENERIC as GENERIC_BROKER_MSG
from zato.common.const import SECRETS
from zato.common.exception import PingNotSupported
from zato.common.hl7.fhir.fields import Outgoing_Bool_Names as outconn_fhir_bool_config_keys, \
    Outgoing_Config_Defaults as outconn_fhir_config_defaults, Outgoing_Int_Names as outconn_fhir_int_config_keys
from zato.common.typing_ import cast_
from zato.common.util.api import as_bool, parse_simple_type
from zato.common.util.config import replace_query_string_items_in_dict
from zato.server.base.config_manager.common import ConfigManagerImpl
from zato.server.generic.api.channel_hl7_mllp import channel_config_defaults, channel_int_config_keys
from zato.server.generic.api.channel_kafka import channel_bool_config_keys as channel_kafka_bool_config_keys, \
    channel_config_defaults as channel_kafka_config_defaults, channel_int_config_keys as channel_kafka_int_config_keys
from zato.server.generic.api.chat_discord import discord_config_defaults, discord_int_config_keys
from zato.server.generic.api.cloud_salesforce import cloud_salesforce_config_defaults
from zato.server.generic.api.config_defaults import cloud_atlassian_config_defaults, cloud_aws_config_defaults, \
    cloud_aws_int_config_keys, outconn_es_bool_config_keys, outconn_es_config_defaults, outconn_es_int_config_keys, outconn_grpc_bool_config_keys, \
    outconn_grpc_config_defaults, outconn_grpc_int_config_keys, outconn_ldap_config_defaults, \
    outconn_mongodb_bool_config_keys, outconn_mongodb_config_defaults, outconn_mongodb_int_config_keys, \
    outconn_smb_bool_config_keys, outconn_smb_config_defaults, outconn_smb_int_config_keys, outconn_smb_string_config_keys
from zato.server.generic.api.outconn_hl7_mllp import outconn_bool_config_keys, outconn_config_defaults, \
    outconn_int_config_keys
from zato.server.generic.api.outconn_kafka import outconn_bool_config_keys as outconn_kafka_bool_config_keys, \
    outconn_config_defaults as outconn_kafka_config_defaults, outconn_int_config_keys as     outconn_kafka_int_config_keys
from zato.server.generic.api.outconn_llm import llm_config_defaults, llm_int_config_keys
from zato.server.generic.api.outconn_odata import outconn_odata_bool_config_keys, outconn_odata_config_defaults, \
    outconn_odata_int_config_keys, outconn_sap_config_defaults
from zato.server.generic.api.outconn_ftp import Outconn_FTP_Bool_Config_Keys, Outconn_FTP_Config_Defaults, \
    Outconn_FTP_Int_Config_Keys, Outconn_FTP_String_Config_Keys
from zato.server.generic.api.outconn_sdk import normalize_connector_config
from zato.server.generic.api.outconn_sftp import outconn_sftp_bool_config_keys, outconn_sftp_config_defaults, \
    outconn_sftp_int_config_keys, outconn_sftp_string_config_keys
from zato.server.generic.connection import GenericConnection
from zato.server.connection.outgoing_delivery import inbound_generic_types, publishable_generic_types

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from logging import Logger
    from zato.common.typing_ import any_, anytuple, callable_, stranydict, strnone, tuple_
    from zato.server.connection.queue import Wrapper
    Wrapper = Wrapper

# ################################################################################################################################
# ################################################################################################################################

class WrapperLocation(NamedTuple):
    """ The module and the name of the wrapper class of a generic connection type.
    """
    module_name: str
    class_name: str

# ################################################################################################################################
# ################################################################################################################################

_secret_prefixes = (SECRETS.Encrypted_Indicator, SECRETS.PREFIX)

# The wrapper classes of the generic connection types whose modules import a client library or a feature
# of their own, each imported when the first connection of its type is built.
_wrapper_locations = {
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_AWS: WrapperLocation('zato.server.generic.api.cloud_aws', 'CloudAWSWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_CONFLUENCE: WrapperLocation('zato.server.generic.api.cloud_confluence',
        'CloudConfluenceWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_JIRA: WrapperLocation('zato.server.generic.api.cloud_jira', 'CloudJiraWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_MICROSOFT_FABRIC: WrapperLocation('zato.server.generic.api.cloud_microsoft_fabric',
        'CloudMicrosoftFabricWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.GATEWAY_MCP: WrapperLocation('zato.server.generic.api.gateway_mcp', 'GatewayMCPWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_ES: WrapperLocation('zato.server.generic.api.outconn_es', 'OutconnESWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_GRPC: WrapperLocation('zato.server.generic.api.outconn_grpc', 'OutconnGRPCWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_HL7_FHIR: WrapperLocation('zato.server.generic.api.outconn_hl7_fhir',
        'OutconnHL7FHIRWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_LDAP: WrapperLocation('zato.server.generic.api.outconn_ldap', 'OutconnLDAPWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_MONGODB: WrapperLocation('zato.server.generic.api.outconn_mongodb',
        'OutconnMongoDBWrapper'),
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_SMB: WrapperLocation('zato.server.generic.api.outconn_smb', 'OutconnSMBWrapper'),
}

# The prefix GenericConnection.from_model gives to column-backed fields
# that the incoming message did not include at all.
_no_value_marker = '<no-value-given-'

# The auth types a FHIR outgoing connection's security definition can resolve to
_fhir_auth_type_basic = HL7.Const.FHIR_Auth_Type.Basic_Auth.id
_fhir_auth_type_oauth = HL7.Const.FHIR_Auth_Type.OAuth.id

# Which MCP connection group each generic connection type belongs to - a change
# to a connection of these types rebuilds the registries of the gateways exposing it.
_mcp_group_by_generic_type = {
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_MICROSOFT_365: 'microsoft_365',
    COMMON_GENERIC.CONNECTION.TYPE.CHAT_MICROSOFT_TEAMS: 'microsoft_teams',
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_MICROSOFT_FABRIC: 'microsoft_fabric',
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_MICROSOFT_POWER_AUTOMATE: 'microsoft_power_automate',
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_SAP: 'sap',
    COMMON_GENERIC.CONNECTION.TYPE.CLOUD_CONFLUENCE: 'confluence',
    COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_ES: 'es',
}

# ################################################################################################################################
# ################################################################################################################################

class Generic(ConfigManagerImpl):
    """ Handles broker messages destined for generic objects, such as connections.
    """
    logger: 'Logger'
    generic_conn_api: 'stranydict'
    sdk_connector_types: 'stranydict'
    _generic_conn_handler: 'stranydict'
    _get_generic_impl_func: 'callable_'
    get_outgoing_publish_lock: 'callable_'
    hold_outgoing_queue_for_change: 'callable_'
    rename_outgoing_subscription: 'callable_'
    delete_outgoing_subscription: 'callable_'
    rename_outgoing_dlq: 'callable_'
    delete_outgoing_dlq: 'callable_'

# ################################################################################################################################

    def _find_conn_info(self, item_id:'int', item_name:'str'='') -> 'tuple_':

        if item_id:
            search_key = 'id'
            search_value = int(item_id)
        else:
            search_key = 'name'
            search_value = item_name

        found_conn_dict = None
        found_name = None

        for _ignored_conn_type, value in self.generic_conn_api.items():
            for _ignored_conn_name, conn_dict in value.items():
                if conn_dict[search_key] == search_value:
                    return conn_dict, value

        return found_conn_dict, found_name

# ################################################################################################################################

    def get_conn_dict_by_id(self, conn_id:'int') -> 'dict | None':
        conn_dict, _ = self._find_conn_info(conn_id)
        return conn_dict

# ################################################################################################################################

    def is_active_generic_conn(self, conn_id:'int') -> 'bool':

        # Try to find such a connection ..
        conn_dict = self.get_conn_dict_by_id(conn_id)

        # .. if it exists, we can check if it is active ..
        if conn_dict:
            return conn_dict['is_active']

        # .. otherwise, assume that it is not.
        else:
            return False

# ################################################################################################################################

    def _delete_generic_connection(self, msg:'stranydict', needs_queue_delete:'bool'=True, is_edit:'bool'=False) -> 'None':

        conn_dict, conn_value = self._find_conn_info(msg['id'], msg['name'])

        # A connection this server never loaded, such as one inserted into the database without a config reload,
        # has no wrapper or queue to remove - the database row is gone already, so there is nothing more to do.
        if not conn_dict:
            self.logger.info('Generic connection `%s` (%s) is not loaded, skipping its runtime deletion',
                msg['name'], msg['type_'])
        else:

            # Delete the connection object ..
            conn = conn_dict.conn # type: Wrapper

            # .. provide the reason code if the connection type supports it, and tell a connection type
            # .. that shares a resource with others whether this delete is the first half of an edit ..
            has_delete_reasons = getattr(conn, 'has_delete_reasons', None)
            has_edit_aware_delete = getattr(conn, 'has_edit_aware_delete', False)

            if has_delete_reasons:
                conn.delete(reason=COMMON_GENERIC.DeleteReason)
            elif has_edit_aware_delete:
                conn.delete(is_edit=is_edit)
            else:
                conn.delete()

            # .. delete the connection from the configuration object ..
            conn_name = conn_dict['name']
            _ = conn_value.pop(conn_name, None)

            # .. a connection that can be published to takes its queue with it and a channel takes its DLQ,
            # .. unless this delete is only the first half of an edit.
            if needs_queue_delete:
                conn_type = publishable_generic_types.get(conn_dict['type_'])
                inbound_type = inbound_generic_types.get(conn_dict['type_'])

                if conn_type:
                    self.delete_outgoing_subscription(conn_type, conn_dict['id'], conn_name)
                elif inbound_type:
                    self.delete_outgoing_dlq(inbound_type, conn_dict['id'], conn_name)

# ################################################################################################################################

    def _import_generic_wrapper(self, type_:'str') -> 'any_':
        """ Imports the wrapper class of a generic connection type and keeps it for the next connections of the type.
        """
        location = _wrapper_locations[type_]
        module = import_module(location.module_name)

        out = getattr(module, location.class_name)
        self._generic_conn_handler[type_] = out

        return out

# ################################################################################################################################

    def _create_generic_connection(
        self,
        msg:'stranydict',
        needs_roundtrip:'bool'=False,
        skip:'any_'=None,
        raise_exc:'bool'=True,
        is_starting:'bool'=False
    ) -> 'None':

        # This roundtrip is needed to re-format msg in the format the underlying .from_bunch expects
        # in case this is a broker message rather than a startup one.
        if needs_roundtrip:
            conn = GenericConnection.from_dict(msg, skip)
            msg = cast_('stranydict', conn.to_sql_dict(True))

        item = GenericConnection.from_bunch(msg)
        item_dict = cast_('stranydict', item.to_dict(True))

        for key in msg:
            if key not in item_dict:
                if key != 'action':
                    item_dict[key] = msg[key]

        item_dict['queue_build_cap'] = self.server.fs_server_config.misc.queue_build_cap
        item_dict['auth_url'] = msg.get('address')

        # Normalize the contents of the configuration message
        self.generic_normalize_config(item_dict)

        config_attr = self.generic_conn_api.get(item.type_)

        if config_attr is None:
            self.logger.info('No config attr found for generic connection `%s`', item.type_)
            return

        # The wrapper module of a type that has no connection yet is imported now.
        if not (wrapper := self._generic_conn_handler.get(item.type_)):
            wrapper = self._import_generic_wrapper(item.type_)

        msg_name = msg['name'] # type: str

        # It is possible that some of the input keys point to secrets
        # and other data that will be encrypted. In such a case,
        # decrypt them all here upfront.
        for key, value in item_dict.items():
            if isinstance(value, str):
                if value.startswith(_secret_prefixes):
                    value = self.server.decrypt(value)
                    item_dict[key] = value

        # Mask out all the relevant attributes
        replace_query_string_items_in_dict(self.server, item_dict)

        config_attr[msg_name] = item_dict

        try:
            conn_wrapper = wrapper(item_dict, self.server)
            config_attr[msg_name].conn = conn_wrapper
            config_attr[msg_name].conn.build_wrapper()
        except Exception:
            if raise_exc:
                raise
            else:
                # At startup, one connection that cannot be built must not keep the server from starting
                self.logger.warning('Could not build generic connection `%s` (%s), e:`%s`',
                    msg_name, item.type_, format_exc())

# ################################################################################################################################

    def _create_generic_connection_from_event(self, msg:'stranydict') -> 'None':
        """ Handles a runtime create event. The message is rebuilt through the same roundtrip an edit goes through,
        so a connection created at runtime is the same object a subsequent edit would build.
        """
        self._create_generic_connection(msg, True)

# ################################################################################################################################

    def _edit_generic_connection(self, msg:'stranydict', skip:'any_'=None, secret:'strnone'=None) -> 'None':

        # The connection as this server currently knows it - it is also what a rename moves the topic from
        old_conn_dict, _ = self._find_conn_info(msg['id'])

        # A server without the connection in its configuration has nothing to edit, which happens when
        # an earlier create never reached it. The message describes the connection in full, so it is built
        # from scratch here, otherwise the connection would stay missing on this server no matter
        # how many times it is edited.
        if old_conn_dict is None:

            self.logger.info('Creating generic connection `%s` (%s) out of an edit - it was not in the config yet',
                msg['name'], msg['type_'])

            if secret:
                msg['secret'] = secret

            self._create_generic_connection(msg, True, skip)
            return

        # If we do not have a secret on input, we need to look it up in the incoming message.
        # If it is still not there, assume that we are going to reuse the same secret
        # that we already have defined for the object

        if not secret:
            secret = msg.get('secret', ZATO_NONE)

        if secret == ZATO_NONE:
            secret = old_conn_dict['secret']

        old_name = old_conn_dict['name']

        conn_type = publishable_generic_types.get(msg['type_'])
        inbound_type = inbound_generic_types.get(msg['type_'])

        is_rename = bool(conn_type) and old_name != msg['name']

        is_inbound_rename = False
        if inbound_type:
            if old_name != msg['name']:
                is_inbound_rename = True

        # A renamed connection that can be published to has its topic moved to the new name, and both
        # that and the config this method replaces happen with the queue held still - nothing is published
        # to it and no round of its delivery is in flight in between, because both resolve their topics
        # from what the config says the connection is called.
        if is_rename:
            hold = self.hold_outgoing_queue_for_change(conn_type, msg['id'])
        else:
            hold = nullcontext()

        with hold:

            # Delete the connection, although not the queue in front of it, which this edit keeps
            self._delete_generic_connection(msg, needs_queue_delete=False, is_edit=True)

            # Recreate it now but make sure to include the secret too
            msg['secret'] = secret
            self._create_generic_connection(msg, True, skip)

            # .. and whatever was queued for this connection now waits under its new topic ..
            if is_rename:
                self.rename_outgoing_subscription(conn_type, msg['id'], old_name, msg['name'])

            # .. while a renamed channel only has its DLQ to move.
            if is_inbound_rename:
                self.rename_outgoing_dlq(inbound_type, msg['id'], old_name, msg['name'])

# ################################################################################################################################

    def ping_generic_connection(self, conn_id:'int') -> 'None':
        conn_dict, _ = self._find_conn_info(conn_id)

        # E.g. the connection was deleted a moment ago
        if not conn_dict:
            raise Exception('Could not find connection by id `{}` to ping'.format(conn_id))

        self.logger.info('About to ping generic connection `%s` (%s)', conn_dict.name, conn_dict.type_)
        conn = conn_dict['conn']

        if not hasattr(conn, 'ping'):
            raise PingNotSupported(conn_dict.name, conn_dict.type_)

        conn.ping()
        self.logger.info('Generic connection `%s` pinged successfully (%s)', conn_dict.name, conn_dict.type_)

# ################################################################################################################################

    def _change_password_generic_connection(self, msg:'stranydict') -> 'None':

        conn_dict, _ = self._find_conn_info(msg['id'])

        # Create a new message without live Python objects
        edit_msg = Bunch()
        for key, value in conn_dict.items():
            if key in ('conn', 'parent'):
                continue
            edit_msg[key] = value

        # Now, edit the connection which will actually delete it and create again
        self._edit_generic_connection(edit_msg, secret=msg['password'])

        # Connections managed by the queue bridge also need the new secret pushed there -
        # the edit above only rebuilt the server-side wrapper. The edit call stored
        # the new secret in the message, which is what the notifiers read.
        type_ = edit_msg['type_']

        if type_ in (COMMON_GENERIC.CONNECTION.TYPE.CHANNEL_KAFKA, COMMON_GENERIC.CONNECTION.TYPE.CHANNEL_IBM_MQ):
            self._notify_queue_bridge_channel('edit', edit_msg)

        elif type_ in (COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_KAFKA, COMMON_GENERIC.CONNECTION.TYPE.OUTCONN_IBM_MQ):
            self._notify_queue_bridge_outconn('edit', edit_msg)

# ################################################################################################################################

    def reconnect_generic(self, conn_id:'int') -> 'None':
        found_conn_dict, _ = self._find_conn_info(conn_id)

        if not found_conn_dict:
            return

        edit_msg = Bunch()
        edit_msg['action'] = GENERIC_BROKER_MSG.CONNECTION_EDIT.value

        for k, v in found_conn_dict.items():
            if k in ('conn', 'parent'):
                continue
            else:
                edit_msg[k] = v

        self.on_config_event_GENERIC_CONNECTION_EDIT(edit_msg, ['conn', 'parent'])

# ################################################################################################################################

    def _on_config_event_GENERIC_CONNECTION_COMMON_ACTION(
        self,
        msg:'stranydict',
        *args: 'any_',
        **kwargs: 'any_'
    ) -> 'None':

        func = self._get_generic_impl_func(msg)
        if func:
            func(msg)

        # An MCP gateway that exposes this connection as a tool rebuilds its registry now
        if mcp_group := _mcp_group_by_generic_type.get(msg['type_']):
            self.rebuild_mcp_registries_for_connection(mcp_group, msg['name'])

# ################################################################################################################################

    def on_config_event_GENERIC_CONNECTION_CREATE(self, *args:'any_', **kwargs:'any_') -> 'any_':
        return self._on_config_event_GENERIC_CONNECTION_COMMON_ACTION(*args, **kwargs)

# ################################################################################################################################

    def on_config_event_GENERIC_CONNECTION_EDIT(
        self,
        msg:'stranydict',
        *args: 'any_',
        **kwargs: 'any_'
    ) -> 'None':

        return self._on_config_event_GENERIC_CONNECTION_COMMON_ACTION(msg, *args, **kwargs)

# ################################################################################################################################

    def on_config_event_GENERIC_CONNECTION_DELETE(self, *args:'any_', **kwargs:'any_') -> 'any_':
        return self._on_config_event_GENERIC_CONNECTION_COMMON_ACTION(*args, **kwargs)

# ################################################################################################################################

    on_config_event_GENERIC_CONNECTION_CHANGE_PASSWORD = _change_password_generic_connection

# ################################################################################################################################

    def _generic_normalize_config_channel_hl7_mllp(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply,
        e.g. when a channel is created directly through zato.generic.connection.create,
        and coerces numeric fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in channel_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. and make sure numeric fields are integers - an empty string means
        # .. the create path had no value for the field, so its default applies.
        for key in channel_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                if value:
                    config[key] = int(value)
                else:
                    config[key] = channel_config_defaults[key]

# ################################################################################################################################

    def _normalize_kafka_config(
        self,
        config:'stranydict',
        defaults:'stranydict',
        int_keys:'anytuple',
        bool_keys:'anytuple',
        ) -> 'None':
        """ Fills in defaults for fields the create path did not supply and makes integers and booleans
        out of fields that arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers, an empty string takes the default ..
        for key in int_keys:
            value = config[key]
            if isinstance(value, str):
                if value:
                    config[key] = int(value)
                else:
                    config[key] = defaults[key]

        # .. and make sure boolean fields are booleans.
        for key in bool_keys:
            value = config[key]
            if isinstance(value, str):
                if value:
                    config[key] = as_bool(value)
                else:
                    config[key] = defaults[key]

# ################################################################################################################################

    def _generic_normalize_config_channel_kafka(self, config:'stranydict') -> 'None':
        self._normalize_kafka_config(
            config, channel_kafka_config_defaults, channel_kafka_int_config_keys, channel_kafka_bool_config_keys)

        # A channel never has a queue in front of it.
        config[HTTP_SOAP.Queue.Field_Use_Queue] = False

# ################################################################################################################################

    def _generic_normalize_config_outconn_kafka(self, config:'stranydict') -> 'None':
        self._normalize_kafka_config(
            config, outconn_kafka_config_defaults, outconn_kafka_int_config_keys, outconn_kafka_bool_config_keys)

# ################################################################################################################################

    def _generic_normalize_config_cloud_aws(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply,
        e.g. when a connection is created directly through zato.generic.connection.create,
        and coerces numeric fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in cloud_aws_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. and make sure numeric fields are integers.
        for key in cloud_aws_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

# ################################################################################################################################

    def _generic_normalize_config_cloud_salesforce(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply,
        e.g. when a connection is created directly through zato.generic.connection.create.
        """

        # Apply a default for every field that is missing or None.
        for key, default in cloud_salesforce_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

# ################################################################################################################################

    def _generic_normalize_config_cloud_jira(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply,
        e.g. when a connection is created directly through zato.generic.connection.create.
        """

        # Apply a default for every field that is missing or None.
        for key, default in cloud_atlassian_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

    _generic_normalize_config_cloud_confluence = _generic_normalize_config_cloud_jira

# ################################################################################################################################

    def _generic_normalize_config_outconn_hl7_fhir(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply, coerces numeric fields
        that may arrive as strings from opaque storage and resolves the connection's security definition
        into the fields the FHIR client reads.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_fhir_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. the Dashboard sends this marker when no security definition was selected ..
        if config['security_id'] == ZATO_NONE:
            config['security_id'] = 0

        # .. make sure numeric fields are integers ..
        for key in outconn_fhir_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. and that boolean fields are booleans ..
        for key in outconn_fhir_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

        # .. without a security definition, there is nothing more to resolve.
        security_id = config['security_id']
        if not security_id:
            return

        # A Basic Auth definition maps to the username and password the client sends ..
        if sec_def := self.basic_auth_get_by_id(security_id):
            config['auth_type'] = _fhir_auth_type_basic
            config['username'] = sec_def['username']
            config['secret'] = sec_def['password']

        # .. anything else is an OAuth one - the client needs the auth type only
        # .. because tokens are obtained per request through the bearer token manager.
        else:
            config['auth_type'] = _fhir_auth_type_oauth

# ################################################################################################################################

    def _generic_normalize_config_outconn_hl7_mllp(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers - an empty string means
        # .. the create path had no value for the field, so its default applies ..
        for key in outconn_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                if value:
                    config[key] = int(value)
                else:
                    config[key] = outconn_config_defaults[key]

        # .. and that boolean fields are booleans.
        for key in outconn_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

# ################################################################################################################################

    def _generic_normalize_config_chat_discord(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in discord_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. and make sure numeric fields are integers - an empty string means
        # .. the create path had no value for the field, so its default applies.
        for key in discord_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                if value:
                    config[key] = int(value)
                else:
                    config[key] = discord_config_defaults[key]

# ################################################################################################################################

    def _generic_normalize_config_outconn_llm(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in llm_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. and make sure numeric fields are integers - an empty string means
        # .. the create path had no value for the field, so its default applies.
        for key in llm_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                if value:
                    config[key] = int(value)
                else:
                    config[key] = llm_config_defaults[key]

# ################################################################################################################################

    def _normalize_config_odata_impl(self, config:'stranydict', config_defaults:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric and boolean fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None - column-backed fields
        # the message did not include arrive as no-value markers and count as missing too ..
        for key, default in config_defaults.items():
            value = config.get(key)
            is_marker = isinstance(value, str) and value.startswith(_no_value_marker)
            if value is None or is_marker:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in outconn_odata_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. and make sure boolean fields are booleans.
        for key in outconn_odata_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_odata(self, config:'stranydict') -> 'None':
        self._normalize_config_odata_impl(config, outconn_odata_config_defaults)

# ################################################################################################################################

    def _generic_normalize_config_outconn_sap(self, config:'stranydict') -> 'None':

        # SAP outconns run on the OData implementation - the same normalization applies,
        # only the subtype defaults differ.
        self._normalize_config_odata_impl(config, outconn_sap_config_defaults)

# ################################################################################################################################

    def _generic_normalize_config_outconn_sftp(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric and boolean fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_sftp_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in outconn_sftp_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. make sure boolean fields are booleans ..
        for key in outconn_sftp_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

        # .. and make sure string fields are strings.
        for key in outconn_sftp_string_config_keys:
            value = config[key]
            if isinstance(value, int):
                config[key] = str(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_grpc(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric and boolean fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_grpc_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in outconn_grpc_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. and make sure boolean fields are booleans.
        for key in outconn_grpc_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_es(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric and boolean fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_es_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in outconn_es_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. and make sure boolean fields are booleans.
        for key in outconn_es_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_mongodb(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric and boolean fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_mongodb_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in outconn_mongodb_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. and make sure boolean fields are booleans.
        for key in outconn_mongodb_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_ftp(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric and boolean fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in Outconn_FTP_Config_Defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in Outconn_FTP_Int_Config_Keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. make sure boolean fields are booleans ..
        for key in Outconn_FTP_Bool_Config_Keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

        # .. and make sure string fields are strings.
        for key in Outconn_FTP_String_Config_Keys:
            value = config[key]
            if isinstance(value, int):
                config[key] = str(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_smb(self, config:'stranydict') -> 'None':
        """ Fills in defaults for fields that the create path did not supply and coerces
        numeric fields that may arrive as strings from opaque storage.
        """

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_smb_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. make sure numeric fields are integers ..
        for key in outconn_smb_int_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = int(value)

        # .. make sure boolean fields are booleans ..
        for key in outconn_smb_bool_config_keys:
            value = config[key]
            if isinstance(value, str):
                config[key] = as_bool(value)

        # .. and make sure string fields are strings.
        for key in outconn_smb_string_config_keys:
            value = config[key]
            if isinstance(value, int):
                config[key] = str(value)

# ################################################################################################################################

    def _generic_normalize_config_outconn_ldap(self, config:'stranydict') -> 'None':

        # Apply a default for every field that is missing or None ..
        for key, default in outconn_ldap_config_defaults.items():
            if config.get(key) is None:
                config[key] = default

        # .. and coerce the fields that may arrive as strings from opaque storage.
        config['pool_max_cycles'] = int(config['pool_max_cycles'])
        config['pool_keep_alive'] = int(config['pool_keep_alive'])
        config['use_auto_range'] = as_bool(config['use_auto_range'])
        config['use_tls'] = as_bool(config['use_tls'])
        config['is_tls_enabled'] = as_bool(config['is_tls_enabled'])

        # If GSS-API SASL method is used, the username may be a set of credentials actually
        if config['sasl_mechanism'] == LDAP.SASL_MECHANISM.GSSAPI.id:
            sasl_credentials = []
            if config['username']:
                for elem in config['username'].split():
                    elem = elem.strip()
                    elem = parse_simple_type(elem)
                    sasl_credentials.append(elem)
            config['sasl_credentials'] = sasl_credentials
        else:
            config['sasl_credentials'] = None

        # Initially, this will be a string but during ChangePassword we are reusing
        # the same configuration object in which case it will be already a list.
        if not isinstance(config['server_list'], list):
            config['server_list'] = [server.strip() for server in config['server_list'].splitlines()]

# ################################################################################################################################

    def generic_normalize_config(self, config:'stranydict') -> 'None':

        # Normalize type name to one that can potentially point to a method of ours
        type_ = config['type_'] # type: str

        # Connector types registered at runtime normalize through the schema their class declares
        if connector_class := self.sdk_connector_types.get(type_):
            normalize_connector_config(connector_class, config)
            return

        preprocess_type = type_.replace('-', '_')

        # Check if there is such a method and if so, invoke it to preprocess the message
        func = getattr(self, '_generic_normalize_config_{}'.format(preprocess_type), None)
        if func:
            try:
                func(config)
            except Exception:
                self.logger.warning('Could not invoke `%s` with `%r`', func, config)
                raise

# ################################################################################################################################
# ################################################################################################################################
