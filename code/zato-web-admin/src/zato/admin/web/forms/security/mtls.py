# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web.forms.base import Form

class CreateForm(Form):
    id = forms.CharField(widget=forms.HiddenInput())
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    cert_path = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    key_path = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    ca_certs_path = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    client_cert_fingerprint = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    client_cert_subject_dn = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))

class EditForm(Form):
    id = forms.CharField(widget=forms.HiddenInput())
    name = forms.CharField(widget=forms.TextInput(attrs={'class':'required', 'style':'width:100%'}))
    cert_path = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    key_path = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    ca_certs_path = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    client_cert_fingerprint = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
    client_cert_subject_dn = forms.CharField(required=False, widget=forms.TextInput(attrs={'style':'width:100%'}))
