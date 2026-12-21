# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from datetime import datetime, timedelta, timezone
from json import loads
from traceback import format_exc
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# requests
from requests.exceptions import ConnectionError as RequestsConnectionError

# ciso8601
try:
    from zato.common.util.api import parse_datetime
except ImportError:
    from dateutil.parser import parse as parse_datetime

# Zato
from zato.common.api import EMAIL, FileTransfer, SCHEDULER, SchedulerLink, Workflow_Handler, ZATO_NONE
from zato.common.audit_log.scheduler_query import get_chart_data, get_history_page, get_history_since, get_job_aggregates, \
    get_log_entries, get_run_detail, get_timeline_events_since
from zato.common.exception import ServiceMissingException, ZatoException
from zato.common.odb.model import IntervalBasedJob, Job, Service as ServiceModel
from zato.common.util.file_transfer_scheduler import delete_schedule_entry, update_schedule_job_fields
from zato.common.util.imap_scheduler import clear_imap_scheduler_fields, update_imap_scheduler_fields
from zato.common.util.interval import unit_from_interval
from zato.common.util.rest_invocation import clear_linked_job_fields, update_linked_job_fields
from zato.common.typing_ import any_, anydict, anylist, anytuple
from zato.common.util.sql import elems_with_opaque, parse_instance_opaque_attr, set_instance_opaque_attrs
from zato.common.util.time_ import parse_utc
from zato.common.util.workflow_handler import set_start_settings, Start_Settings_Job
from zato.server.scheduler_.adapter import No_Service_Name
from zato.server.service import Int, Bool, List
from zato.server.service.internal import AdminService
from zato.server.service.internal.workflow_handler import ensure_handler

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_service_name_prefix = 'zato.scheduler.job.'
_entity_type = 'scheduler'
_ib_params = ('weeks', 'days', 'hours', 'minutes', 'seconds')
_new_params = ('jitter_ms', 'timezone', 'max_execution_time_ms',
    'on_success_service', 'on_success_job', 'on_error_service', 'on_error_job', Workflow_Handler.Key_Overlap)

# This one is stored in the job's opaque attributes only - it points back to the IMAP connection
# that the job was auto-created for and it must never be sent to the scheduler process itself.
_imap_conn_id_param = 'imap_conn_id'

# These are stored in the job's opaque attributes only - they point back to the connection of any type
# that the job was auto-created for, no matter if it runs scheduled invocations or health checks.
_link_params = list(SchedulerLink.FieldList)

# The key in a job's extra data under which an IMAP-linked job stores the service
# that is to be invoked once per each message received.
_imap_extra_service = EMAIL.IMAP.Scheduler.Extra_Service

# The key in a job's extra data under which an IMAP-linked job stores the invoke-with mode,
# i.e. whether the service receives whole messages or their individual attachments.
_imap_extra_invoke_with = EMAIL.IMAP.Scheduler.Extra_Invoke_With

_opaque_stale_keys = frozenset(_ib_params + (
    'repeats', 'service', 'name', 'is_active', 'job_type', 'start_date', 'extra', 'id',
))

# What an optional input contains when the caller did not send it at all - none of these
# may be taken for a value the caller actually asked for.
_not_sent = ('', None, ZATO_NONE)

# A job nobody said anything about is on
_default_is_active = True

# The largest interval part or number of repeats that an Integer column stores on every supported database
_interval_part_max = 2_147_483_647

default_page = 1
default_page_size = 50

# ################################################################################################################################
# ################################################################################################################################

def _job_service_name(job:'any_') -> 'any_':
    """ Returns the name of the service of a job, or None for a job handled by a workflow.
    """
    if job.service:
        out = job.service.name
    else:
        out = None

    return out

# ################################################################################################################################

def _item_by_id(items:'anylist', id_:'int') -> 'anydict | None':
    for item in items:
        if item['id'] == id_:
            return item
    return None

# ################################################################################################################################

def _parse_optional_time(value:'any_') -> 'datetime | None':
    """ Parses an optional ISO 8601 timestamp of the input, None when the caller did not send one.
    """
    if value in _not_sent:
        out = None
    else:
        out = parse_utc(value)

    return out

# ################################################################################################################################

def _local_start_date(cid:'str', start_date:'datetime', timezone_name:'any_') -> 'datetime':
    """ Returns the start date of a job as a local time of the timezone of the job, or of UTC for a job without one,
    which is the form that the column of the start date and the scheduler both read.
    """
    # A start date without an offset is a local time of the job already ..
    if start_date.tzinfo is None:
        return start_date

    # .. a start date with an offset is converted to the timezone of the job ..
    if timezone_name in _not_sent:
        zone = timezone.utc
    else:
        try:
            zone = ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ZatoException(cid, f'Timezone `{timezone_name}` does not exist')

    # .. and its offset is dropped, since the column of the start date has none.
    out = start_date.astimezone(zone).replace(tzinfo=None)
    return out

# ################################################################################################################################

def _keep_unsent_job_fields(self:'any_', input:'any_') -> 'None':
    """ Fills the input of an edit in with what the job already has wherever the caller said nothing.
    An edit arriving from one screen knows nothing about the fields another screen owns, so a field
    that was not sent must keep its value rather than be stored empty.
    """
    # stdlib
    from contextlib import closing

    with closing(self.odb.session()) as session:
        job_row = session.query(Job).filter_by(id=input.id).first()

        # The job may be gone by now, in which case the edit will fail further down anyway
        if not job_row:
            return

        existing_is_active = job_row.is_active
        existing_opaque = parse_instance_opaque_attr(job_row)

    # A timezone that the caller sent empty is being removed, which is different from not being sent at all
    payload = self.request.payload
    sent_params = payload if isinstance(payload, dict) else {}

    # The optional fields - run timeouts, jitter, timezone and the four hooks
    for param in _new_params:
        if input.get(param) in _not_sent:
            if param == 'timezone' and param in sent_params:
                continue
            existing_value = existing_opaque.get(param)
            if existing_value:
                input[param] = existing_value

    # .. and the switch itself, so that an edit which does not name it never turns a job
    # .. back on that somebody switched off elsewhere.
    if input.get('is_active') in _not_sent:
        input.is_active = existing_is_active

# ################################################################################################################################
# ################################################################################################################################

def _get_job_summaries(server:'any_') -> 'anylist':
    """ Returns runtime job summaries from the scheduler daemon, merged with each job's
    history aggregates from the audit log. Environments that run without a scheduler,
    e.g. quickstart ones created with --no-scheduler, get an empty list so that job listings
    can still be served from the ODB, only without any last-run details.
    """
    try:
        out = server._scheduler.get_job_summaries()
    except RequestsConnectionError:
        logger.info('Scheduler unreachable, returning no job summaries')
        return []

    # The scheduler knows only scheduling state - what each job has done comes from the audit log
    aggregates = get_job_aggregates()

    for summary in out:

        if aggregate := aggregates.get(summary['name']):
            summary.update(aggregate)

        # A job that never ran has no history at all
        else:
            summary['last_outcome'] = None
            summary['last_duration_ms'] = None
            summary['last_run_utc'] = None
            summary['recent_outcomes'] = []
            summary['outcome_counts'] = {
                SCHEDULER.OUTCOME.OK: 0,
                SCHEDULER.OUTCOME.ERROR: 0,
                SCHEDULER.OUTCOME.TIMEOUT: 0,
                SCHEDULER.OUTCOME.RUNNING: 0,
                SCHEDULER.OUTCOME.SKIPPED_ALREADY_IN_FLIGHT: 0,
            }

    return out

# ################################################################################################################################
# ################################################################################################################################

def _map_job_summaries(summaries:'anylist') -> 'anytuple':
    """ Maps runtime job summaries by ID, with a lookup by name for jobs whose IDs changed, e.g. after a redeployment.
    """
    summary_by_id = {}
    summary_by_name = {}

    for summary in summaries:
        name = summary['name']
        summary_by_id[summary['id']] = summary

        # Two summaries may share a name if runtime IDs diverged from ODB ones -
        # keep the one with the newest last run time so a stale leftover cannot shadow the live entry.
        existing = summary_by_name.get(name)

        if existing is None:
            summary_by_name[name] = summary
            continue

        last_run_utc = summary['last_run_utc']

        if last_run_utc:
            existing_last_run = existing['last_run_utc']
            if existing_last_run is None:
                summary_by_name[name] = summary
            elif last_run_utc > existing_last_run:
                summary_by_name[name] = summary

    out = summary_by_id, summary_by_name
    return out

# ################################################################################################################################
# ################################################################################################################################

class _SchedulerAdmin(AdminService):
    """ Base class for scheduler administration services.
    """

    def _service_by_name(self, service_name:'str') -> 'bool':
        """ Returns True if the service is deployed on this server.
        """
        return service_name in self.server.service_store.name_to_impl_name

    def _job_name_by_id(self, job_id:'int') -> 'str':
        """ Returns a job's name by its ODB ID, an empty string when there is no such job -
        the history readers key on the name and return nothing for an empty one.
        """
        from contextlib import closing

        with closing(self.odb.session()) as session:
            job_row = session.query(Job).filter_by(id=job_id).first()

        if job_row:
            out = job_row.name
        else:
            out = ''

        return out

    def _enrich_job(self, item:'anydict') -> 'anydict':
        """ Adds resolved service_name and service_id to a job dict, both of which are None for a job
        handled by a workflow.
        """
        out = dict(item)
        service_name = item['service']
        out['service_name'] = service_name
        if service_name and self._service_by_name(service_name):
            out['service_id'] = self.server.service_store.get_service_id_by_name(service_name)
        else:
            out['service_id'] = None
        return out

# ################################################################################################################################
# ################################################################################################################################

def _create_edit(self:'any_', action:'str') -> 'None':
    """Creating and updating a job using ODB."""

    # stdlib
    from contextlib import closing

    input = self.request.input

    self.logger.info('_create_edit: action=%s input=%s', action, input)

    job_type = input.job_type
    name = input.name
    service_name = input.service
    workflow_name = input.workflow
    logger = self.logger
    cid = self.cid

    # Note whether the caller is the IMAP connection layer - if it is not, and the job has a link
    # to an IMAP connection, the connection's own scheduler fields will be updated after the job is saved.
    input_had_imap_conn_id = bool(input.get(_imap_conn_id_param))

    # The same applies to the generic connection link, e.g. an outgoing REST or SOAP connection
    # whose scheduled invocations or health checks this job runs.
    input_had_link = bool(input.get(SchedulerLink.Conn_ID))

    if job_type not in (SCHEDULER.JOB_TYPE.ONE_TIME, SCHEDULER.JOB_TYPE.INTERVAL_BASED):
        msg = f'Unrecognized job type [{job_type}]'
        logger.error(msg)
        raise ZatoException(cid, msg)

    with closing(self.odb.session()) as session:
        job_rows = session.query(Job.id, Job.name).all()
        jobs = [{'id': row.id, 'name': row.name} for row in job_rows]

    def _other_same_name(jid:'int | None') -> 'anydict | None':
        for job in jobs:
            if job['name'] == name and job['id'] != jid:
                return job
        return None

    if action == 'create':
        existing_one = _other_same_name(None)
    else:
        existing_one = _other_same_name(input.id)

    if existing_one:
        if input.get('should_ignore_existing'):
            return
        raise ZatoException(cid, f'Job `{name}` already exists')

    # A job is handled by exactly one of a service and a workflow ..
    ensure_handler(self, service_name, workflow_name, f'Job `{name}`')

    # .. a workflow is started under the start settings of the job ..
    if workflow_name:
        set_start_settings(input, Start_Settings_Job, f'Job `{name}`')

    # .. and a service that handles a job must exist.
    if service_name:
        if not self._service_by_name(service_name):
            msg = f'Service `{service_name}` does not exist'
            logger.info(msg)
            raise ServiceMissingException(cid, msg)

    # An edit only ever changes what it names - everything the caller left out is read back
    # from the job before anything else looks at the input.
    if action == 'edit':
        _keep_unsent_job_fields(self, input)

    extra = input.extra
    if extra is None:
        extra = ''

    is_active = input.is_active
    if is_active in _not_sent:
        is_active = _default_is_active

    start_date = parse_datetime(input.start_date)
    start_date = _local_start_date(cid, start_date, input.timezone)
    start_iso = start_date.isoformat()

    if action == 'edit':
        old = _item_by_id(jobs, input.id)
        if not old:
            raise ZatoException(cid, f'Job `{input.id}` not found')
        data = dict(old)
    else:
        data = {}

    # The scheduler receives the service of a job that a workflow handles as an empty name
    if service_name is None:
        scheduler_service_name = No_Service_Name
    else:
        scheduler_service_name = service_name

    data.update({
        'name': name,
        'is_active': is_active,
        'job_type': job_type,
        'start_date': start_iso,
        'service': scheduler_service_name,
        'workflow': workflow_name,
        'extra': extra if extra else None,
    })

    for k in _ib_params + ('repeats',):
        val = input.get(k)
        if val == ZATO_NONE:
            val = None
        data[k] = val

    for k in _new_params:
        val = input.get(k)
        if val == ZATO_NONE:
            val = None
        if val is not None and val != '':
            data[k] = val

    if job_type == SCHEDULER.JOB_TYPE.INTERVAL_BASED:
        if not any(input.get(key) for key in _ib_params):
            msg = "At least one of ['weeks', 'days', 'hours', 'minutes', 'seconds'] must be given"
            logger.error(msg)
            raise ZatoException(cid, msg)
        for param in _ib_params + ('repeats',):
            value = input.get(param)
            if value == ZATO_NONE or value is None or value == '':
                data[param] = 0
            else:
                value = int(value)
                if not 0 <= value <= _interval_part_max:
                    msg = f'`{param}` must be between 0 and {_interval_part_max}, not {value}'
                    logger.error(msg)
                    raise ZatoException(cid, msg)
                data[param] = value
    else:
        for param in _ib_params + ('repeats',):
            data[param] = None

    try:
        with closing(self.odb.session()) as session:
            # A job handled by a workflow has no service row
            if service_name:
                service_row = session.query(ServiceModel).filter_by(name=service_name).first()
                if not service_row:
                    raise ZatoException(cid, f'Service `{service_name}` not found in ODB')
            else:
                service_row = None

            if action == 'edit':
                job_row:'any_' = session.query(Job).filter_by(id=input.id).first()
                if not job_row:
                    raise ZatoException(cid, f'Job `{input.id}` not found')
                previous_name = job_row.name
                job_row.name = name
                job_row.is_active = is_active
                job_row.job_type = job_type
                job_row.start_date = start_date
                job_row.service = service_row
                job_row.workflow_name = workflow_name
                job_row.extra = extra if extra else None
            else:
                previous_name = name
                job_row = Job()
                job_row.name = name
                job_row.is_active = is_active
                job_row.job_type = job_type
                job_row.start_date = start_date
                job_row.service = service_row
                job_row.workflow_name = workflow_name
                job_row.extra = extra if extra else None
                session.add(job_row)
                session.flush()

            if job_type == SCHEDULER.JOB_TYPE.INTERVAL_BASED:
                ib = session.query(IntervalBasedJob).filter_by(job_id=job_row.id).first()
                if not ib:
                    ib = IntervalBasedJob()
                    ib.job = job_row
                    session.add(ib)

                ib.weeks = data['weeks']
                ib.days = data['days']
                ib.hours = data['hours']
                ib.minutes = data['minutes']
                ib.seconds = data['seconds']
                ib.repeats = data['repeats']

            # An empty value must not overwrite a link stored previously, e.g. when the edit comes
            # from the scheduler's own UI which does not include this parameter in its forms.
            if not input_had_imap_conn_id:
                existing_opaque = parse_instance_opaque_attr(job_row)
                if existing_link := existing_opaque.get(_imap_conn_id_param):
                    input.imap_conn_id = existing_link

            # The same protection applies to the generic connection link
            if not input_had_link:
                existing_opaque = parse_instance_opaque_attr(job_row)
                for link_param in _link_params:
                    if existing_value := existing_opaque.get(link_param):
                        input[link_param] = existing_value

            set_instance_opaque_attrs(job_row, input, only=list(_new_params) + [_imap_conn_id_param] + _link_params)

            if job_row.opaque1:
                from json import loads as json_loads, dumps as json_dumps
                opaque = json_loads(job_row.opaque1)
                for stale_key in _opaque_stale_keys:
                    opaque.pop(stale_key, None)
                if not opaque.get('timezone'):
                    opaque.pop('timezone', None)
                job_row.opaque1 = json_dumps(opaque)

            session.add(job_row)
            session.commit()

            data['id'] = job_row.id
            job_id = job_row.id

            # Read the link back after the commit - it may come from a previous save rather than from this input
            job_opaque = parse_instance_opaque_attr(job_row)

        logger.debug('_create_edit action=%s job_id=%s data=%s', action, job_id, data)

        # The run state is kept by job name, and a renamed job leaves none under its previous name
        # that a job created later with that name would continue
        if previous_name != name:
            self.server._scheduler_run_state.delete(previous_name)

        if action == 'create':
            self.server._scheduler.create_job(job_id, data)
            logger.debug('_create_edit: create_job returned for job_id=%s', job_id)
        else:
            self.server._scheduler.edit_job(job_id, data)
            logger.debug('_create_edit: edit_job returned for job_id=%s', job_id)

        # An edit made directly in the scheduler is written back to the IMAP connection that this job is linked to,
        # so the connection never shows a stale description of its job. Edits that come from the IMAP layer itself
        # are skipped because that layer updates the connection on its own.
        if action == 'edit':
            if not input_had_imap_conn_id:
                if job_type == SCHEDULER.JOB_TYPE.INTERVAL_BASED:
                    if imap_conn_id := job_opaque.get(_imap_conn_id_param):
                        run = unit_from_interval(data['weeks'], data['days'], data['hours'], data['minutes'], data['seconds'])

                        # The job's own service is the internal dispatch service so the one to write back
                        # is the per-message target service carried in the job's extra data, along with
                        # the invoke-with mode. If the extra data does not describe them, only the interval
                        # and start date are written back.
                        target_service = None
                        invoke_with = None
                        if extra:
                            try:
                                extra_data = loads(extra)
                            except ValueError:
                                extra_data = None
                            if extra_data:
                                target_service = extra_data.get(_imap_extra_service)
                                invoke_with = extra_data.get(_imap_extra_invoke_with)

                        with closing(self.odb.session()) as session:
                            update_imap_scheduler_fields(
                                session, imap_conn_id, run.run_every, run.run_unit, start_iso, target_service,
                                invoke_with, job_id)

        # Likewise, an edit made directly in the scheduler is written back to the connection of any type
        # that this job is linked to, no matter if the job runs scheduled invocations or health checks.
        if action == 'edit':
            if not input_had_link:
                if job_type == SCHEDULER.JOB_TYPE.INTERVAL_BASED:
                    if link_conn_id := job_opaque.get(SchedulerLink.Conn_ID):
                        link_kind = job_opaque[SchedulerLink.Kind]
                        link_conn_type = job_opaque[SchedulerLink.Conn_Type]
                        run = unit_from_interval(data['weeks'], data['days'], data['hours'], data['minutes'], data['seconds'])

                        # A file transfer job's link kind is the id of the schedule entry it belongs to,
                        # stored in the list of schedules the connection has ..
                        if link_conn_type in FileTransfer.ConnTypeList:
                            with closing(self.odb.session()) as session:
                                update_schedule_job_fields(session, link_conn_id, link_kind, run.run_every, run.run_unit,
                                    start_iso, job_id, is_active)

                        # .. other connection types describe their linked job in their own opaque fields.
                        else:
                            with closing(self.odb.session()) as session:
                                update_linked_job_fields(session, link_conn_id, link_conn_type, link_kind, run.run_every,
                                    run.run_unit, start_iso, job_id)

        self.response.payload.id = job_row.id
        self.response.payload.name = input.name
    except Exception:
        logger.error('Could not complete the request, e:`%s`', format_exc())
        raise

# ################################################################################################################################
# ################################################################################################################################

class _CreateEdit(_SchedulerAdmin):
    """ A base class for both creating and editing scheduler jobs.
    """
    input = 'name', '-is_active', 'job_type', '-service', '-workflow', 'start_date', \
        Int('-id'), '-extra', '-weeks', '-days', '-hours', '-minutes', '-seconds', '-repeats', \
        '-cron_definition', '-should_ignore_existing', \
        '-jitter_ms', '-timezone', '-max_execution_time_ms', \
        '-on_success_service', '-on_success_job', '-on_error_service', '-on_error_job', '-workflow_overlap', \
        Int('-imap_conn_id'), '-link_conn_type', Int('-link_conn_id'), '-link_kind'
    output = '-id', '-name', '-cron_definition'

    def handle(self):
        _create_edit(self, self.__class__.__name__.lower())

# ################################################################################################################################
# ################################################################################################################################

class _Get(_SchedulerAdmin):
    """ Base class for services that return scheduler job data.
    """
    output = 'id', 'name', 'is_active', 'job_type', 'start_date', '-service_id', '-service_name', '-workflow_name', \
        '-workflow_overlap', '-extra', '-weeks', '-days', '-hours', '-minutes', '-seconds', '-repeats', '-cron_definition', \
        '-jitter_ms', '-timezone', '-max_execution_time_ms', \
        '-on_success_service', '-on_success_job', '-on_error_service', '-on_error_job', \
        '-imap_conn_id', '-link_conn_type', '-link_conn_id', '-link_kind', '-last_run_utc', Int('-last_duration_ms')

# ################################################################################################################################
# ################################################################################################################################

class GetList(_Get):
    """ Returns a list of all jobs defined in the scheduler.
    """
    name = _service_name_prefix + 'get-list'
    _filter_by = Job.name,

    input = Int('-cur_page'), Bool('-paginate'), '-query', '-service_name'

    def handle(self):
        from contextlib import closing
        from zato.common.odb.query import job_list

        input = self.request.input

        with closing(self.odb.session()) as session:

            search_result = self._search(job_list, session, input.get('service_name'), False)

            data = elems_with_opaque(search_result)

            items = []
            for row in data:
                row['service'] = row.pop('service_name')
                row['start_date'] = row['start_date'].isoformat()
                items.append(self._enrich_job(row))

        # Map runtime summaries by ID, with a lookup by name for jobs whose IDs changed, e.g. after a redeployment ..
        summary_by_id, summary_by_name = _map_job_summaries(_get_job_summaries(self.server))

        # .. and attach the last run details to each job - the time is an empty string
        # .. and the duration is None for jobs that never ran.
        for item in items:
            summary = summary_by_id.get(item['id'])
            if summary is None:
                summary = summary_by_name.get(item['name'])

            if summary is None:
                item['last_run_utc'] = ''
                item['last_duration_ms'] = None
            else:
                last_run_utc = summary['last_run_utc']
                if last_run_utc is None:
                    last_run_utc = ''
                item['last_run_utc'] = last_run_utc
                item['last_duration_ms'] = summary['last_duration_ms']

        self.response.payload = items

# ################################################################################################################################
# ################################################################################################################################

class GetByID(_Get):
    """ Returns a job by its ID.
    """
    name = _service_name_prefix + 'get-by-id'

    input = Int('id')

    def handle(self) -> 'None':
        from contextlib import closing
        from zato.common.odb.model import Job, IntervalBasedJob

        item = None
        job_id = self.request.input.id

        with closing(self.odb.session()) as session:
            job = session.query(Job).filter_by(id=job_id).first()
            if job:
                item = {'id': job.id, 'name': job.name, 'is_active': job.is_active, 'job_type': job.job_type,
                        'start_date': job.start_date.isoformat(), 'service': _job_service_name(job),
                        'workflow_name': job.workflow_name, 'extra': job.extra}
                item.update(parse_instance_opaque_attr(job))
                ib = session.query(IntervalBasedJob).filter_by(job_id=job.id).first()
                if ib:
                    item['weeks'] = ib.weeks
                    item['days'] = ib.days
                    item['hours'] = ib.hours
                    item['minutes'] = ib.minutes
                    item['seconds'] = ib.seconds
                    item['repeats'] = ib.repeats

        if not item:
            self.logger.info('Job %s not found in ODB, returning empty response', job_id)
            self.response.payload = {}
            return

        result = get_history_page(job_id, item['name'], 0, 10, SCHEDULER.OUTCOME.All)
        records = result['records']

        last_outcome = None
        last_duration_ms = None
        recent_outcomes:'anylist' = []

        if records:
            last_record = records[-1]
            last_outcome = last_record['outcome']

            for idx in range(len(records) - 1, -1, -1):
                rec_duration = records[idx]['duration_ms']
                if rec_duration is not None:
                    last_duration_ms = rec_duration
                    break

            for rec in records:
                recent_outcomes.append(rec['outcome'])

        item['last_outcome'] = last_outcome
        item['last_duration_ms'] = last_duration_ms
        item['recent_outcomes'] = recent_outcomes

        self.response.payload = self._enrich_job(item)

# ################################################################################################################################
# ################################################################################################################################

class GetByName(_Get):
    """ Returns a job by its name.
    """
    name = _service_name_prefix + 'get-by-name'

    input = 'name'

    def handle(self):
        from contextlib import closing
        from zato.common.odb.model import Job, IntervalBasedJob
        item = None
        with closing(self.odb.session()) as session:
            job = session.query(Job).filter_by(name=self.request.input.name).first()
            if job:
                item = {'id': job.id, 'name': job.name, 'is_active': job.is_active, 'job_type': job.job_type,
                        'start_date': job.start_date.isoformat(), 'service': _job_service_name(job),
                        'workflow_name': job.workflow_name, 'extra': job.extra}
                item.update(parse_instance_opaque_attr(job))
                ib = session.query(IntervalBasedJob).filter_by(job_id=job.id).first()
                if ib:
                    item['weeks'] = ib.weeks
                    item['days'] = ib.days
                    item['hours'] = ib.hours
                    item['minutes'] = ib.minutes
                    item['seconds'] = ib.seconds
                    item['repeats'] = ib.repeats
        if not item:
            raise ZatoException(self.cid, 'Job not found')
        self.response.payload = self._enrich_job(item)

# ################################################################################################################################
# ################################################################################################################################

class Create(_CreateEdit):
    """ Creates a new scheduler's job.
    """
    name = _service_name_prefix + 'create'

# ################################################################################################################################
# ################################################################################################################################

class Edit(_CreateEdit):
    """ Updates a scheduler's job.
    """
    name = _service_name_prefix + 'edit'

# ################################################################################################################################
# ################################################################################################################################

class Delete(_SchedulerAdmin):
    """ Deletes a scheduler's job.
    """
    name = _service_name_prefix + 'delete'

    input = Int('id'),

    def handle(self):
        from contextlib import closing
        from zato.common.odb.model import Job, IntervalBasedJob
        try:
            with closing(self.odb.session()) as session:
                job_row = session.query(Job).filter_by(id=self.request.input.id).first()
                if not job_row:
                    raise ZatoException(self.cid, 'Job not found')

                job_id = job_row.id

                # Read the link to an IMAP connection, if any, before the row is deleted
                job_opaque = parse_instance_opaque_attr(job_row)

                job_name = job_row.name

                session.query(IntervalBasedJob).filter_by(job_id=job_row.id).delete()
                session.delete(job_row)
                session.commit()

            # The run state of the job goes after the commit, so no reload of the worker deletes the run state
            # of a job that its ODB read did not return, which may be a job created after that read
            self.server._scheduler_run_state.delete(job_name)

            self.server._scheduler.delete_job(job_id)

            # The job was auto-created for an IMAP connection so the connection's scheduler fields
            # are cleared now - otherwise it would still describe a job that no longer exists.
            if imap_conn_id := job_opaque.get(_imap_conn_id_param):
                with closing(self.odb.session()) as session:
                    clear_imap_scheduler_fields(session, imap_conn_id)

            # The same applies to jobs auto-created for connections of any other type,
            # no matter if the job ran scheduled invocations or health checks.
            if link_conn_id := job_opaque.get(SchedulerLink.Conn_ID):
                link_kind = job_opaque[SchedulerLink.Kind]
                link_conn_type = job_opaque[SchedulerLink.Conn_Type]

                # A file transfer job's link kind is the id of the schedule entry it belongs to -
                # the entry goes away with the job because a schedule without a job would never run ..
                if link_conn_type in FileTransfer.ConnTypeList:
                    with closing(self.odb.session()) as session:
                        delete_schedule_entry(session, link_conn_id, link_kind)

                # .. other connection types clear the fields describing the job from their opaque attributes.
                else:
                    with closing(self.odb.session()) as session:
                        clear_linked_job_fields(session, link_conn_id, link_conn_type, link_kind)

        except Exception:
            self.logger.error('Could not delete the job, e:`%s`', format_exc())
            raise

# ################################################################################################################################
# ################################################################################################################################

class Execute(_SchedulerAdmin):
    """ Executes a scheduler's job.
    """
    name = _service_name_prefix + 'execute'

    input = Int('job_id'),

    def handle(self):
        try:
            from contextlib import closing
            from zato.common.odb.model import Job
            with closing(self.odb.session()) as session:
                job_row = session.query(Job).filter_by(id=self.request.input.job_id).first()
            if not job_row:
                raise ZatoException(self.cid, 'Job not found')

            self.server._scheduler.execute_job(job_row.id, job_row.name)
        except Exception:
            self.logger.error('Could not execute the job, e:`%s`', format_exc())
            raise

# ################################################################################################################################
# ################################################################################################################################

class GetHistory(_SchedulerAdmin):
    """ Returns paginated execution history for a scheduler job.
    """
    name = _service_name_prefix + 'get-history'

    input = Int('id'), Int('-page'), Int('-page_size'), '-since_timestamp', '-since_iso', List('-outcomes'), List('-running_runs')

    def handle(self) -> 'None':
        try:
            job_id = self.request.input.id
            since_timestamp = self.request.input.get('since_timestamp')
            since_iso = self.request.input.get('since_iso')
            outcomes = self.request.input.get('outcomes')

            # The range the page shows reaches back to this moment, when the page chose one
            range_since = _parse_optional_time(since_iso)
            if not outcomes:
                outcomes = SCHEDULER.OUTCOME.All

            job_name = self._job_name_by_id(job_id)

            if since_timestamp:

                # The run numbers arrive as strings from the network, hence the conversion
                running_runs = []
                for run in self.request.input.get('running_runs') or []:
                    running_runs.append(int(run))

                since = parse_utc(since_timestamp)
                result = get_history_since(job_id, job_name, since, outcomes, running_runs, range_since)
                self.response.payload = {'rows': result['rows'], 'total': result['total']}
            else:
                page = self.request.input.get('page')
                if not page:
                    page = default_page

                page_size = self.request.input.get('page_size')
                if not page_size:
                    page_size = default_page_size

                offset = (page - 1) * page_size

                result = get_history_page(job_id, job_name, offset, page_size, outcomes, range_since)

                self.response.payload = {
                    'rows': result['records'],
                    'total': result['total'],
                    'page': page,
                    'page_size': page_size,
                }

        except Exception:
            self.logger.error('Could not get job history, e:`%s`', format_exc())
            raise

# ################################################################################################################################
# ################################################################################################################################

class GetRunDetail(_SchedulerAdmin):
    """ Returns a single execution record by run number with prev/next navigation metadata.
    """
    name = _service_name_prefix + 'get-run-detail'

    input = Int('job_id'), Int('current_run')

    def handle(self) -> 'None':
        job_id = self.request.input.job_id
        job_name = self._job_name_by_id(job_id)

        result = get_run_detail(job_id, job_name, self.request.input.current_run)
        self.response.payload = result

# ################################################################################################################################
# ################################################################################################################################

class GetLastRunList(_SchedulerAdmin):
    """ Returns last run times for a list of jobs, based on the scheduler's runtime summaries.
    """
    name = _service_name_prefix + 'get-last-run-list'

    input = List('id_list')

    def handle(self) -> 'None':
        from contextlib import closing

        # The IDs arrive as strings from the network, hence the conversion ..
        id_list = set()
        for job_id in self.request.input.id_list:
            id_list.add(int(job_id))

        # .. map each requested ID to its name so that jobs can also be matched by name
        # .. if their IDs changed, e.g. after a redeployment ..
        name_by_id = {}
        with closing(self.odb.session()) as session:
            job_rows = session.query(Job).all()
            for job in job_rows:
                if job.id in id_list:
                    name_by_id[job.id] = job.name

        # .. one call returns runtime summaries for all jobs ..
        summary_by_id, summary_by_name = _map_job_summaries(_get_job_summaries(self.server))

        # .. and each requested job is looked up by ID first and by name second - the last run time
        # .. is an empty string and the duration is None for jobs that never ran.
        items = []
        for job_id in id_list:
            summary = summary_by_id.get(job_id)
            if summary is None:
                name = name_by_id.get(job_id)
                summary = summary_by_name.get(name)

            if summary is None:
                last_run_utc = ''
                last_duration_ms = None
            else:
                last_run_utc = summary['last_run_utc']
                if last_run_utc is None:
                    last_run_utc = ''
                last_duration_ms = summary['last_duration_ms']

            items.append({'id': job_id, 'last_run_utc': last_run_utc, 'last_duration_ms': last_duration_ms})

        self.response.payload = {'items': items}

# ################################################################################################################################
# ################################################################################################################################

class GetLogEntries(_SchedulerAdmin):
    """ Returns log entries for a specific execution record, supporting incremental fetching.
    """
    name = _service_name_prefix + 'get-log-entries'

    input = Int('job_id'), Int('current_run'), Int('since_idx')

    def handle(self) -> 'None':
        try:
            job_id = self.request.input.job_id
            current_run = self.request.input.current_run
            since_idx = self.request.input.since_idx

            job_name = self._job_name_by_id(job_id)

            entries = get_log_entries(job_name, current_run, since_idx)
            self.response.payload = {'entries': entries}
        except Exception:
            self.logger.error('Could not get log entries, e:`%s`', format_exc())
            raise

# ################################################################################################################################
# ################################################################################################################################

class GetCurrentState(_SchedulerAdmin):
    """ Returns the current state of all scheduler jobs and their execution history.
    """
    name = _service_name_prefix + 'get-current-state'

    input = '-chart_since_iso', '-chart_until_iso', '-recent_since_iso', Int('-recent_limit')

    def handle(self) -> 'None':
        try:
            from contextlib import closing

            chart_since_iso = self.request.input.chart_since_iso
            chart_until_iso = self.request.input.chart_until_iso
            recent_since_iso = self.request.input.recent_since_iso
            recent_limit = self.request.input.recent_limit or 100

            # The chart window and the recent table's boundary are optional on input
            chart_since = _parse_optional_time(chart_since_iso)
            chart_until = _parse_optional_time(chart_until_iso)
            recent_since = _parse_optional_time(recent_since_iso)

            with closing(self.odb.session()) as session:
                job_rows = session.query(Job).all()
                store_jobs = []
                for job in job_rows:
                    store_jobs.append({
                        'id': job.id,
                        'name': job.name,
                        'is_active': job.is_active,
                        'job_type': job.job_type,
                        'service': job.service.name,
                    })

            # .. get_job_summaries now includes last_outcome, last_duration_ms,
            # .. recent_outcomes, and per-job outcome_counts ..
            runtime_by_id = {}
            runtime_by_name = {}
            for summary in _get_job_summaries(self.server):
                runtime_by_id[summary['id']] = summary
                runtime_by_name[summary['name']] = summary

            total_jobs = len(store_jobs)
            active_jobs = 0
            paused_jobs = 0

            jobs = []

            for item in store_jobs:
                job_id = item['id']
                is_active = item['is_active']
                name = item['name']

                if is_active:
                    active_jobs += 1
                else:
                    paused_jobs += 1

                runtime = runtime_by_id.get(job_id)
                if runtime is None:
                    runtime = runtime_by_name.get(name)

                entry = {
                    'id': job_id,
                    'name': name,
                    'is_active': is_active,
                    'job_type': item['job_type'],
                    'service': item['service'],
                }

                if runtime is not None:
                    entry['next_fire_utc'] = runtime['next_fire_utc']
                    entry['is_running'] = runtime['in_flight']
                    entry['current_run'] = runtime['current_run']
                    entry['interval_ms'] = runtime['interval_ms']
                    entry['last_outcome'] = runtime['last_outcome']
                    entry['last_duration_ms'] = runtime['last_duration_ms']
                    entry['recent_outcomes'] = runtime['recent_outcomes']
                else:
                    entry['next_fire_utc'] = None
                    entry['is_running'] = False
                    entry['current_run'] = 0
                    entry['interval_ms'] = 0
                    entry['last_outcome'] = None
                    entry['last_duration_ms'] = None
                    entry['recent_outcomes'] = []

                jobs.append(entry)

            # .. outcome_counts and total_executions are summed from per-job summaries ..
            outcome_counts = {
                'ok': 0,
                'error': 0,
                'timeout': 0,
                'running': 0,
                'skipped_already_in_flight': 0,
            }
            execution_outcomes = {'ok', 'error', 'timeout'}
            total_executions = 0

            for summary in runtime_by_id.values():
                per_job = summary['outcome_counts']
                for key in outcome_counts:
                    outcome_counts[key] += per_job[key]
                for outcome_key in execution_outcomes:
                    total_executions += per_job[outcome_key]

            # .. get chart_buckets from the audit log (pre-aggregated) ..
            chart_buckets = get_chart_data(chart_since, chart_until)

            # .. get recent events for the table ..
            recent_events = get_timeline_events_since(recent_since, recent_limit)

            # .. compute header tile stats from a fixed 1-hour window,
            # .. independent of whatever chart range the user picked ..
            now = datetime.now(timezone.utc)
            hour_ago = now - timedelta(hours=1)
            hour_buckets = get_chart_data(hour_ago, now)

            runs_last_hour = 0
            recent_last_hour = 0
            for bucket in hour_buckets['buckets']:
                runs_last_hour += bucket['ok'] + bucket['error'] + bucket['timeout']
                recent_last_hour += bucket['error'] + bucket['timeout']

            self.response.payload = {
                'total_jobs': total_jobs,
                'active_jobs': active_jobs,
                'paused_jobs': paused_jobs,
                'total_executions': total_executions,
                'outcome_counts': outcome_counts,
                'jobs': jobs,
                'chart_buckets': chart_buckets,
                'recent_events': recent_events,
                'runs_last_hour': runs_last_hour,
                'recent_last_hour': recent_last_hour,
            }

        except Exception:
            self.logger.error('Could not get current state, e:`%s`', format_exc())
            raise

# ################################################################################################################################
# ################################################################################################################################
