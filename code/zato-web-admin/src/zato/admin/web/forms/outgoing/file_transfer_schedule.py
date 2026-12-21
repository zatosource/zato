# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web.forms.base import Form
from zato.admin.web.handler import add_handlers, add_start_settings, new_handler_field, new_handler_type_field
from zato.common.api import FileTransfer
from zato.common.file_transfer.api import Default_Encoding, Default_Expected_By, Default_Expected_Days, \
    Default_Expected_Files, Default_Max_Attempts, Default_Quarantine_Directory, Default_Retry_Backoff, Encoding_Human
from zato.common.util.workflow_handler import Start_Settings_File_Transfer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydictnone, strnone
    any_ = any_
    anydictnone = anydictnone
    strnone = strnone

# ################################################################################################################################
# ################################################################################################################################

_scheduler = FileTransfer.Scheduler

# What the wizard starts out with before the user changes anything.
_default_run_every = '5'
_default_run_unit  = _scheduler.Unit.Minutes

# No arrival expectation unless the user declares one.
_default_arrival_window = '0'

# ################################################################################################################################
# ################################################################################################################################

class CreateForm(Form):

    # What to pick up
    name = forms.CharField(widget=forms.TextInput(attrs={'placeholder':'e.g. invoices.hourly'}))
    is_active = forms.BooleanField(required=False, initial=True, widget=forms.CheckboxInput())
    directory = forms.CharField(widget=forms.TextInput(attrs={'placeholder':'/incoming/invoices'}))
    pattern = forms.CharField(initial=_scheduler.Default_Pattern, widget=forms.TextInput())
    encoding = forms.ChoiceField(initial=Default_Encoding, widget=forms.Select())

    # When is a file ready - the choice cards write the mode into the hidden field
    ready_how = forms.CharField(initial=_scheduler.ReadyHow.Stability, widget=forms.HiddenInput())
    stability_delay = forms.CharField(
        initial=_scheduler.Default_Stability_Delay, widget=forms.TextInput(attrs={'class':'validate-digits'}))
    marker_suffix = forms.CharField(initial=_scheduler.Default_Marker_Suffix, widget=forms.TextInput())

    # Competing consumers
    should_claim = forms.BooleanField(required=False, widget=forms.CheckboxInput())

    # What happens next
    handler = new_handler_field()
    handler_type = new_handler_type_field()
    on_success = forms.CharField(initial=_scheduler.OnSuccess.Move, widget=forms.HiddenInput())
    move_directory = forms.CharField(initial=_scheduler.Default_Move_Directory, widget=forms.TextInput())

    # How often to look
    run_every = forms.CharField(initial=_default_run_every, widget=forms.TextInput(attrs={'class':'validate-digits'}))
    run_unit = forms.ChoiceField(initial=_default_run_unit, widget=forms.Select())
    start_date = forms.CharField(widget=forms.TextInput())

    # How many seconds may pass without a file arriving before an alert - zero means no expectation.
    arrival_window = forms.CharField(
        initial=_default_arrival_window, widget=forms.TextInput(attrs={'class':'validate-digits'}))

    max_attempts = forms.CharField(
        initial=Default_Max_Attempts, widget=forms.TextInput(attrs={'class':'validate-digits'}))
    retry_backoff = forms.CharField(
        initial=Default_Retry_Backoff, widget=forms.TextInput(attrs={'class':'validate-digits'}))
    quarantine_directory = forms.CharField(initial=Default_Quarantine_Directory, widget=forms.TextInput())

    expected_files = forms.CharField(
        initial=Default_Expected_Files, widget=forms.TextInput(attrs={'class':'validate-digits'}))
    expected_by = forms.CharField(required=False, initial=Default_Expected_By, widget=forms.TextInput())
    expected_days = forms.CharField(initial=Default_Expected_Days, widget=forms.TextInput())

    def __init__(self, prefix:'strnone'=None, post_data:'anydictnone'=None, req:'any_'=None) -> 'None':
        super().__init__(post_data, prefix=prefix)
        _ = add_handlers(self, req)
        add_start_settings(self, Start_Settings_File_Transfer)

        # One choice per interval unit the scheduler understands.
        choices = []
        for item in _scheduler.UnitList:
            choices.append([item, item])

        self.fields['run_unit'].choices = choices

        # One choice per encoding the text of a file can be read in.
        encoding_choices = []
        for encoding, label in Encoding_Human.items():
            encoding_choices.append([encoding, label])

        self.fields['encoding'].choices = encoding_choices

# ################################################################################################################################
# ################################################################################################################################
