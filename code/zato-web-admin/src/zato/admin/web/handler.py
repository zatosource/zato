# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# Zato
from zato.admin.web.forms import INITIAL_CHOICES
from zato.admin.web.views.workflows import get_workflow_list
from zato.common.util.workflow_handler import get_handler_keys

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydictnone, anylist, stranydict, strintdict, strnone, strtuple

    any_ = any_
    anydictnone = anydictnone
    anylist = anylist
    stranydict = stranydict
    strintdict = strintdict
    strnone = strnone
    strtuple = strtuple

# ################################################################################################################################
# ################################################################################################################################

class Handler_Type:
    Service  = 'service'
    Workflow = 'workflow'

class Handler_Group:
    Services  = 'Services'
    Workflows = 'Workflows'

# The type of each handler, by the group of the select it is in
_handler_type_by_group = {
    Handler_Group.Services:  Handler_Type.Service,
    Handler_Group.Workflows: Handler_Type.Workflow,
}

# The select shows each of its groups as a tab of its menu
_select_attrs = {
    'class': 'dashboard-select-tabbed',
    'style': 'width:100%',
}

# An option has the type of its handler and the text shown dimmed after its label in these attributes
_type_attribute   = 'data-type'
_detail_attribute = 'data-detail'

# What the version of a workflow is shown with before it
_version_prefix = 'v'

# ################################################################################################################################
# ################################################################################################################################

class HandlerSelect(forms.Select):
    """ The select of a handler - each option has the type of its handler, and a workflow has its version
    shown after its name.
    """
    def __init__(self) -> 'None':
        super().__init__(_select_attrs)
        self.workflow_versions:'strintdict' = {}

# ################################################################################################################################

    def optgroups(self, name:'str', value:'anylist', attrs:'anydictnone'=None) -> 'anylist':

        out = super().optgroups(name, value, attrs)

        for group_name, options, _ in out:

            # The empty choice is in no group and it has no type ..
            if not group_name:
                continue

            # .. every other option has the type of its group ..
            handler_type = _handler_type_by_group[group_name]

            for option in options:
                option['attrs'][_type_attribute] = handler_type

                # .. and a workflow has the number of its latest version too.
                if handler_type == Handler_Type.Workflow:
                    version = self.workflow_versions[option['value']]
                    option['attrs'][_detail_attribute] = f'{_version_prefix}{version}'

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
    """ The type of the handler picked in a form, which the select keeps up to date.
    """
    out = forms.CharField(required=False, widget=forms.HiddenInput())
    return out

# ################################################################################################################################

def add_handlers(form:'any_', req:'any_', should_include_scheduler:'bool'=False) -> 'anylist':
    """ Fills the select of a form's handler with the services and the workflows. Returns the choices of the services.
    """
    request = {
        'name_filter': '*',
        'should_include_scheduler': should_include_scheduler,
    }

    response = req.zato.client.invoke('zato.service.get-list', request)

    # The services ..
    out = []

    for service in response.data:
        out.append([service.name, service.name])

    # .. the workflows, each with its version ..
    workflow_list = get_workflow_list(req)
    workflow_choices = []
    workflow_versions = {}

    for workflow in workflow_list:
        workflow_choices.append([workflow.name, workflow.name])
        workflow_versions[workflow.name] = workflow.version

    # .. and both of them, each as a group of the select.
    field = form.fields['handler']
    field.choices = [
        INITIAL_CHOICES,
        [Handler_Group.Services, out],
        [Handler_Group.Workflows, workflow_choices],
    ]
    field.widget.workflow_versions = workflow_versions

    return out

# ################################################################################################################################

def get_listed_handler(service_name:'strnone', workflow_name:'strnone') -> 'strtuple':
    """ The name and the type of the handler of a listed object, which has either a service or a workflow.
    """
    if workflow_name:
        out = workflow_name, Handler_Type.Workflow
    else:
        out = service_name, Handler_Type.Service

    return out

# ################################################################################################################################

def get_handler(params:'any_', prefix:'str') -> 'stranydict':
    """ The handler posted in a form as the key of a request to an admin service with its name,
    either {'service': name} or {'workflow': name}.
    """
    handler = params[prefix + 'handler']
    handler_type = params[prefix + 'handler_type']

    out = get_handler_keys(handler, handler_type)
    return out

# ################################################################################################################################
# ################################################################################################################################
