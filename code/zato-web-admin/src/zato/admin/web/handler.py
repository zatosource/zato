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
from zato.common.api import Workflow_Handler
from zato.common.util.workflow_handler import get_handler_keys

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydictnone, anylist, stranydict, strintdict, strlist, strnone

    any_ = any_
    anydictnone = anydictnone
    anylist = anylist
    stranydict = stranydict
    strintdict = strintdict
    strlist = strlist
    strnone = strnone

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

# A start setting has the ID of the select of its form's handler and the type of handler it applies to in these attributes
_type_of_attribute       = 'data-type-of'
_type_required_attribute = 'data-type-required'

# What each value of a start setting is shown as
_start_value_labels = {
    Workflow_Handler.Responds_Instance_ID:        'Instance ID',
    Workflow_Handler.Responds_Result:             'Result',
    Workflow_Handler.Offset_Commit_On_Start:      'On start',
    Workflow_Handler.Offset_Commit_On_Completion: 'On completion',
    Workflow_Handler.Overlap_Concurrent:          'Concurrent',
    Workflow_Handler.Overlap_Skip:                'Skip',
    Workflow_Handler.Unit_File:                   'File',
    Workflow_Handler.Unit_Line:                   'Line',
    Workflow_Handler.Unit_CSV_Row:                'CSV row',
    Workflow_Handler.Ack_On_Receipt:              'On receipt',
    Workflow_Handler.Ack_Disabled:                'Disabled',
    Workflow_Handler.Data_Access_Read_Write:      'Read and write',
    Workflow_Handler.Data_Access_Read_Only:       'Read only',
}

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

def get_listed_handler(service_name:'strnone', workflow_name:'strnone') -> 'tuple[strnone, str]':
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

def get_start_value_choices(values:'strlist') -> 'anylist':
    """ The choices of a select of a start setting, each value with its label.
    """
    out = []

    for value in values:
        out.append([value, _start_value_labels[value]])

    return out

# ################################################################################################################################

def add_workflows(form:'any_', req:'any_') -> 'None':
    """ Fills the select of the workflow of a form that picks its workflow apart from its services.
    """
    choices:'anylist' = [INITIAL_CHOICES]

    for workflow in get_workflow_list(req):
        choices.append([workflow.name, workflow.name])

    form.fields[Workflow_Handler.Key_Workflow].choices = choices

# ################################################################################################################################

def add_start_settings(form:'any_', settings:'stranydict', handler_field_name:'str'='handler') -> 'None':
    """ Adds to a form a field for each start setting of its object, which is enabled only while the handler is a workflow.
    """
    attrs = {
        'style': 'width:100%',
        _type_of_attribute: form[handler_field_name].auto_id,
        _type_required_attribute: Handler_Type.Workflow,
    }

    for key, (default, values) in settings.items():

        # A setting with a list of values is a select of them ..
        if values:
            choices = get_start_value_choices(values)
            widget = forms.Select(attrs=attrs)
            field = forms.ChoiceField(required=False, choices=choices, initial=default, widget=widget)

        # .. and any other is a text field.
        else:
            widget = forms.TextInput(attrs=attrs)
            field = forms.CharField(required=False, initial=default, widget=widget)

        form.fields[key] = field

# ################################################################################################################################

def get_listed_start_settings(item:'any_', workflow_name:'strnone', settings:'stranydict') -> 'stranydict':
    """ The start settings of a listed object, each at its default when the object is handled by a service.
    """
    out:'stranydict' = {}

    for key, (default, _) in settings.items():

        # A listing leaves out empty values, and an empty value is the default of its setting
        if workflow_name and key in item:
            out[key] = item[key]
        else:
            out[key] = default

    return out

# ################################################################################################################################

def get_start_settings(params:'any_', prefix:'str', settings:'stranydict') -> 'stranydict':
    """ The start settings posted in a form as the keys of a request to an admin service,
    none of them when the handler is a service.
    """
    out:'stranydict' = {}

    if params[prefix + 'handler_type'] == Handler_Type.Workflow:
        for key in settings:
            out[key] = params[prefix + key]

    return out

# ################################################################################################################################
# ################################################################################################################################
