# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web.forms.base import Form
from zato.common.api import API_Key

class CreateForm(Form):
    id = forms.CharField(widget=forms.HiddenInput())
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    header = forms.CharField(widget=forms.TextInput(
        attrs={'class':'required', 'style':'width:100%'}),
        initial=API_Key.Default_Header,
    )
    password = forms.CharField(widget=forms.PasswordInput(attrs={'style':'width:100%'}))

class EditForm(Form):
    id = forms.CharField(widget=forms.HiddenInput())
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    header = forms.CharField(widget=forms.TextInput(
        attrs={'class':'required', 'style':'width:100%'}),
        initial=API_Key.Default_Header,
    )
