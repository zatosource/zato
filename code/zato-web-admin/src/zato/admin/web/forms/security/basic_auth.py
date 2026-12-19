# -*- coding: utf-8 -*-

"""
Copyright (C) 2019, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

from __future__ import absolute_import, division, print_function, unicode_literals

# Django
from django import forms

# Zato
from zato.admin.web.forms.base import Form

class CreateForm(Form):
    id = forms.CharField(widget=forms.HiddenInput())
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={'checked':'checked'}))
    username = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%', 'autocomplete':'off'}))
    realm = forms.CharField(required=False, initial='API', widget=forms.TextInput(attrs={'style':'width:100%'}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={'style':'width:100%'}))

class EditForm(Form):
    id = forms.CharField(widget=forms.HiddenInput())
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    is_active = forms.BooleanField(required=False, widget=forms.CheckboxInput())
    username = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%', 'autocomplete':'off'}))
    realm = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
