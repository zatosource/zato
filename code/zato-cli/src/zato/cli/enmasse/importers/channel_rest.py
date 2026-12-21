# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from json import loads
import logging

# Zato
from zato.cli.enmasse.util import Channel_Delivery_Fields, channel_delivery_needs_update, prepare_channel_delivery_fields, \
    preprocess_item, security_needs_update, take_channel_delivery_attrs
from zato.cli.enmasse.util.alerts import alerts_need_update, take_alert_attrs
from zato.cli.enmasse.util.common import get_handler_service, lines_to_text
from zato.common.alerting.object_config import Alerts_Key, alert_type_channels
from zato.common.api import CONNECTION, URL_TYPE, Workflow_Handler
from zato.common.odb.model import HTTPSOAP, Service, to_json
from zato.common.util.api import utcnow
from zato.common.util.channel import ensure_channel_definitions_are_unique
from zato.common.util.sql import get_security_by_id, parse_instance_opaque_attr, set_instance_opaque_attrs
from zato.common.util.workflow_handler import get_handler_names, get_start_attrs, Start_Settings_HTTP

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.cli.enmasse.importer import EnmasseYAMLImporter
    from zato.common.typing_ import any_, anydict, anylist, listtuple

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# The name the alerts helpers call a REST channel by in their messages
_connection_type = 'channel_rest'

# Keys that are compared and stored on their own, not as columns of the database row
_non_column_keys = ('security', 'groups', 'gateway_service_list', 'rate_limiting', 'response_cache',
    'is_audit_log_active', 'is_audit_export_payload_active', Alerts_Key,
    'should_include_in_openapi', 'is_deprecated', 'deprecation_sunset', 'deprecation_successor',
    'match_slash', 'http_accept', Workflow_Handler.Key_Workflow, Workflow_Handler.Key_Responds,
    Workflow_Handler.Key_Business_Key) + Channel_Delivery_Fields

# The URL matching options, stored as opaque attributes only when the YAML definition names them,
# since the runtime applies its own defaults to a channel without them
_matching_keys = ('match_slash', 'http_accept')

# ################################################################################################################################
# ################################################################################################################################

class ChannelImporter:

    def __init__(self, importer:'EnmasseYAMLImporter') -> 'None':
        self.importer = importer

# ################################################################################################################################

    def get_rest_channels_from_db(self, session:'SASession') -> 'anydict':
        out = {}
        logger.info('Retrieving REST channels from database')

        query = session.query(HTTPSOAP).\
            filter(HTTPSOAP.connection==CONNECTION.CHANNEL).\
            filter(HTTPSOAP.transport==URL_TYPE.PLAIN_HTTP)
        channels = to_json(query, return_as_dict=True)
        logger.info('Processing %d REST channels', len(channels))

        # The name of each service, so that a channel moved to another service can be told apart
        service_names = {}
        for service in session.query(Service):
            service_names[service.id] = service.name

        for item in channels:
            item = item['fields']
            name = item['name']

            # A channel that a workflow handles has no service
            service_id = item['service_id']
            if service_id is None:
                item['service_name'] = None
            else:
                item['service_name'] = service_names[service_id]

            logger.info('Processing channel: %s (id=%s)', name, item['id'])
            out[name] = item

        return out

# ################################################################################################################################

    def compare_channel_rest(self, yaml_defs:'anylist', db_defs:'anydict') -> 'listtuple':
        to_create = []
        to_update = []

        logger.info('Comparing %d YAML channels with %d DB channels', len(yaml_defs), len(db_defs))

        for item in yaml_defs:

            item = preprocess_item(item)
            name = item['name']

            logger.info('Checking YAML channel: name=%s', name)

            db_def = db_defs.get(name)

            if not db_def:
                logger.info('Channel %s not found in DB, will create new', name)
                _ = get_handler_names(item, f'REST channel `{name}`')
                to_create.append(item)
            else:
                logger.info('Channel %s exists in DB with id=%s', name, db_def['id'])

                needs_update = False

                # Compare standard attributes (excluding security and groups)
                for key, value in item.items():
                    if key not in _non_column_keys and key in db_def and db_def[key] != value:
                        logger.info('Value mismatch for %s.%s: YAML=%s DB=%s', name, key, value, db_def[key])
                        needs_update = True
                        break

                # Check the service or the workflow that handles the channel
                service_name, workflow_name = get_handler_names(item, f'REST channel `{name}`')
                if service_name != db_def['service_name'] or workflow_name != db_def['workflow_name']:
                    logger.info('Handler changed for channel %s: yaml=%s/%s db=%s/%s', name,
                        service_name, workflow_name, db_def['service_name'], db_def['workflow_name'])
                    needs_update = True

                # Check security definition
                if security_needs_update(item, db_def, self.importer):
                    needs_update = True

                # Check security groups
                if self._groups_need_update(item, db_def):
                    needs_update = True

                # Check gateway_service_list
                if self._gateway_service_list_needs_update(item, db_def):
                    needs_update = True

                # Check rate_limiting
                if self._rate_limiting_needs_update(item, db_def):
                    needs_update = True

                # Check response_cache
                if self._response_cache_needs_update(item, db_def):
                    needs_update = True

                # Check the audit log flag
                if self._audit_log_needs_update(item, db_def):
                    needs_update = True

                # Check the OpenAPI flag
                if self._openapi_flag_needs_update(item, db_def):
                    needs_update = True

                # Check the deprecation attributes
                if self._deprecation_needs_update(item, db_def):
                    needs_update = True

                # Check the URL matching options
                if self._matching_needs_update(item, db_def):
                    needs_update = True

                # Check the alert settings
                if alerts_need_update(item, db_def, alert_type_channels):
                    needs_update = True

                # Check the queue switch, the retry and DLQ settings and the static queue response
                if channel_delivery_needs_update(item, db_def):
                    needs_update = True

                if needs_update:
                    item['id'] = db_def['id']  # Add ID to original item
                    logger.info('Will update %s with id=%s', name, db_def['id'])
                    to_update.append(item)  # Keep original item with env vars for update
                else:
                    logger.info('No update needed for %s', name)

        logger.info('Comparison result: to_create=%d to_update=%d', len(to_create), len(to_update))
        return to_create, to_update

    def _groups_need_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if security groups need update.
        """

        # Get groups from YAML
        yaml_groups = set(item.get('groups', []))

        # Get groups from DB
        db_groups = set()
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                group_ids = opaque.get('security_groups', [])

                # Convert IDs to names
                for group_id in group_ids:
                    for group_name, group_def in self.importer.group_defs.items():
                        group_def_id = int(group_def['id'])
                        group_id_int = int(group_id)
                        if group_def_id == group_id_int:
                            db_groups.add(group_name)
                            break
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        # Return True if groups differ
        if yaml_groups != db_groups:
            logger.info('Groups changed for channel %s: yaml=%s db=%s', item['name'], sorted(yaml_groups), sorted(db_groups))
            return True

        return False

# ################################################################################################################################

    def _gateway_service_list_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if gateway_service_list needs update.
        """
        yaml_list = item.get('gateway_service_list', [])
        yaml_value = lines_to_text(yaml_list) if yaml_list else ''

        db_value = ''
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_value = opaque.get('gateway_service_list', '')
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        if yaml_value != db_value:
            logger.info('gateway_service_list changed for channel %s', item['name'])
            return True

        return False

# ################################################################################################################################

    def _rate_limiting_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if rate_limiting needs update.
        """
        yaml_rate_limiting = item.get('rate_limiting', [])

        db_rate_limiting = []
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_rate_limiting = opaque.get('rate_limiting', [])
        except Exception as exception:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], exception)

        if yaml_rate_limiting != db_rate_limiting:
            logger.info('rate_limiting changed for channel %s', item['name'])
            return True

        return False

# ################################################################################################################################

    def _response_cache_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if response_cache needs update.
        """
        yaml_response_cache = item.get('response_cache', {})

        db_response_cache = {}
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_response_cache = opaque.get('response_cache', {})
        except Exception as exception:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], exception)

        if yaml_response_cache != db_response_cache:
            logger.info('response_cache changed for channel %s', item['name'])
            return True

        return False

# ################################################################################################################################

    def _audit_log_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if the audit log flag needs update - an absent flag means it is on.
        """
        yaml_value = item.get('is_audit_log_active', True)

        db_value = True
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_value = opaque.get('is_audit_log_active', True)
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        if yaml_value != db_value:
            logger.info('is_audit_log_active changed for channel %s: yaml=%s db=%s', item['name'], yaml_value, db_value)
            return True

        # The payload export flag is off unless set, in YAML and in the database alike
        yaml_payload_value = item.get('is_audit_export_payload_active', False)
        db_payload_value = False

        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_payload_value = opaque.get('is_audit_export_payload_active', False)
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        if yaml_payload_value != db_payload_value:
            logger.info('is_audit_export_payload_active changed for channel %s: yaml=%s db=%s',
                item['name'], yaml_payload_value, db_payload_value)
            return True

        return False

# ################################################################################################################################

    def _openapi_flag_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if the OpenAPI flag needs update - an absent flag means the channel is included in OpenAPI documents.
        """
        yaml_value = item.get('should_include_in_openapi', True)

        db_value = True
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_value = opaque.get('should_include_in_openapi', True)
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        if yaml_value != db_value:
            logger.info('should_include_in_openapi changed for channel %s: yaml=%s db=%s', item['name'], yaml_value, db_value)
            return True

        return False

# ################################################################################################################################

    def _deprecation_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if the deprecation attributes need update - absent attributes mean the channel is not deprecated.
        """
        yaml_is_deprecated = item.get('is_deprecated', False)
        yaml_sunset = item.get('deprecation_sunset', '')
        yaml_successor = item.get('deprecation_successor', '')

        db_is_deprecated = False
        db_sunset = ''
        db_successor = ''

        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
                db_is_deprecated = opaque.get('is_deprecated', False)
                db_sunset = opaque.get('deprecation_sunset', '')
                db_successor = opaque.get('deprecation_successor', '')
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        if (yaml_is_deprecated, yaml_sunset, yaml_successor) != (db_is_deprecated, db_sunset, db_successor):
            logger.info('Deprecation attributes changed for channel %s: yaml=%s db=%s', item['name'],
                (yaml_is_deprecated, yaml_sunset, yaml_successor), (db_is_deprecated, db_sunset, db_successor))
            return True

        return False

# ################################################################################################################################

    def _matching_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if the URL matching options need update - an absent option is absent from the database too.
        """
        opaque = {}
        try:
            opaque1 = db_def.get('opaque1')
            if opaque1:
                opaque = loads(opaque1)
        except Exception as e:
            logger.warning('Error parsing opaque for channel %s: %s', item['name'], e)

        for key in _matching_keys:
            yaml_value = item.get(key)
            db_value = opaque.get(key)
            if yaml_value != db_value:
                logger.info('%s changed for channel %s: yaml=%s db=%s', key, item['name'], yaml_value, db_value)
                return True

        return False

# ################################################################################################################################

    def _set_matching_attrs(self, channel_def:'anydict', opaque_attrs:'anydict') -> 'None':
        """ Copies the URL matching options the YAML definition names into the opaque attributes.
        """
        for key in _matching_keys:
            if key in channel_def:
                opaque_attrs[key] = channel_def[key]

# ################################################################################################################################

    def _preprocess_security_groups(self, channel_def:'anydict') -> 'list':
        """ Convert security group names to IDs.
        """
        # This will contain only IDs
        processed_security_groups = []

        # Security groups are optional
        if 'groups' in channel_def and channel_def['groups']:

            # Get information about existing security groups
            for group_name in channel_def['groups']:

                # Check if group exists in importer's groups
                if group_name not in self.importer.group_defs:
                    raise Exception(f'Security group "{group_name}" not found for REST channel "{channel_def["name"]}"')

                # Get the group ID
                group_id = self.importer.group_defs[group_name]['id']
                processed_security_groups.append(group_id)

        # Return what we have to our caller
        return processed_security_groups

    def create_channel_rest(self, channel_def:'anydict', session:'SASession') -> 'any_':
        name = channel_def['name']
        logger.info('Creating REST channel: %s', name)
        logger.info('Channel definition: %s', channel_def)

        alert_attrs = take_alert_attrs(channel_def, alert_type_channels, _connection_type, session)

        # The delivery keys leave the definition too, validated and with their defaults filled in
        prepare_channel_delivery_fields(channel_def, _connection_type)
        delivery_attrs = take_channel_delivery_attrs(channel_def)

        service_name, workflow_name = get_handler_names(channel_def, f'REST channel `{name}`')
        service = get_handler_service(session, service_name)

        security_item = None
        if security_name := channel_def.get('security'):
            logger.info('Security name found: %s', security_name)
            if security_name not in self.importer.sec_defs:
                logger.error('Security definition "%s" not found in sec_defs', security_name)
                raise Exception(f'Security definition "{security_name}" not found for REST channel "{name}"')
            sec_def = self.importer.sec_defs[security_name]
            logger.info('Found security definition: %s', sec_def)
            security_item = get_security_by_id(session, sec_def['id'])
            logger.info('Retrieved security object with id %s for channel %s', sec_def['id'], name)
        else:
            logger.info('No security definition specified for channel %s', name)

        channel = HTTPSOAP(service=service)
        channel.workflow_name = workflow_name
        channel.name = name
        channel.connection = CONNECTION.CHANNEL
        channel.transport = URL_TYPE.PLAIN_HTTP
        channel.url_path = channel_def['url_path']
        channel.method = channel_def.get('method', '') or ''
        channel.is_active = channel_def.get('is_active', True)
        channel.is_internal = False
        channel.soap_action = '' # Must be an empty string

        # Process standard attributes
        for key, value in channel_def.items():
            if key not in _non_column_keys and key != 'service':
                setattr(channel, key, value)

        if security_item:
            channel.security = security_item
            logger.info('Assigned security object to channel %s', name)

        logger.info('Channel created with security_id=%s', channel.security_id)

        # Build opaque attributes
        opaque_attrs = {}

        # Handle security groups
        if channel_def.get('groups'):
            security_groups = self._preprocess_security_groups(channel_def)
            opaque_attrs['security_groups'] = security_groups

        # Handle gateway_service_list
        if gateway_service_list := channel_def.get('gateway_service_list'):
            opaque_attrs['gateway_service_list'] = lines_to_text(gateway_service_list)

        # Handle rate limiting
        if rate_limiting := channel_def.get('rate_limiting'):
            opaque_attrs['rate_limiting'] = rate_limiting

        # Handle response caching
        if response_cache := channel_def.get('response_cache'):
            opaque_attrs['response_cache'] = response_cache

        # The audit log is on unless the YAML definition turns it off
        opaque_attrs['is_audit_log_active'] = channel_def.get('is_audit_log_active', True)

        # Payloads leave with the audit export only if the YAML definition says so
        opaque_attrs['is_audit_export_payload_active'] = channel_def.get('is_audit_export_payload_active', False)

        # The channel is included in OpenAPI documents unless the YAML definition turns it off
        opaque_attrs['should_include_in_openapi'] = channel_def.get('should_include_in_openapi', True)

        # The channel is not deprecated unless the YAML definition turns it on
        is_deprecated = channel_def.get('is_deprecated', False)
        opaque_attrs['is_deprecated'] = is_deprecated
        opaque_attrs['deprecation_sunset'] = channel_def.get('deprecation_sunset', '')
        opaque_attrs['deprecation_successor'] = channel_def.get('deprecation_successor', '')

        # The moment the channel becomes deprecated is recorded for the Deprecation response header
        if is_deprecated:
            now = utcnow()
            opaque_attrs['deprecation_since'] = now.isoformat()
        else:
            opaque_attrs['deprecation_since'] = ''

        # The URL matching options the YAML definition names
        self._set_matching_attrs(channel_def, opaque_attrs)

        # The alert settings, every one of them, over the defaults
        opaque_attrs.update(alert_attrs)

        # The queue switch, the retry and DLQ settings and the static queue response
        opaque_attrs.update(delivery_attrs)

        # How a workflow that handles the channel is started
        start_attrs = get_start_attrs(channel_def, workflow_name, Start_Settings_HTTP, f'REST channel `{channel_def["name"]}`')
        opaque_attrs.update(start_attrs)

        set_instance_opaque_attrs(channel, opaque_attrs)

        session.add(channel)
        return channel

# ################################################################################################################################

    def update_channel_rest(self, channel_def:'anydict', session:'SASession') -> 'any_':

        channel_id = channel_def['id']
        logger.info('Updating REST channel with id=%s', channel_id)
        logger.info('Channel definition: %s', channel_def)

        channel = session.query(HTTPSOAP).filter_by(id=channel_id).one()
        logger.info('Current channel security_id before update: %s', channel.security_id)

        alert_attrs = take_alert_attrs(channel_def, alert_type_channels, _connection_type, session)

        # The delivery keys leave the definition too, validated and with their defaults filled in
        prepare_channel_delivery_fields(channel_def, _connection_type)
        delivery_attrs = take_channel_delivery_attrs(channel_def)

        channel.url_path = channel_def['url_path']

        service_name, workflow_name = get_handler_names(channel_def, f'REST channel `{channel_def["name"]}`')
        channel.service = get_handler_service(session, service_name)
        channel.workflow_name = workflow_name

        # Process standard attributes
        for key, value in channel_def.items():
            if key not in _non_column_keys and key not in ('id', 'service'):
                setattr(channel, key, value)

        # Handle security definition
        logger.info('Checking for security in channel_def: %s', channel_def.get('security'))
        logger.info('Available security definitions: %s', list(self.importer.sec_defs.keys()))
        if (security_name := channel_def.get('security')) is not None:
            logger.info('Security name found: %s', security_name)
            if security_name not in self.importer.sec_defs:
                logger.error('Security definition "%s" not found in sec_defs', security_name)
                raise Exception(f'Security definition "{security_name}" not found for REST channel "{channel_def["name"]}"')

            sec_def = self.importer.sec_defs[security_name]
            logger.info('Found security definition: %s', sec_def)
            security_item = get_security_by_id(session, sec_def['id'])
            channel.security = security_item
            logger.info('Set security object for channel %s with id %s', channel_def['name'], sec_def['id'])
            logger.info('Channel security_id after assignment: %s', channel.security_id)
        else:
            logger.info('No security definition specified for channel %s', channel_def['name'])

        # Build opaque attributes
        opaque_attrs = {}

        # Handle security groups
        if (groups := channel_def.get('groups')) is not None and groups:
            security_groups = self._preprocess_security_groups(channel_def)
            opaque_attrs['security_groups'] = security_groups

        # Handle gateway_service_list
        if gateway_service_list := channel_def.get('gateway_service_list'):
            opaque_attrs['gateway_service_list'] = lines_to_text(gateway_service_list)

        # Handle rate limiting
        if rate_limiting := channel_def.get('rate_limiting'):
            opaque_attrs['rate_limiting'] = rate_limiting

        # Handle response caching
        if response_cache := channel_def.get('response_cache'):
            opaque_attrs['response_cache'] = response_cache

        # The audit log is on unless the YAML definition turns it off
        opaque_attrs['is_audit_log_active'] = channel_def.get('is_audit_log_active', True)

        # Payloads leave with the audit export only if the YAML definition says so
        opaque_attrs['is_audit_export_payload_active'] = channel_def.get('is_audit_export_payload_active', False)

        # The channel is included in OpenAPI documents unless the YAML definition turns it off
        opaque_attrs['should_include_in_openapi'] = channel_def.get('should_include_in_openapi', True)

        # The channel is not deprecated unless the YAML definition turns it on
        is_deprecated = channel_def.get('is_deprecated', False)
        opaque_attrs['is_deprecated'] = is_deprecated
        opaque_attrs['deprecation_sunset'] = channel_def.get('deprecation_sunset', '')
        opaque_attrs['deprecation_successor'] = channel_def.get('deprecation_successor', '')

        # A channel that was already deprecated keeps its original deprecation time,
        # one that becomes deprecated now gets the current time, and clearing the flag clears the time.
        if is_deprecated:
            opaque = parse_instance_opaque_attr(channel)
            if deprecation_since := opaque.get('deprecation_since'):
                pass
            else:
                now = utcnow()
                deprecation_since = now.isoformat()
            opaque_attrs['deprecation_since'] = deprecation_since
        else:
            opaque_attrs['deprecation_since'] = ''

        # The URL matching options the YAML definition names
        self._set_matching_attrs(channel_def, opaque_attrs)

        # The alert settings, every one of them, over the defaults
        opaque_attrs.update(alert_attrs)

        # The queue switch, the retry and DLQ settings and the static queue response
        opaque_attrs.update(delivery_attrs)

        # How a workflow that handles the channel is started
        start_attrs = get_start_attrs(channel_def, workflow_name, Start_Settings_HTTP, f'REST channel `{channel_def["name"]}`')
        opaque_attrs.update(start_attrs)

        set_instance_opaque_attrs(channel, opaque_attrs)

        session.add(channel)
        return channel

# ################################################################################################################################

    def sync_channel_rest(self, channel_list:'anylist', session:'SASession') -> 'listtuple':
        logger.info('Processing %d REST channels from YAML', len(channel_list))

        db_channels = self.get_rest_channels_from_db(session)
        to_create, to_update = self.compare_channel_rest(channel_list, db_channels)

        # Nothing is written before every definition is known to have a URL path of its own,
        # since two channels resolving to one match target leave only one of them reachable.
        ensure_channel_definitions_are_unique(session, to_create + to_update)

        out_created = []
        out_updated = []

        try:
            logger.info('Creating %d new REST channels', len(to_create))
            for item in to_create:
                logger.info('Creating channel: name=%s', item['name'])
                instance = self.create_channel_rest(item, session)
                logger.info('Created channel: name=%s id=%s security_id=%s', instance.name, instance.id, instance.security_id)
                out_created.append(instance)

            logger.info('Updating %d existing REST channels', len(to_update))
            for item in to_update:
                logger.info('Updating channel: name=%s id=%s', item['name'], item['id'])
                instance = self.update_channel_rest(item, session)
                logger.info('Updated channel: name=%s id=%s security_id=%s', instance.name, instance.id, instance.security_id)
                out_updated.append(instance)

            logger.info('Flushing session before commit')
            session.flush()
            logger.info('After flush, checking instances')
            for instance in out_created + out_updated:
                logger.info('After flush - channel: name=%s id=%s security_id=%s', instance.name, instance.id, instance.security_id)

            logger.info('Committing changes: created=%d updated=%d', len(out_created), len(out_updated))
            session.commit()
            logger.info('Successfully committed all changes')

            logger.info('Verifying channels in database after commit')
            for instance in out_created + out_updated:
                session.refresh(instance)
                logger.info('Verified channel: name=%s id=%s security_id=%s', instance.name, instance.id, instance.security_id)

        except Exception:
            session.rollback()
            raise

        return out_created, out_updated

# ################################################################################################################################
# ################################################################################################################################
