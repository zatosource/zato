# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web import alerts_tab
from zato.admin.web.forms.base import Form
from zato.common.alerting.object_config import alert_type_mcp
from zato.common.util.safeguards.names import get_detector_choices, get_land_choices

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_
    any_ = any_

# ################################################################################################################################
# ################################################################################################################################

_mode_choices = (
    ('clean', 'Clean'),
    ('reject', 'Reject'),
)

_url_mode_choices = (
    ('remove', 'Remove'),
    ('neutralize', 'Neutralize'),
    ('reject', 'Reject'),
)

_size_cap_mode_choices = (
    ('truncate', 'Truncate'),
    ('block', 'Block'),
)

# ################################################################################################################################

class CreateForm(Form):
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    url_path = forms.CharField(initial='/mcp/', widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))

    # The name the gateway introduces itself with to MCP clients - the wizard keeps it equal to the name
    # until it is edited on its own
    public_name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))

    # Validation of tools/call arguments against each tool's input schema - on by default for new gateways
    validate_input = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))

    # Whether this gateway's traffic is recorded in the audit log - on by default for new gateways
    is_audit_log_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))

    # OAuth with the customer's own identity provider - the scopes the gateway's clients ask for
    oauth = forms.BooleanField(required=False)
    oauth_scopes = forms.CharField(required=False, widget=forms.TextInput(
        attrs={'style':'width:100%', 'placeholder':'api://zato-mcp/tools.access offline_access'}))

    # Response shaping - the filter expression itself has no form field, an editor pane
    # keeps it in the page and the page's JS injects it as a hidden input on submit.
    allow_agent_filters = forms.BooleanField(required=False)
    max_response_size = forms.IntegerField(required=False, widget=forms.TextInput(attrs={'style':'width:5em'}))
    size_cap_mode = forms.ChoiceField(choices=_size_cap_mode_choices)
    min_size_threshold = forms.IntegerField(required=False, widget=forms.TextInput(attrs={'style':'width:5em'}))
    characters_per_token = forms.FloatField(initial=4.0, widget=forms.TextInput(attrs={'style':'width:3em'}))

    # Response safeguards - compaction, on by default for new gateways
    safeguards_strip_nulls = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    safeguards_collapse_whitespace = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    safeguards_strip_base64 = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))

    # Response safeguards - PII removal
    safeguards_pii_enabled = forms.BooleanField(required=False)
    safeguards_pii_lands = forms.MultipleChoiceField(required=False, choices=get_land_choices,
        widget=forms.SelectMultiple(attrs={'class':'chosen-multi', 'data-placeholder':'None selected'}))
    safeguards_pii_detectors = forms.MultipleChoiceField(required=False, choices=get_detector_choices,
        widget=forms.SelectMultiple(attrs={'class':'chosen-multi', 'data-placeholder':'None selected'}))
    safeguards_pii_exclude = forms.MultipleChoiceField(required=False, choices=get_detector_choices,
        widget=forms.SelectMultiple(attrs={'class':'chosen-multi', 'data-placeholder':'Nothing excluded'}))
    safeguards_pii_validate = forms.BooleanField(required=False)
    safeguards_pii_stable_replacements = forms.BooleanField(required=False)

    # Response safeguards - secrets removal
    safeguards_secrets_enabled = forms.BooleanField(required=False)

    # Response safeguards - unicode
    safeguards_normalize_unicode = forms.BooleanField(required=False)
    safeguards_unicode_mode = forms.ChoiceField(choices=_mode_choices)

    # Response safeguards - markup
    safeguards_sanitize_markup = forms.BooleanField(required=False)
    safeguards_markup_mode = forms.ChoiceField(choices=_mode_choices)

    # Response safeguards - URL policy
    safeguards_url_policy_enabled = forms.BooleanField(required=False)
    safeguards_url_allow_list = forms.CharField(required=False, widget=forms.TextInput(
        attrs={'style':'width:100%', 'placeholder':'example.com'}))
    safeguards_url_mode = forms.ChoiceField(choices=_url_mode_choices)

    def __init__(self, prefix:'any_'=None, req:'any_'=None) -> 'None':
        super().__init__(prefix=prefix)

        # The alert settings the wizard's Alerts popup edits, the email and LLM connections it picks from read off the request
        alerts_tab.add_alerts_fields(self, alert_type_mcp, req)

# ################################################################################################################################

class EditForm(CreateForm):
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    validate_input = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    is_audit_log_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    safeguards_strip_nulls = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    safeguards_collapse_whitespace = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    safeguards_strip_base64 = forms.BooleanField(required=False, widget=forms.CheckboxInput())

# ################################################################################################################################
