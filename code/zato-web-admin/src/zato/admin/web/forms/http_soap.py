# -*- coding: utf-8 -*-

"""
Copyright (C) 2022, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web import alerts_tab, delivery_tab
from zato.admin.web.forms import add_health_check_fields, add_security_select, add_services, \
    SearchForm as _SearchForm, DataFormatForm
from zato.admin.web.handler import add_handlers, add_start_settings, new_handler_field, new_handler_type_field
from zato.common.api import HTTP_SOAP, MISC, PARAMS_PRIORITY, IO, SOAP_VERSIONS, URL_PARAMS_PRIORITY
from zato.common.util.workflow_handler import Start_Settings_HTTP

# ################################################################################################################################

_retry = HTTP_SOAP.Retry

# ################################################################################################################################

params_priority = (
    (PARAMS_PRIORITY.CHANNEL_PARAMS_OVER_MSG, 'URL over message'),
    (PARAMS_PRIORITY.MSG_OVER_CHANNEL_PARAMS, 'Message over URL'),
)

# ################################################################################################################################

url_params_priority = (
    (URL_PARAMS_PRIORITY.QS_OVER_PATH, 'QS over path'),
    (URL_PARAMS_PRIORITY.PATH_OVER_QS, 'Path over QS'),
)

validate_tls_choices = (
    (True, 'Yes'),
    (False, 'No'),
)

# ################################################################################################################################

scheduler_run_unit_choices = (
    ('seconds', 'seconds'),
    ('minutes', 'minutes'),
    ('hours', 'hours'),
    ('days', 'days'),
)

# ################################################################################################################################

# The empty first choice means no callback is configured at all
callback_type_choices = (
    ('', '----------'),
    ('service', 'Service'),
    ('topic', 'Pub/sub topic'),
    ('rest', 'REST connection'),
)

# ################################################################################################################################

request_value_mode_choices = (
    ('text', 'Send as typed'),
    ('jsonata', 'Evaluate as JSONata'),
)

# ################################################################################################################################

response_map_mode_choices = (
    ('jsonata', 'JSONata'),
    ('xpath', 'XPath'),
)

# ################################################################################################################################
# ################################################################################################################################

class CreateForm(DataFormatForm):

    is_edit_form = False

    name = forms.CharField(widget=forms.TextInput(attrs={'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    is_audit_log_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    should_include_in_openapi = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    is_deprecated = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    deprecation_sunset = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:30%; height:19px'}))
    deprecation_successor = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%', 'placeholder':'/api/v2/example'}))
    host = forms.CharField(initial='http://', widget=forms.TextInput(attrs={'style':'width:100%'}))
    url_path = forms.CharField(initial='/', widget=forms.TextInput(attrs={'style':'width:100%'}))
    match_slash = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    merge_url_params_req = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    url_params_pri = forms.ChoiceField(widget=forms.Select())
    params_pri = forms.ChoiceField(widget=forms.Select())
    method = forms.CharField(widget=forms.TextInput(attrs={'style':'width:20%'}))
    soap_action = forms.CharField(widget=forms.TextInput(attrs={'style':'width:100%'}))
    soap_version = forms.ChoiceField(widget=forms.Select())
    use_mtom = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    handler = new_handler_field()
    handler_type = new_handler_type_field()
    ping_method = forms.CharField(widget=forms.TextInput(attrs={'style':'width:20%'}))
    pool_size = forms.CharField(widget=forms.TextInput(attrs={'style':'width:10%'}))
    timeout = forms.CharField(widget=forms.TextInput(attrs={'style':'width:10%'}), initial=MISC.DEFAULT_HTTP_TIMEOUT)
    security = forms.ChoiceField(widget=forms.Select(attrs={'style':'width:100%'}))
    content_type = forms.CharField(widget=forms.TextInput(attrs={'style':'width:100%'}))
    connection = forms.CharField(widget=forms.HiddenInput())
    transport = forms.CharField(widget=forms.HiddenInput())
    data_formats_allowed = IO.HTTP_SOAP_FORMAT
    http_accept = forms.CharField(widget=forms.TextInput(attrs={'style':'width:100%'}), initial=HTTP_SOAP.ACCEPT.ANY)
    validate_tls = forms.ChoiceField(widget=forms.Select())

    # The retry fields of the Delivery tab
    max_retries = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Max_Retries)
    retry_sleep_time = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Sleep_Time)
    retry_backoff_threshold = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Backoff_Threshold)
    retry_backoff_multiplier = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Backoff_Multiplier)

    data_encoding = forms.CharField(widget=forms.HiddenInput())

    # Scheduler - when to invoke the connection
    scheduler_run_every = forms.CharField(required=False, widget=forms.TextInput(attrs={'class':'validate-digits', 'style':'width:12%'}))
    scheduler_run_unit = forms.ChoiceField(required=False, widget=forms.Select())
    scheduler_start_date = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:50%; height:19px'}))

    # Request - what request each invocation builds. Query string, path params and headers
    # are edited as rows of widgets and serialized to JSON into these hidden fields
    # before the form is submitted.
    request_method = forms.CharField(required=False, initial='POST', widget=forms.TextInput(attrs={'style':'width:20%'}))
    request_query_string = forms.CharField(required=False, widget=forms.HiddenInput())
    request_path_params = forms.CharField(required=False, widget=forms.HiddenInput())
    request_headers = forms.CharField(required=False, widget=forms.HiddenInput())
    request_data = forms.CharField(required=False, widget=forms.Textarea(attrs={'style':'width:100%; height:4rem'}))
    request_data_mode = forms.ChoiceField(required=False, widget=forms.Select())

    # Response - how to transform the response before the callback receives it
    response_map = forms.CharField(required=False, widget=forms.Textarea(attrs={'style':'width:100%; height:4rem'}))
    response_map_mode = forms.ChoiceField(required=False, widget=forms.Select())

    # Callback - where to deliver the response
    callback_type = forms.ChoiceField(required=False, widget=forms.Select())
    callback_service = forms.ChoiceField(required=False, widget=forms.Select(attrs={'style':'width:100%'}))
    callback_topic = forms.ChoiceField(required=False, widget=forms.Select(attrs={'style':'width:100%'}))
    callback_rest = forms.ChoiceField(required=False, widget=forms.Select(attrs={'style':'width:100%'}))

    # Scheduler - the ID of the linked job, if any
    scheduler_job_id = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, security_list=None, soap_versions=SOAP_VERSIONS,
            prefix=None, post_data=None, req=None, alert_type=None):

        security_list = security_list or []

        super(CreateForm, self).__init__(post_data, prefix=prefix)

        url_params_pri_choices = []
        for value, label in url_params_priority:
            url_params_pri_choices.append([value, label])
        self.fields['url_params_pri'].choices = url_params_pri_choices

        params_pri_choices = []
        for value, label in params_priority:
            params_pri_choices.append([value, label])
        self.fields['params_pri'].choices = params_pri_choices

        soap_version_choices = []
        for name in sorted(soap_versions):
            soap_version_choices.append([name, name])
        self.fields['soap_version'].choices = soap_version_choices

        validate_tls_field_choices = []
        for value, label in validate_tls_choices:
            validate_tls_field_choices.append([value, label])
        self.fields['validate_tls'].choices = validate_tls_field_choices

        self.fields['ping_method'].initial = MISC.DEFAULT_HTTP_PING_METHOD
        self.fields['pool_size'].initial = MISC.DEFAULT_HTTP_POOL_SIZE

        scheduler_run_unit_field_choices = []
        for value, label in scheduler_run_unit_choices:
            scheduler_run_unit_field_choices.append([value, label])
        self.fields['scheduler_run_unit'].choices = scheduler_run_unit_field_choices

        callback_type_field_choices = []
        for value, label in callback_type_choices:
            callback_type_field_choices.append([value, label])
        self.fields['callback_type'].choices = callback_type_field_choices

        request_data_mode_choices = []
        for value, label in request_value_mode_choices:
            request_data_mode_choices.append([value, label])
        self.fields['request_data_mode'].choices = request_data_mode_choices

        response_map_mode_field_choices = []
        for value, label in response_map_mode_choices:
            response_map_mode_field_choices.append([value, label])
        self.fields['response_map_mode'].choices = response_map_mode_field_choices

        # The generic health check tab shares its fields across connection types
        add_health_check_fields(self)

        delivery_tab.add_delivery_fields(self, self.is_edit_form)

        add_security_select(self, security_list)

        add_services(self, req)
        _ = add_handlers(self, req)
        add_start_settings(self, Start_Settings_HTTP)

        if alert_type:
            alerts_tab.add_alerts_fields(self, alert_type, req)

# ################################################################################################################################
# ################################################################################################################################

class EditForm(CreateForm):
    is_edit_form = True
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    is_audit_log_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    should_include_in_openapi = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    merge_url_params_req = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    match_slash = forms.BooleanField(required=False, widget=forms.CheckboxInput())

# ################################################################################################################################
# ################################################################################################################################

class SearchForm(_SearchForm):
    connection = forms.CharField(widget=forms.HiddenInput())
    transport = forms.CharField(widget=forms.HiddenInput())

    def __init__(self, data):
        super(SearchForm, self).__init__(data)

        self.initial['connection'] = data.get('connection') or ''
        self.initial['transport'] = data.get('transport') or ''

# ################################################################################################################################
# ################################################################################################################################
