# -*- coding: utf-8 -*-

"""
Copyright (C) 2022, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from datetime import datetime
from io import StringIO
from traceback import format_exc

# ciso8601
try:
    from zato.common.util.api import parse_datetime
except ImportError:
    from dateutil.parser import parse as parse_datetime

# Django
from django.http import HttpResponse, HttpResponseServerError
from django.template.response import TemplateResponse

# pytz
from pytz import UTC

# Zato
from zato.admin.web import from_naive_to_user, from_user_to_naive, from_user_to_utc, from_utc_to_user
from zato.admin.web.views import get_js_dt_format, method_allowed, ping_json_response, Delete as _Delete
from zato.admin.settings import job_type_friendly_names
from zato.admin.web.forms.scheduler import IntervalBasedSchedulerJobForm, OneTimeSchedulerJobForm
from zato.admin.web.handler import get_handler, get_listed_handler, get_listed_start_settings, get_start_settings
from zato.common.api import SCHEDULER, TRACE1, Workflow_Handler
from zato.common.exception import ZatoException
from zato.common.json_internal import dumps
from zato.common.util.interval import interval_text
from zato.common.util.workflow_handler import Start_Settings_Job
# Bunch
from zato.common.ext.bunch import Bunch
from zato.common.util.api import pprint

# Python 2/3 compatibility
from zato.common.py23_.past.builtins import unicode

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, intlist, stranydict

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

default_jitter_ms = ''
default_timezone = ''
default_max_execution_time_ms = ''
default_last_run_utc = ''
default_last_duration_ms = ''

# The interval fields of an interval-based job's form, in the order interval_text takes them.
_interval_field_names = ('weeks', 'days', 'hours', 'minutes', 'seconds')

# ################################################################################################################################
# ################################################################################################################################

create_one_time_prefix = 'create-one_time'
create_interval_based_prefix = 'create-interval_based'
edit_one_time_prefix = 'edit-one_time'
edit_interval_based_prefix = 'edit-interval_based'

# ################################################################################################################################
# ################################################################################################################################

def _get_start_date(start_date):
    if not start_date:
        return ''

    if not isinstance(start_date, datetime):
        start_date = parse_datetime(start_date)

    return start_date.replace(tzinfo=UTC)

# ################################################################################################################################
# ################################################################################################################################

def _one_time_job_def(user_profile, start_date):
    start_date = _get_start_date(start_date)
    return 'Execute once on {0} at {1}'.format(
        from_utc_to_user(start_date, user_profile, 'date'),
        from_utc_to_user(start_date, user_profile, 'time'))

# ################################################################################################################################
# ################################################################################################################################

def _interval_based_job_def(user_profile, start_date, repeats, weeks, days, hours, minutes, seconds):

    buf = StringIO()

    if start_date:
        buf.write('Start on {} at {}.'.format(
            from_utc_to_user(start_date, user_profile, 'date'),
            from_utc_to_user(start_date, user_profile, 'time')))

    if not repeats:
        buf.write(' Repeat indefinitely.')
    else:
        if repeats == 1:
            buf.write(' Execute once.')
        elif repeats == 2:
            buf.write(' Repeat twice.')
        # .. thrice or more
        elif int(repeats) > 2:
            buf.write(' Repeat ')
            if isinstance(repeats, int):
                repeats = str(repeats)
            else:
                repeats = repeats if isinstance(repeats, unicode) else repeats.decode('utf8')
            buf.write(repeats)
            buf.write(' times.')

    interval = []
    buf.write(' Interval: ')
    for name, value in (('week',weeks), ('day',days), ('hour',hours), ('minute',minutes), ('second',seconds)):
        if value:
            try:
                value = int(value)
            except ValueError:
                logger.warning('Cannot convert `%s` `%s` to an int, `%s` `%s` `%s` `%s` `%s` `%s` `%s`',
                    name, value, start_date, repeats, weeks, days, hours, minutes, seconds)
            else:
                interval.append('{} {}{}'.format(value, name, 's' if value > 1 else ''))

    buf.write(', '.join(interval))
    buf.write('.')

    return buf.getvalue()

# ################################################################################################################################
# ################################################################################################################################

def _get_success_message(action, job_type, job_name):

    msg = 'Successfully {} the {} job `{}`'
    verb = 'created' if action == 'create' else 'updated'
    job_type = job_type.replace('_', '-')

    return msg.format(verb, job_type, job_name)

# ################################################################################################################################
# ################################################################################################################################

def _get_create_edit_message(user_profile, params, form_prefix=''):
    """ A dictionary of core data which can be used by both 'edit' and 'create'
    actions, regardless of the job's type.
    """
    # The start date of a job with a timezone is given in that timezone and the scheduler converts it to UTC itself.
    start_date = params.get(form_prefix + 'start_date', '')
    if start_date:
        if params.get(form_prefix + 'timezone'):
            start_date = from_user_to_naive(start_date, user_profile)
        else:
            start_date = from_user_to_utc(start_date, user_profile)

    message = {
        'name': params[form_prefix + 'name'],
        'is_active': bool(params.get(form_prefix + 'is_active')),
        'extra': params.get(form_prefix + 'extra', ''),
        'start_date': start_date.isoformat(),
    }

    # The job is handled either by a service or by a workflow
    message.update(get_handler(params, form_prefix))
    message.update(get_start_settings(params, form_prefix, Start_Settings_Job))

    id = params.get(form_prefix + 'id', '')
    if id:
        message['id'] = id

    for callback_field in ('on_success_service', 'on_success_job', 'on_error_service', 'on_error_job'):
        value = params.get(form_prefix + callback_field, '')
        if value:
            message[callback_field] = value

    return message

# ################################################################################################################################
# ################################################################################################################################

def _get_create_edit_one_time_message(user_profile, params, form_prefix=''):
    """ Creates a base document which can be used by both 'edit' and 'create'
    actions. Used when creating one_time jobs.
    """
    input_dict = _get_create_edit_message(user_profile, params, form_prefix)
    input_dict['job_type'] = SCHEDULER.JOB_TYPE.ONE_TIME

    return input_dict

# ################################################################################################################################
# ################################################################################################################################

def _get_create_edit_interval_based_message(user_profile, params, form_prefix=''):
    """ A dictionary of core data which can be used by both 'edit' and 'create'
    actions. Used when creating interval_based jobs.
    """
    input_dict =_get_create_edit_message(user_profile, params, form_prefix)
    input_dict['job_type'] = SCHEDULER.JOB_TYPE.INTERVAL_BASED
    input_dict['weeks'] = params.get(form_prefix + 'weeks', '')
    input_dict['days'] = params.get(form_prefix + 'days', '')
    input_dict['hours'] = params.get(form_prefix + 'hours', '')
    input_dict['seconds'] = params.get(form_prefix + 'seconds', '')
    input_dict['minutes'] = params.get(form_prefix + 'minutes', '')
    input_dict['repeats'] = params.get(form_prefix + 'repeats', '')

    for param in ('jitter_ms', 'max_execution_time_ms'):
        val = params.get(form_prefix + param, '')
        if val:
            input_dict[param] = val

    # Sent even when empty, so that clearing the field on an edit removes the job's timezone
    input_dict['timezone'] = params.get(form_prefix + 'timezone', '')

    return input_dict

# ################################################################################################################################
# ################################################################################################################################

def _interval_fields_from_params(params:'any_', form_prefix:'str') -> 'intlist':
    """ Returns the weeks, days, hours, minutes and seconds of an interval-based job's form, in that order.
    """
    out:'intlist' = []

    # A field left empty on the form counts as zero.
    for name in _interval_field_names:
        if value := params.get(form_prefix + name):
            value = int(value)
        else:
            value = 0
        out.append(value)

    return out

# ################################################################################################################################
# ################################################################################################################################

def _get_saved_start_settings(input_dict:'stranydict') -> 'stranydict':
    """ The start settings of a saved job as its row has them, each at its default when a service handles the job.
    """
    if Workflow_Handler.Key_Workflow in input_dict:
        workflow_name = input_dict[Workflow_Handler.Key_Workflow]
    else:
        workflow_name = None

    out = get_listed_start_settings(input_dict, workflow_name, Start_Settings_Job)
    return out

# ################################################################################################################################
# ################################################################################################################################

def _create_one_time(client, user_profile, params):
    """ Creates a one_time scheduler job.
    """
    logger.debug('About to create a one_time job, params:[{0}]'.format(params))

    input_dict = _get_create_edit_one_time_message(user_profile, params, create_one_time_prefix+'-')
    response = client.invoke('zato.scheduler.job.create', input_dict)

    logger.debug('Successfully created a one_time job, params:[{0}]'.format(params))

    out = {'id': response.data.id, 'definition_text':_one_time_job_def(user_profile, input_dict['start_date'])}
    out.update(_get_saved_start_settings(input_dict))

    return out

# ################################################################################################################################
# ################################################################################################################################

def _create_interval_based(client, user_profile, params):
    """ Creates an interval_based scheduler job.
    """
    logger.debug('About to create an interval_based job, params:[{0}]'.format(params))

    input_dict = _get_create_edit_interval_based_message(user_profile, params, create_interval_based_prefix+'-')
    response = client.invoke('zato.scheduler.job.create', input_dict)
    logger.debug('Successfully created an interval_based job, params:[{0}]'.format(params))

    interval_fields = _interval_fields_from_params(params, create_interval_based_prefix+'-')
    definition = interval_text(*interval_fields)

    out = {'id': response.data.id, 'definition_text':definition}
    out.update(_get_saved_start_settings(input_dict))

    return out

# ################################################################################################################################
# ################################################################################################################################

def _edit_one_time(client, user_profile, params):
    """ Updates a one_time scheduler job.
    """
    logger.debug('About to change a one_time job, params:`%s`', params)

    input_dict = _get_create_edit_one_time_message(user_profile, params, edit_one_time_prefix+'-')
    client.invoke('zato.scheduler.job.edit', input_dict)
    logger.debug('Successfully updated a one_time job, params:`%s`', params)

    out = {'definition_text':_one_time_job_def(user_profile, input_dict['start_date']), 'id':params['edit-one_time-id']}
    out.update(_get_saved_start_settings(input_dict))

    return out

# ################################################################################################################################
# ################################################################################################################################

def _edit_interval_based(client, user_profile, params):
    """ Creates an interval_based scheduler job.
    """
    logger.debug('About to change an interval_based job, params:`%s`', params)

    input_dict = _get_create_edit_interval_based_message(user_profile, params, edit_interval_based_prefix+'-')
    client.invoke('zato.scheduler.job.edit', input_dict)
    logger.debug('Successfully updated an interval_based job, params:`%s`', params)

    interval_fields = _interval_fields_from_params(params, edit_interval_based_prefix+'-')
    definition = interval_text(*interval_fields)

    out = {'definition_text':definition, 'id':params['edit-interval_based-id']}
    out.update(_get_saved_start_settings(input_dict))

    return out

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('GET', 'POST')
def index(req):
    try:
        jobs = []
        meta = None

        # Build the list of scheduler jobs.
        if req.method == 'GET':

            request = {
                'paginate': True,
                'cur_page': req.GET.get('cur_page', 1),
                'query': req.GET.get('query', '')
            }

            response = req.zato.client.invoke('zato.scheduler.job.get-list', request)

            for job_elem in response.data:

                id = job_elem.id
                name = job_elem.name
                is_active = job_elem.is_active
                job_type = job_elem.job_type
                start_date = job_elem.start_date
                service_name = job_elem.service_name
                workflow_name = job_elem.workflow_name
                extra = job_elem.extra
                job_type_friendly = job_type_friendly_names[job_type]
                timezone = getattr(job_elem, 'timezone', default_timezone)

                job = Bunch()
                job.id = id
                job.name = name
                job.is_active = is_active
                job.job_type = job_type
                if not start_date:
                    job.start_date = ''
                elif timezone:
                    job.start_date = from_naive_to_user(start_date, req.zato.user_profile)
                else:
                    job.start_date = from_utc_to_user(start_date+'+00:00', req.zato.user_profile)
                job.extra = extra
                job.service_name = service_name
                job.handler, job.handler_type = get_listed_handler(service_name, workflow_name)
                job.update(get_listed_start_settings(job_elem, workflow_name, Start_Settings_Job))
                job.job_type_friendly = job_type_friendly

                if job_type == SCHEDULER.JOB_TYPE.ONE_TIME:
                    definition_text=_one_time_job_def(req.zato.user_profile, start_date)

                elif job_type == SCHEDULER.JOB_TYPE.INTERVAL_BASED:
                    definition_text = interval_text(
                        job_elem.weeks, job_elem.days, job_elem.hours, job_elem.minutes, job_elem.seconds)

                    weeks = job_elem.weeks
                    days = job_elem.days
                    hours = job_elem.hours
                    minutes = job_elem.minutes
                    seconds = job_elem.seconds
                    repeats = job_elem.repeats

                    ib_job = Bunch()
                    ib_job.weeks = weeks
                    ib_job.days = days
                    ib_job.hours = hours
                    ib_job.minutes = minutes
                    ib_job.seconds = seconds
                    ib_job.repeats = repeats
                    job.interval_based = ib_job

                    job.jitter_ms = getattr(job_elem, 'jitter_ms', default_jitter_ms)
                    job.timezone = timezone
                    job.max_execution_time_ms = getattr(job_elem, 'max_execution_time_ms', default_max_execution_time_ms)

                else:
                    msg = 'Unrecognized job type, name:`{}`, type:`{}`'.format(name, job_type)
                    logger.error(msg)
                    raise ZatoException(msg)

                job.definition_text = definition_text
                job.last_run_utc = getattr(job_elem, 'last_run_utc', default_last_run_utc)
                job.last_duration_ms = getattr(job_elem, 'last_duration_ms', default_last_duration_ms)
                job.on_success_service = getattr(job_elem, 'on_success_service', '')
                job.on_success_job = getattr(job_elem, 'on_success_job', '')
                job.on_error_service = getattr(job_elem, 'on_error_service', '')
                job.on_error_job = getattr(job_elem, 'on_error_job', '')

                jobs.append(job)

        if req.method == 'POST':

            action = req.POST.get('zato_action', '')
            if not action:
                msg = 'req.POST contains no [zato_action] parameter.'
                logger.error(msg)
                return HttpResponseServerError(msg)

            job_type = req.POST.get('job_type', '')
            if action != 'execute' and not job_type:
                msg = 'req.POST contains no [job_type] parameter.'
                logger.error(msg)
                return HttpResponseServerError(msg)

            job_name = req.POST['{0}-{1}-name'.format(action, job_type)]

            # Try to match the action and a job type with an action handler..
            handler_name = '_' + action
            if action != 'execute':
                handler_name += '_' + job_type

            handler = globals().get(handler_name)
            if not handler:
                msg = ('No handler found for action [{0}], job_type:[{1}], '
                       'req.POST:[{2}], req.GET:[{3}].'.format(action, job_type,
                          pprint(req.POST), pprint(req.GET)))

                logger.error(msg)
                return HttpResponseServerError(msg)

            # .. invoke the action handler.
            try:
                response = handler(req.zato.client, req.zato.user_profile, req.POST)
                response = response if response else ''
                if response:
                    response['message'] = _get_success_message(action, job_type, job_name)
                    response = dumps(response)
                return HttpResponse(response, content_type='application/javascript')
            except Exception:
                msg = 'Could not invoke action `{}`, job_type:`{}`, e:`{}` req.POST:`{}`, req.GET:`{}'.format(
                    action, job_type, format_exc(), req.POST, req.GET)
                logger.error(msg)
                return HttpResponseServerError(msg)

        template_name = 'zato/scheduler.html'

        from zato.admin.web.views.scheduler_dashboard import dashboard_base_url, default_time_range_minutes

        return_data = {'search_form':req.zato.search_form,
            'items':jobs,
            'friendly_names':job_type_friendly_names.items(),
            'create_one_time_form':OneTimeSchedulerJobForm(create_one_time_prefix, req),
            'create_interval_based_form':IntervalBasedSchedulerJobForm(create_interval_based_prefix, req),
            'edit_one_time_form':OneTimeSchedulerJobForm(edit_one_time_prefix, req),
            'edit_interval_based_form':IntervalBasedSchedulerJobForm(edit_interval_based_prefix, req),
            'dashboard_base_url': dashboard_base_url,
            'default_time_range_minutes': default_time_range_minutes,
            'paginate':True,
            'show_search_form':True,
            'meta': meta,
            'req': req,
            'zato_template_name': template_name,
            }

        return_data.update(get_js_dt_format(req.zato.user_profile))

        return TemplateResponse(req, template_name, return_data)
    except Exception:
        msg = '<pre>Method could not be invoked, e:`{}`</pre>'.format(format_exc())
        logger.error(msg)
        return HttpResponseServerError(msg)

# ################################################################################################################################
# ################################################################################################################################

class Delete(_Delete):
    url_name = 'scheduler-job-delete'
    error_message = 'Could not delete the job'
    service_name = 'zato.scheduler.job.delete'

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('POST')
def execute(req, job_id):
    """ Executes a scheduler's job.
    """
    try:
        req.zato.client.invoke('zato.scheduler.job.execute', {'job_id':job_id})
    except Exception:
        msg = 'Job could not be executed. job_id:`{}`, e:`{}`'.format(job_id, format_exc())
        logger.error(msg)
        return ping_json_response(False, msg)
    else:
        # 200 OK
        return HttpResponse()

# ################################################################################################################################
# ################################################################################################################################

def get_last_run_by_id(req:'any_', id_list:'anylist') -> 'stranydict':
    """ Returns a mapping of job IDs to their last run details, one invocation covering every ID given.
    """
    response = req.zato.client.invoke('zato.scheduler.job.get-last-run-list', {'id_list': id_list})

    # The keys are strings so that JavaScript and Django templates can look them up as they are.
    out:'stranydict' = {}
    for item in response.data['items']:
        job_id = str(item['id'])
        out[job_id] = {
            'last_run_utc': item['last_run_utc'],
            'last_duration_ms': item['last_duration_ms'],
        }

    return out

# ################################################################################################################################

@method_allowed('POST')
def get_last_run_list(req:'any_') -> 'HttpResponse':
    """ Returns a mapping of job IDs to their last run times for the jobs given on input.
    """
    # The IDs of the jobs currently shown arrive as one comma-separated parameter ..
    if id_list := req.POST.get('id_list'):
        id_list = id_list.split(',')
    else:
        id_list = []

    # .. and one call covers all of them.
    last_run_by_id = get_last_run_by_id(req, id_list)

    out = dumps(last_run_by_id)
    return HttpResponse(out, content_type='application/json')

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('POST')
def get_definition(req, start_date, repeats, weeks, days, hours, minutes, seconds) -> 'HttpResponse':
    start_date = _get_start_date(start_date)

    definition = _interval_based_job_def(req.user_profile, start_date, repeats, weeks, days, hours, minutes, seconds)
    logger.log(TRACE1, 'definition:[{}]'.format(definition))

    return HttpResponse(definition)

# ################################################################################################################################
# ################################################################################################################################
