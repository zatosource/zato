# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web import alerts_tab, delivery_tab
from zato.admin.web.forms import add_health_check_fields, add_security_select, add_services
from zato.admin.web.forms.base import Form
from zato.admin.web.forms.http_soap import callback_type_choices, response_map_mode_choices, scheduler_run_unit_choices
from zato.common.api import HTTP_SOAP, MISC, SOAP_VERSIONS

# ################################################################################################################################
# ################################################################################################################################

_validate_tls_choices = [
    (True, 'Yes'),
    (False, 'No'),
]

_retry = HTTP_SOAP.Retry

# ################################################################################################################################
# ################################################################################################################################

class CreateForm(Form):

    # The Delivery tab's DLQ switch is on for a new connection and reads its stored value on an existing one
    is_edit_form = False

    # Main
    name = forms.CharField(widget=forms.TextInput(attrs={'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    is_audit_log_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    host = forms.CharField(initial='https://', widget=forms.TextInput(attrs={'style':'width:100%'}))
    url_path = forms.CharField(required=False, initial='/', widget=forms.TextInput(attrs={'style':'width:100%'}))
    soap_action = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    timeout = forms.CharField(initial=MISC.DEFAULT_HTTP_TIMEOUT, widget=forms.TextInput(attrs={'style':'width:10%'}))

    # SOAP
    soap_version = forms.ChoiceField(widget=forms.Select())
    use_ws_addressing = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    use_mtom = forms.BooleanField(required=False, widget=forms.CheckboxInput())

    # Security
    security_id = forms.ChoiceField(widget=forms.Select(attrs={'style':'width:100%'}))
    validate_tls = forms.ChoiceField(widget=forms.Select())
    tls_client_cert = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    tls_client_key = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))

    # Body credentials - a JSON list of mapping rows managed in JavaScript
    body_credentials = forms.CharField(required=False, widget=forms.HiddenInput())

    # More
    ping_method = forms.CharField(initial=MISC.DEFAULT_HTTP_PING_METHOD, widget=forms.TextInput(attrs={'style':'width:20%'}))
    content_type = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:40%'}))

    # Retry config - the Delivery tab's micro-form edits these, the queue and DLQ fields join them in __init__
    max_retries = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Max_Retries)
    retry_sleep_time = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Sleep_Time)
    retry_backoff_threshold = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Backoff_Threshold)
    retry_backoff_multiplier = forms.CharField(widget=forms.TextInput(), initial=_retry.Default_Backoff_Multiplier)

    # Request - what request each invocation builds. The message and SOAP header rows are edited
    # as rows of widgets and serialized by JS to the hidden JSON fields below before the form is submitted.
    request_operation = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    request_message = forms.CharField(required=False, widget=forms.HiddenInput())
    request_message_map = forms.CharField(required=False, widget=forms.Textarea(attrs={'style':'width:100%; height:4rem'}))
    request_soap_headers = forms.CharField(required=False, widget=forms.HiddenInput())

    # Request - the WS-Addressing values injected into every envelope
    wsa_action = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    wsa_to = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    wsa_reply_to = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))

    # Response - how to transform the response before the callback receives it
    response_map = forms.CharField(required=False, widget=forms.Textarea(attrs={'style':'width:100%; height:4rem'}))
    response_map_mode = forms.ChoiceField(required=False, widget=forms.Select())

    # Callback - where to deliver the response
    callback_type = forms.ChoiceField(required=False, widget=forms.Select())
    callback_service = forms.ChoiceField(required=False, widget=forms.Select(attrs={'style':'width:100%'}))
    callback_topic = forms.ChoiceField(required=False, widget=forms.Select(attrs={'style':'width:100%'}))
    callback_rest = forms.ChoiceField(required=False, widget=forms.Select(attrs={'style':'width:100%'}))

    # Scheduler - when to invoke the connection
    scheduler_run_every = forms.CharField(required=False, widget=forms.TextInput(attrs={'class':'validate-digits', 'style':'width:12%'}))
    scheduler_run_unit = forms.ChoiceField(required=False, widget=forms.Select())
    scheduler_start_date = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:50%; height:19px'}))
    scheduler_job_id = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, security_list=None, prefix=None, post_data=None, req=None, alert_type=''):
        security_list = security_list or []
        super(CreateForm, self).__init__(post_data, prefix=prefix)

        soap_version_choices = []
        for name in sorted(SOAP_VERSIONS):
            soap_version_choices.append([name, name])
        self.fields['soap_version'].choices = soap_version_choices

        validate_tls_field_choices = []
        for value, label in _validate_tls_choices:
            validate_tls_field_choices.append([value, label])
        self.fields['validate_tls'].choices = validate_tls_field_choices

        scheduler_run_unit_field_choices = []
        for value, label in scheduler_run_unit_choices:
            scheduler_run_unit_field_choices.append([value, label])
        self.fields['scheduler_run_unit'].choices = scheduler_run_unit_field_choices

        callback_type_field_choices = []
        for value, label in callback_type_choices:
            callback_type_field_choices.append([value, label])
        self.fields['callback_type'].choices = callback_type_field_choices

        response_map_mode_field_choices = []
        for value, label in response_map_mode_choices:
            response_map_mode_field_choices.append([value, label])
        self.fields['response_map_mode'].choices = response_map_mode_field_choices

        # The health check is a line of the Alerts tab, its fields shared across connection types
        add_health_check_fields(self)

        delivery_tab.add_delivery_fields(self, self.is_edit_form)

        add_security_select(self, security_list, field_name='security_id')

        add_services(self, req)

        # The Alerts tab's fields, under the rest type the outgoing REST connections share
        if alert_type:
            alerts_tab.add_alerts_fields(self, alert_type, req)

# ################################################################################################################################
# ################################################################################################################################

class EditForm(CreateForm):
    is_edit_form = True
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    is_audit_log_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())

# ################################################################################################################################
# ################################################################################################################################
