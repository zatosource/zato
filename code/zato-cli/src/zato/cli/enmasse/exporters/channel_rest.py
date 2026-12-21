# -*- coding: utf-8 -*-
"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging

# SQLAlchemy
from sqlalchemy import and_, select

# Zato
from zato.cli.enmasse.util import export_channel_delivery_fields, get_non_default_response_cache
from zato.cli.enmasse.util.alerts import group_alerts
from zato.common.alerting.object_config import Alerts_Key, alert_type_channels
from zato.common.api import CONNECTION, Groups, MISC, URL_TYPE
from zato.common.odb.model import GenericObject, to_json
from zato.common.odb.query import http_soap_list
from zato.common.util.sql import elems_with_opaque
from zato.common.util.workflow_handler import get_handler_entry, get_start_entry, Start_Settings_HTTP

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.cli.enmasse.exporter import EnmasseYAMLExporter
    from zato.common.typing_ import anydict, list_

    channel_def_list = list_[anydict]

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class ChannelExporter:

    def __init__(self, exporter: 'EnmasseYAMLExporter') -> 'None':
        self.exporter = exporter
        self.group_id_to_name = {}

    def _load_security_groups(self, session:'SASession') -> 'None':
        """Load security groups from the database and build an ID to name mapping.
        """
        # Clear existing mapping
        self.group_id_to_name = {}

        # The session belongs to the caller, which goes on to list the channels with it,
        # so this method must not close it.
        query = select(
            GenericObject.id,
            GenericObject.name
        ).where(and_(
            GenericObject.type_ == Groups.Type.Group_Parent,
            GenericObject.subtype == Groups.Type.API_Clients,
        ))

        # Execute the query and get results
        groups = session.execute(query).fetchall()

        # Build ID to name mapping
        for group in groups:
            self.group_id_to_name[group.id] = group.name

        logger.info('Loaded %d security groups', len(self.group_id_to_name))

    def export(self, session: 'SASession') -> 'channel_def_list':
        """ Exports REST Channel definitions.
        """
        logger.info('Exporting REST channel definitions')

        # Load security groups for ID to name conversion
        self._load_security_groups(session)

        # Get channels from database
        db_channels = http_soap_list(
            session,
            connection=CONNECTION.CHANNEL,
            transport=URL_TYPE.PLAIN_HTTP,
            return_internal=False,
        )
        db_channels = to_json(db_channels)

        if not db_channels:
            logger.info('No REST Channel definitions found in DB')
            return []

        # Extract opaque elements including security groups
        db_channels = elems_with_opaque(db_channels)

        exported_channels: 'channel_def_list' = []
        logger.info('Processing %d REST Channel definitions', len(db_channels))

        for channel_row in db_channels:

            logger.debug('Processing REST channel row %s', channel_row.toDict())

            exported_channel: 'anydict' = {
                'name': channel_row.name,
            }
            exported_channel.update(get_handler_entry(channel_row.service_name, channel_row.workflow_name))
            exported_channel.update(get_start_entry(channel_row, channel_row.workflow_name, Start_Settings_HTTP))
            exported_channel['url_path'] = channel_row.url_path

            # Add security definition if present
            if channel_row.security_name:
                exported_channel['security'] = channel_row.security_name

            # Add data_format if not None and not json
            if channel_row.data_format and channel_row.data_format != 'json':
                exported_channel['data_format'] = channel_row.data_format

            # Export security groups directly assigned to the channel
            if security_groups := channel_row.get('security_groups'):
                # Convert group IDs to names
                group_names = []
                for group_id in security_groups:
                    if group_id in self.group_id_to_name:
                        group_names.append(self.group_id_to_name[group_id])
                    else:
                        logger.warning('Security group ID %s not found for channel %s', group_id, channel_row.name)

                # Only add groups if there are any
                if group_names:
                    exported_channel['groups'] = group_names

            if channel_row.method and channel_row.method != MISC.DEFAULT_HTTP_METHOD:
                exported_channel['method'] = channel_row.method

            if channel_row.timeout is not None and channel_row.timeout != MISC.DEFAULT_HTTP_TIMEOUT:
                exported_channel['timeout'] = channel_row.timeout

            if channel_row.content_type:
                exported_channel['content_type'] = channel_row.content_type

            if gateway_service_list := channel_row.get('gateway_service_list'):
                if gateway_service_list.strip():
                    exported_channel['gateway_service_list'] = gateway_service_list.strip().split('\n')

            if rate_limiting := channel_row.get('rate_limiting'):
                exported_channel['rate_limiting'] = rate_limiting

            # Only the response caching fields that differ from the defaults are exported
            if response_cache := channel_row.get('response_cache'):
                response_cache = get_non_default_response_cache(response_cache)
                if response_cache:
                    exported_channel['response_cache'] = response_cache

            # The audit log is on by default so only the off state is exported
            if channel_row.get('is_audit_log_active') is False:
                exported_channel['is_audit_log_active'] = False

            # Payloads leave with the audit export only when the flag is on, so only the on state is exported
            if channel_row.get('is_audit_export_payload_active') is True:
                exported_channel['is_audit_export_payload_active'] = True

            # Channels are included in OpenAPI documents by default so only the off state is exported
            if channel_row.get('should_include_in_openapi') is False:
                exported_channel['should_include_in_openapi'] = False

            # Channels are not deprecated by default so only the deprecated state is exported
            if channel_row.get('is_deprecated') is True:
                exported_channel['is_deprecated'] = True

                if deprecation_sunset := channel_row.get('deprecation_sunset'):
                    exported_channel['deprecation_sunset'] = deprecation_sunset

                if deprecation_successor := channel_row.get('deprecation_successor'):
                    exported_channel['deprecation_successor'] = deprecation_successor

            # The URL matching options are exported only when the channel names them
            if channel_row.get('match_slash') is not None:
                exported_channel['match_slash'] = channel_row.match_slash

            if http_accept := channel_row.get('http_accept'):
                exported_channel['http_accept'] = http_accept

            # The queue switch, the retry and DLQ settings and the static queue response, only what differs from the defaults
            export_channel_delivery_fields(exported_channel, channel_row)

            # Alert settings moved away from their defaults travel as one nested mapping
            alerts = group_alerts(channel_row, alert_type_channels)
            if alerts is not None:
                exported_channel[Alerts_Key] = alerts

            exported_channels.append(exported_channel)

        logger.info('Successfully prepared %d REST Channel definitions for export', len(exported_channels))
        return exported_channels

# ################################################################################################################################
# ################################################################################################################################
