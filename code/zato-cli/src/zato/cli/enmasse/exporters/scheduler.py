# -*- coding: utf-8 -*-
"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging

from json import loads as json_loads

# Zato
from zato.cli.enmasse.util.common import text_to_lines
from zato.common.api import SchedulerLink
from zato.common.odb.model import to_json
from zato.common.odb.query import job_list
from zato.common.util.workflow_handler import get_handler_entry, get_start_entry, Start_Settings_Job

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.cli.enmasse.exporter import EnmasseYAMLExporter
    from zato.common.odb.model import Job
    from zato.common.typing_ import anydict, list_

    job_def_list = list_[anydict]
    db_job_list = list_[Job]

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_interval_based_job_attrs = {'weeks', 'days', 'hours', 'minutes', 'seconds', 'repeats'}

# ################################################################################################################################
# ################################################################################################################################

class SchedulerExporter:

    def __init__(self, exporter:'EnmasseYAMLExporter') -> 'None':
        self.exporter = exporter

    def export(self, session:'SASession') -> 'job_def_list':
        """ Exports scheduler job definitions.
        """
        logger.info('Exporting scheduler job definitions')

        db_jobs = job_list(session)

        if not db_jobs:
            logger.info('No scheduler job definitions found in DB')
            return []

        jobs = to_json(db_jobs, return_as_dict=True)

        exported_jobs = []

        for row in jobs:
            # Start with name and service, matching import order
            start_date = row['start_date']
            if not isinstance(start_date, str):
                start_date = str(start_date)

            item = {
                'name': row['name'],
            }
            item.update(get_handler_entry(row['service_name'], row['workflow_name']))
            item['job_type'] = row['job_type']
            item['start_date'] = start_date
            item['is_active'] = row['is_active']

            for attr in ['weeks', 'days', 'hours', 'minutes', 'seconds']:
                if value := row.get(attr):
                    item[attr] = value

            if repeats := row.get('repeats'):
                item['repeats'] = repeats

            if max_repeats := row.get('max_repeats'):
                item['max_repeats'] = max_repeats

            # The extra data is stored as newline-separated text and is exported as a YAML list, one line per item
            if extra := row.get('extra'):
                extra = text_to_lines(extra)
                if extra:
                    item['extra'] = extra

            opaque1 = row.get('opaque1')
            if opaque1:
                opaque_data = json_loads(opaque1) if isinstance(opaque1, str) else opaque1

                # Jobs auto-created for IMAP connections are not exported on their own
                # because they are already fully described by their connection's scheduler fields.
                if opaque_data.get('imap_conn_id'):
                    continue

                # The same goes for every job linked to a connection through the generic link
                # attributes - outgoing REST, outgoing SOAP and health check jobs alike.
                if opaque_data.get(SchedulerLink.Conn_ID):
                    continue

                item.update(get_start_entry(opaque_data, row['workflow_name'], Start_Settings_Job))

                for callback_field in ('on_success_service', 'on_success_job', 'on_error_service', 'on_error_job'):
                    value = opaque_data.get(callback_field)
                    if value:
                        item[callback_field] = value

            exported_jobs.append(item)

        logger.info('Successfully prepared %d scheduler job definitions for export', len(exported_jobs))

        return exported_jobs

# ################################################################################################################################
# ################################################################################################################################
