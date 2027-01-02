# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web.forms import INITIAL_CHOICES

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydictnone, anylist, stranydict, strlist, strnone

    any_ = any_
    anydictnone = anydictnone
    anylist = anylist
    stranydict = stranydict
    strlist = strlist
    strnone = strnone

# ################################################################################################################################
# ################################################################################################################################

class Handler_Type:
    Service = 'service'

_select_attrs = {
    'style': 'width:100%',
}

# An option has the type of its handler in this attribute
_type_attribute = 'data-type'

# ################################################################################################################################
# ################################################################################################################################

class HandlerSelect(forms.Select):
    """ The select of a handler, each option of which has the type of its handler.
    """
    def __init__(self) -> 'None':
        super().__init__(_select_attrs)

# ################################################################################################################################

    def optgroups(self, name:'str', value:'anylist', attrs:'anydictnone'=None) -> 'anylist':

        out = super().optgroups(name, value, attrs)

        for _, options, _ in out:
            for option in options:

                # The empty choice has no type
                if option['value']:
                    option['attrs'][_type_attribute] = Handler_Type.Service

        return out

# ################################################################################################################################
# ################################################################################################################################

def new_handler_field() -> 'forms.ChoiceField':
    """ The select of a form's handler.
    """
    out = forms.ChoiceField(widget=HandlerSelect())
    return out

# ################################################################################################################################

def new_handler_type_field() -> 'forms.CharField':
    """ The type of the handler picked in a form.
    """
    out = forms.CharField(required=False, initial=Handler_Type.Service, widget=forms.HiddenInput())
    return out

# ################################################################################################################################

def add_handlers(form:'any_', req:'any_', should_include_scheduler:'bool'=False) -> 'anylist':
    """ Fills the select of a form's handler with the services. Returns their choices.
    """
    request = {
        'name_filter': '*',
        'should_include_scheduler': should_include_scheduler,
    }

    response = req.zato.client.invoke('zato.service.get-list', request)

    out = []

    for service in response.data:
        out.append([service.name, service.name])

    form.fields['handler'].choices = [INITIAL_CHOICES] + out

    return out

# ################################################################################################################################

def get_listed_handler(service_name:'strnone') -> 'tuple[str, str]':
    """ The name and the type of the handler of a listed object, with an empty name for an object without a service.
    """
    if service_name is None:
        service_name = ''

    return service_name, Handler_Type.Service

# ################################################################################################################################

def get_handler(params:'any_', prefix:'str') -> 'stranydict':
    """ The handler posted in a form as the key of a request to an admin service with its name.
    """
    out = {'service': params[prefix + 'handler']}
    return out

# ################################################################################################################################
# ################################################################################################################################
