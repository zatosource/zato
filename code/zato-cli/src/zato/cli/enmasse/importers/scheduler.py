# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from datetime import datetime, timedelta, timezone

# Zato
from zato.cli.enmasse.util import preprocess_item
from zato.cli.enmasse.util.common import get_handler_service
from zato.common.api import Workflow_Handler
from zato.common.odb.model import Job, IntervalBasedJob, to_json
from zato.common.odb.query import job_list
from zato.common.util.api import parse_datetime
from zato.common.util.sql import set_instance_opaque_attrs
from zato.common.util.workflow_handler import get_handler_names, set_start_settings, Start_Settings_Job

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.cli.enmasse.importer import EnmasseYAMLImporter
    from zato.common.typing_ import any_, anydict, anylist, listtuple

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_interval_based_job_attrs = {'weeks', 'days', 'hours', 'minutes', 'seconds', 'repeats'}

# The keys of the service or the workflow that handles a job, set as the relationship and the column of the job
_handler_keys = (Workflow_Handler.Key_Service, Workflow_Handler.Key_Workflow)

# ################################################################################################################################
# ################################################################################################################################

def compute_next_start_date(start_date, job_def):
    """ Compute the next run time for a job based on its start date and interval settings.
    """

    # All start dates are in UTC
    if start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)

    current_time = datetime.now(timezone.utc)

    # If the start date is in the future, respect it and return as is
    if start_date > current_time:
        return start_date

    seconds = job_def.get('seconds', 0)
    minutes = job_def.get('minutes', 0)
    hours = job_def.get('hours', 0)
    days = job_def.get('days', 0)

    # Calculate the total seconds in the interval
    interval_seconds = seconds + (minutes * 60) + (hours * 3600) + (days * 86400)

    # Safety check - don't allow zero interval
    if interval_seconds == 0:
        return start_date

    # Calculate time elapsed since start_date
    time_elapsed = (current_time - start_date).total_seconds()

    # Calculate how many intervals have passed (must be non-negative)
    intervals_passed = max(0, int(time_elapsed / interval_seconds))

    # Calculate the next start date
    next_start = start_date + timedelta(seconds=intervals_passed * interval_seconds)

    # If the calculated next start is in the past, add one more interval
    if next_start <= current_time:
        next_start += timedelta(seconds=interval_seconds)

    return next_start

# ################################################################################################################################
# ################################################################################################################################

class SchedulerImporter:

    def __init__(self, importer:'EnmasseYAMLImporter') -> 'None':

        self.importer = importer
        self.job_defs = {}

# ################################################################################################################################

    def _process_job_defs(self, query_result:'any_', out:'dict') -> 'None':
        definitions = to_json(query_result, return_as_dict=True)
        logger.info('Processing %d scheduler job definitions', len(definitions))

        for item in definitions:
            name = item['name']
            logger.info('Processing scheduler job definition: %s (id=%s)', name, item.get('id'))
            out[name] = item

# ################################################################################################################################

    def get_job_defs_from_db(self, session:'SASession') -> 'anydict':
        out = {}

        logger.info('Retrieving scheduler job definitions from database')
        job_definitions = job_list(session)

        self._process_job_defs(job_definitions, out)
        logger.info('Total scheduler job definitions from DB: %d', len(out))

        for name in out:
            logger.info('DB scheduler job def: name=%s', name)

        return out

# ################################################################################################################################

    def compare_job_defs(self, yaml_defs:'anylist', db_defs:'anydict') -> 'tuple':

        # Find items to create and update
        to_create = []
        to_update = []

        for yaml_def in yaml_defs:
            yaml_def = preprocess_item(yaml_def)
            name = yaml_def['name']

            # A job is handled by exactly one of a service and a workflow
            _ = get_handler_names(yaml_def, f'Scheduler job `{name}`')

            # Update existing definition
            if name in db_defs:
                update_def = yaml_def.copy()
                update_def['id'] = db_defs[name]['id']
                logger.info('Adding to update: %s', update_def)
                to_update.append(update_def)

            # Create new definition
            else:
                logger.info('Adding to create: %s', yaml_def)
                to_create.append(yaml_def)

        return to_create, to_update

# ################################################################################################################################

    def create_job_definition(self, job_def:'anydict', session:'SASession') -> 'any_':

        # Get the service instance, there is none for a job that a workflow handles
        service_name, workflow_name = get_handler_names(job_def, f'Scheduler job `{job_def["name"]}`')
        service = get_handler_service(session, service_name)

        # A workflow is started under the start settings of the job
        if workflow_name:
            set_start_settings(job_def, Start_Settings_Job, f'Scheduler job `{job_def["name"]}`')

        # Parse the start_date from string to datetime object, defaulting to now
        start_date_value = job_def.get('start_date')
        if not start_date_value:
            original_start_date = datetime.now(timezone.utc)
        elif isinstance(start_date_value, datetime):
            original_start_date = start_date_value
        else:
            original_start_date = parse_datetime(start_date_value)

        # Compute the next start date based on current time
        start_date = compute_next_start_date(original_start_date, job_def)

        # Prepare job parameters
        job_id = None
        job_name = job_def['name']
        job_is_active = job_def.get('is_active', False)
        job_type = job_def['job_type']
        job_extra = job_def.get('extra', '')
        if isinstance(job_extra, list):
            job_extra = '\n'.join(str(item) for item in job_extra if item)

        # Create a new job instance
        job = Job(job_id, job_name, job_is_active, job_type, start_date, job_extra, service=service)
        job.workflow_name = workflow_name

        # Add to session and flush to get ID
        session.add(job)
        session.flush()

        # Create the associated IntervalBasedJob
        interval_job = IntervalBasedJob(None, job)

        # Set interval attributes
        for attr in _interval_based_job_attrs:
            if attr in job_def:
                setattr(interval_job, attr, job_def[attr])

        # Add the interval job to the session
        session.add(interval_job)
        session.flush()

        # Set any opaque attributes from the configuration
        set_instance_opaque_attrs(job, job_def, skip=_handler_keys)

        return job

# ################################################################################################################################

    def update_job_definition(self, job_def:'anydict', session:'SASession') -> 'any_':

        job_id = job_def['id']
        def_name = job_def['name']

        logger.info('Updating scheduler job definition: name=%s id=%s', def_name, job_id)

        # Get the job instance
        job = session.query(Job).filter_by(id=job_id).one()

        # The service or the workflow that handles the job, exactly one of them
        service_name, workflow_name = get_handler_names(job_def, f'Scheduler job `{def_name}`')
        job.service = get_handler_service(session, service_name)
        job.workflow_name = workflow_name

        # A workflow is started under the start settings of the job
        if workflow_name:
            set_start_settings(job_def, Start_Settings_Job, f'Scheduler job `{def_name}`')

        # Update all attributes provided in YAML
        for key, value in job_def.items():

            # Handle missing keys
            if key == 'is_active' and value == '':
                value = True

            # Handle start_date conversion from string to datetime if present
            elif key == 'start_date' and value:

                if isinstance(value, datetime):
                    original_start_date = value
                else:
                    original_start_date = parse_datetime(value)
                next_start_date = compute_next_start_date(original_start_date, job_def)

                setattr(job, key, next_start_date)

            # The service and the workflow are set above
            elif key in _handler_keys:
                continue

            # Handle extra - convert list to string if needed
            elif key == 'extra':
                if isinstance(value, list):
                    value = '\n'.join(str(item) for item in value if item)
                setattr(job, key, value)

            # Set all other fields directly, except interval attributes and id
            elif key not in _interval_based_job_attrs:
                setattr(job, key, value)

        # Set any opaque attributes
        set_instance_opaque_attrs(job, job_def, skip=_handler_keys)

        # Get the associated IntervalBasedJob
        interval_job = session.query(IntervalBasedJob).filter_by(job_id=job.id).one()

        # Update interval attributes
        for attr in _interval_based_job_attrs:
            if attr in job_def:
                setattr(interval_job, attr, job_def[attr])

        # Add the updated interval job to the session
        session.add(interval_job)

        session.add(job)
        return job

# ################################################################################################################################

    def sync_job_definitions(self, job_list:'anylist', session:'SASession') -> 'listtuple':
        logger.info('Processing %d scheduler job definitions from YAML', len(job_list))

        db_defs = self.get_job_defs_from_db(session)
        to_create, to_update = self.compare_job_defs(job_list, db_defs)

        out_created = []
        out_updated = []

        try:
            logger.info('Creating new scheduler job definitions: %s', to_create)

            for item in to_create:
                instance = self.create_job_definition(item, session)
                logger.info('Created scheduler job definition: name=%s id=%s', instance.name, instance.id)
                out_created.append(instance)

                # Store the mapping for future reference
                self.job_defs[instance.name] = {
                    'id': instance.id,
                    'name': instance.name,
                }

            logger.info('Updating existing scheduler job definitions: %s', to_update)

            for item in to_update:
                instance = self.update_job_definition(item, session)
                logger.info('Updated scheduler job definition: name=%s id=%s', instance.name, instance.id)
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
