# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from json import loads

# Zato
from zato.cli.enmasse.util import Channel_Delivery_Fields, channel_delivery_needs_update, prepare_channel_delivery_fields, \
    preprocess_item, security_needs_update, take_channel_delivery_attrs
from zato.cli.enmasse.util.alerts import alerts_need_update, take_alert_attrs
from zato.cli.enmasse.util.common import get_handler_service
from zato.common.alerting.object_config import Alerts_Key, alert_type_channels
from zato.common.api import CONNECTION, URL_TYPE, Workflow_Handler
from zato.common.odb.model import HTTPSOAP, Service, to_json
from zato.common.util.channel import ensure_channel_definitions_are_unique
from zato.common.util.sql import get_security_by_id, set_instance_opaque_attrs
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

# Keys that never map to database columns directly - they are handled separately.
_non_column_keys = ('id', 'service', Workflow_Handler.Key_Workflow, Workflow_Handler.Key_Responds,
    Workflow_Handler.Key_Business_Key, 'security', 'groups', 'rate_limiting', 'response_cache', 'use_mtom', 'is_audit_log_active',
    'is_audit_export_payload_active') + Channel_Delivery_Fields

# What the alert settings name the object as in the errors they raise
_connection_type = 'channel_soap'

# ################################################################################################################################
# ################################################################################################################################

class ChannelSOAPImporter:

    def __init__(self, importer:'EnmasseYAMLImporter') -> 'None':
        self.importer = importer

# ################################################################################################################################

    def get_soap_channels_from_db(self, session:'SASession') -> 'anydict':
        out = {}
        logger.info('Retrieving SOAP channels from database')

        query = session.query(HTTPSOAP).\
            filter(HTTPSOAP.connection==CONNECTION.CHANNEL).\
            filter(HTTPSOAP.transport==URL_TYPE.SOAP)
        channels = to_json(query, return_as_dict=True)
        logger.info('Processing %d SOAP channels', len(channels))

        # The name of each service, so that a channel moved to another handler can be told apart
        service_names = {}
        for service in session.query(Service):
            service_names[service.id] = service.name

        for item in channels:
            item = item['fields']
            name = item['name']
            logger.info('Processing SOAP channel: %s (id=%s)', name, item['id'])

            # A channel that a workflow handles has no service
            service_id = item['service_id']
            if service_id is None:
                item['service_name'] = None
            else:
                item['service_name'] = service_names[service_id]

            # Unpack opaque attributes into top-level keys so comparisons see fields
            # like use_mtom, security groups or rate limiting definitions.
            if opaque1 := item.get('opaque1'):
                opaque = loads(opaque1)
                if opaque:
                    item.update(opaque)

            out[name] = item

        return out

# ################################################################################################################################

    def compare_channel_soap(self, yaml_defs:'anylist', db_defs:'anydict') -> 'listtuple':
        to_create = []
        to_update = []

        logger.info('Comparing %d YAML SOAP channels with %d DB SOAP channels', len(yaml_defs), len(db_defs))

        for item in yaml_defs:

            item = preprocess_item(item)
            name = item['name']

            logger.info('Checking YAML SOAP channel: name=%s', name)

            db_def = db_defs.get(name)

            if not db_def:
                logger.info('SOAP channel %s not found in DB, will create new', name)
                _ = get_handler_names(item, f'SOAP channel `{name}`')
                to_create.append(item)
            else:
                logger.info('SOAP channel %s exists in DB with id=%s', name, db_def['id'])

                needs_update = False

                # Compare standard attributes - security, groups, rate limiting and response caching are checked
                # separately and the service name is not a column in the database row (only service_id is).
                for key, value in item.items():

                    if key in ('security', 'security_name', 'groups', 'rate_limiting', 'response_cache', 'service',
                        Workflow_Handler.Key_Workflow, Alerts_Key):
                        continue

                    # The delivery keys are compared on their own, with their defaults standing in for absent values
                    if key in Channel_Delivery_Fields:
                        continue

                    # A field the database row does not have yet means an update too.
                    if key not in db_def:
                        logger.info('Field %s.%s not in DB yet, will update', name, key)
                        needs_update = True
                        break

                    if db_def[key] != value:
                        logger.info('Value mismatch for %s.%s: YAML=%s DB=%s', name, key, value, db_def[key])
                        needs_update = True
                        break

                # Check the service or the workflow that handles the channel
                service_name, workflow_name = get_handler_names(item, f'SOAP channel `{name}`')
                if service_name != db_def['service_name'] or workflow_name != db_def['workflow_name']:
                    logger.info('Handler changed for SOAP channel %s: yaml=%s/%s db=%s/%s', name,
                        service_name, workflow_name, db_def['service_name'], db_def['workflow_name'])
                    needs_update = True

                # Check security definition
                if security_needs_update(item, db_def, self.importer):
                    needs_update = True

                # Check security groups
                if self._groups_need_update(item, db_def):
                    needs_update = True

                # Check rate_limiting
                if self._rate_limiting_needs_update(item, db_def):
                    needs_update = True

                # Check response_cache
                if self._response_cache_needs_update(item, db_def):
                    needs_update = True

                # Check the alert settings
                if alerts_need_update(item, db_def, alert_type_channels):
                    needs_update = True

                # Check the queue switch, the retry and DLQ settings and the static queue response
                if channel_delivery_needs_update(item, db_def):
                    needs_update = True

                if needs_update:
                    item['id'] = db_def['id']
                    logger.info('Will update %s with id=%s', name, db_def['id'])
                    to_update.append(item)
                else:
                    logger.info('No update needed for %s', name)

        logger.info('Comparison result: to_create=%d to_update=%d', len(to_create), len(to_update))
        return to_create, to_update

# ################################################################################################################################

    def _groups_need_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if security groups need update.
        """

        # Get groups from YAML
        yaml_groups = set(item.get('groups', []))

        # Get groups from DB - the DB definition already has its opaque attributes unpacked.
        db_groups = set()
        group_ids = db_def.get('security_groups', [])

        # Convert IDs to names
        for group_id in group_ids:
            for group_name, group_def in self.importer.group_defs.items():
                group_def_id = int(group_def['id'])
                group_id_int = int(group_id)
                if group_def_id == group_id_int:
                    db_groups.add(group_name)
                    break

        # Return True if groups differ
        if yaml_groups != db_groups:
            logger.info('Groups changed for SOAP channel %s: yaml=%s db=%s', item['name'], sorted(yaml_groups), sorted(db_groups))
            return True

        return False

# ################################################################################################################################

    def _rate_limiting_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if rate_limiting needs update.
        """
        yaml_rate_limiting = item.get('rate_limiting', [])
        db_rate_limiting = db_def.get('rate_limiting', [])

        if yaml_rate_limiting != db_rate_limiting:
            logger.info('rate_limiting changed for SOAP channel %s', item['name'])
            return True

        return False

# ################################################################################################################################

    def _response_cache_needs_update(self, item:'anydict', db_def:'anydict') -> 'bool':
        """ Check if response_cache needs update.
        """
        yaml_response_cache = item.get('response_cache', {})
        db_response_cache = db_def.get('response_cache', {})

        if yaml_response_cache != db_response_cache:
            logger.info('response_cache changed for SOAP channel %s', item['name'])
            return True

        return False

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
                    raise Exception(f'Security group "{group_name}" not found for SOAP channel "{channel_def["name"]}"')

                # Get the group ID
                group_id = self.importer.group_defs[group_name]['id']
                processed_security_groups.append(group_id)

        # Return what we have to our caller
        return processed_security_groups

# ################################################################################################################################

    def _build_opaque_attrs(self, channel_def:'anydict') -> 'anydict':
        """ Builds the dictionary of attributes stored in the channel's opaque field.
        """
        opaque_attrs = {}

        # The MTOM toggle for responses
        if 'use_mtom' in channel_def:
            opaque_attrs['use_mtom'] = channel_def['use_mtom']

        # Security groups
        if channel_def.get('groups'):
            security_groups = self._preprocess_security_groups(channel_def)
            opaque_attrs['security_groups'] = security_groups

        # Rate limiting
        if rate_limiting := channel_def.get('rate_limiting'):
            opaque_attrs['rate_limiting'] = rate_limiting

        # Response caching
        if response_cache := channel_def.get('response_cache'):
            opaque_attrs['response_cache'] = response_cache

        # The audit log is on unless the YAML definition turns it off
        opaque_attrs['is_audit_log_active'] = channel_def.get('is_audit_log_active', True)

        # Payloads leave with the audit export only if the YAML definition says so
        opaque_attrs['is_audit_export_payload_active'] = channel_def.get('is_audit_export_payload_active', False)

        # The queue switch, the retry and DLQ settings and the static queue response, validated and with their defaults filled in
        prepare_channel_delivery_fields(channel_def, _connection_type)
        delivery_attrs = take_channel_delivery_attrs(channel_def)
        opaque_attrs.update(delivery_attrs)

        return opaque_attrs

# ################################################################################################################################

    def _get_security_item(self, channel_def:'anydict', session:'SASession') -> 'any_':
        """ Returns the security definition that the YAML definition of a channel names, or None if it names none.
        It is looked up before the channel is built or changed, so that the query does not flush a channel
        that is not complete yet.
        """
        if (security_name := channel_def.get('security')) is not None:
            logger.info('Security name found: %s', security_name)
            if security_name not in self.importer.sec_defs:
                logger.error('Security definition "%s" not found in sec_defs', security_name)
                raise Exception(f'Security definition "{security_name}" not found for SOAP channel "{channel_def["name"]}"')

            sec_def = self.importer.sec_defs[security_name]
            out = get_security_by_id(session, sec_def['id'])
            logger.info('Found security object with id %s for SOAP channel %s', sec_def['id'], channel_def['name'])
        else:
            out = None
            logger.info('No security definition specified for SOAP channel %s', channel_def['name'])

        return out

# ################################################################################################################################

    def create_channel_soap(self, channel_def:'anydict', session:'SASession') -> 'any_':
        name = channel_def['name']
        logger.info('Creating SOAP channel: %s', name)
        logger.info('Channel definition: %s', channel_def)

        alert_attrs = take_alert_attrs(channel_def, alert_type_channels, _connection_type, session)

        service_name, workflow_name = get_handler_names(channel_def, f'SOAP channel `{name}`')
        service = get_handler_service(session, service_name)

        security_item = self._get_security_item(channel_def, session)

        channel = HTTPSOAP(service=service)
        channel.workflow_name = workflow_name
        channel.name = name
        channel.connection = CONNECTION.CHANNEL
        channel.transport = URL_TYPE.SOAP
        channel.url_path = channel_def['url_path']
        channel.method = channel_def.get('method', '') or ''
        channel.is_active = channel_def.get('is_active', True)
        channel.is_internal = False

        # Required SOAP-specific fields
        channel.soap_action = channel_def.get('soap_action', '')
        channel.soap_version = channel_def.get('soap_version', '1.1')

        # Process standard attributes
        for key, value in channel_def.items():
            if key not in _non_column_keys:
                setattr(channel, key, value)

        # Handle security definition
        if security_item is not None:
            channel.security = security_item

        # Fields that are not columns go into the opaque attributes, the alert settings, every one of them, among them.
        opaque_attrs = self._build_opaque_attrs(channel_def)
        opaque_attrs.update(alert_attrs)

        # How a workflow that handles the channel is started
        start_attrs = get_start_attrs(channel_def, workflow_name, Start_Settings_HTTP, f'SOAP channel `{channel_def["name"]}`')
        opaque_attrs.update(start_attrs)

        set_instance_opaque_attrs(channel, opaque_attrs)

        session.add(channel)
        return channel

# ################################################################################################################################

    def update_channel_soap(self, channel_def:'anydict', session:'SASession') -> 'any_':

        channel_id = channel_def['id']
        logger.info('Updating SOAP channel with id=%s', channel_id)
        logger.info('Channel definition: %s', channel_def)

        alert_attrs = take_alert_attrs(channel_def, alert_type_channels, _connection_type, session)

        channel = session.query(HTTPSOAP).filter_by(id=channel_id).one()
        security_item = self._get_security_item(channel_def, session)

        if url_path := channel_def.get('url_path'):
            channel.url_path = url_path

        service_name, workflow_name = get_handler_names(channel_def, f'SOAP channel `{channel_def["name"]}`')
        channel.service = get_handler_service(session, service_name)
        channel.workflow_name = workflow_name

        # Process standard attributes
        for key, value in channel_def.items():
            if key not in _non_column_keys:
                setattr(channel, key, value)

        # Handle security definition
        if security_item is not None:
            channel.security = security_item

        # Fields that are not columns go into the opaque attributes, the alert settings among them,
        # merged with whatever the row already keeps there.
        opaque_attrs = self._build_opaque_attrs(channel_def)
        opaque_attrs.update(alert_attrs)

        # How a workflow that handles the channel is started
        start_attrs = get_start_attrs(channel_def, workflow_name, Start_Settings_HTTP, f'SOAP channel `{channel_def["name"]}`')
        opaque_attrs.update(start_attrs)

        set_instance_opaque_attrs(channel, opaque_attrs)

        session.add(channel)
        return channel

# ################################################################################################################################

    def sync_channel_soap(self, channel_list:'anylist', session:'SASession') -> 'listtuple':
        logger.info('Processing %d SOAP channels from YAML', len(channel_list))

        db_channels = self.get_soap_channels_from_db(session)
        to_create, to_update = self.compare_channel_soap(channel_list, db_channels)

        # Nothing is written before every definition is known to have a URL path of its own,
        # since two channels resolving to one match target leave only one of them reachable.
        ensure_channel_definitions_are_unique(session, to_create + to_update)

        out_created = []
        out_updated = []

        try:
            logger.info('Creating %d new SOAP channels', len(to_create))
            for item in to_create:
                logger.info('Creating SOAP channel: name=%s', item['name'])
                instance = self.create_channel_soap(item, session)
                logger.info('Created SOAP channel: name=%s id=%s security_id=%s', instance.name, instance.id, instance.security_id)
                out_created.append(instance)

            logger.info('Updating %d existing SOAP channels', len(to_update))
            for item in to_update:
                logger.info('Updating SOAP channel: name=%s id=%s', item['name'], item['id'])
                instance = self.update_channel_soap(item, session)
                logger.info('Updated SOAP channel: name=%s id=%s security_id=%s', instance.name, instance.id, instance.security_id)
                out_updated.append(instance)

            logger.info('Committing changes: created=%d updated=%d', len(out_created), len(out_updated))
            session.commit()
            logger.info('Successfully committed all changes')

        except Exception:
            session.rollback()
            raise

        return out_created, out_updated

# ################################################################################################################################
# ################################################################################################################################
