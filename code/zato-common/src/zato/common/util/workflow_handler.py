# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from re import compile as re_compile
from typing import NamedTuple

# lxml
from lxml.etree import fromstring, QName

# Zato
from zato.common.api import Workflow_Handler
from zato.common.util.xml_.core import xml_parser

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, stranydict, strnone

# ################################################################################################################################
# ################################################################################################################################

# The local name of the body of a SOAP envelope, the same in SOAP 1.1 and SOAP 1.2
_soap_body_local_name = 'Body'

# A field of an HL7 v2 message as the business key setting of a channel names it, e.g. PID-3 or PID-3.1
_hl7_field_path = re_compile(r'^([A-Z][A-Z0-9]{2})-(\d+)(?:\.(\d+))?$')

# The separators of the segments of an HL7 v2 message, as senders use them
_hl7_segment_separator = re_compile(r'\r\n|\r|\n')

# The header segment of an HL7 v2 message and the places in it of the separators of fields and of components
_hl7_header_segment = 'MSH'
_hl7_field_separator_index = 3
_hl7_component_separator_index = 4

# ################################################################################################################################
# ################################################################################################################################

class HL7FieldPath(NamedTuple):
    """ The segment, the field and the component, or zero for the whole field, of an HL7 v2 message.
    """
    segment: str
    field: int
    component: int

# The start settings of each type of object handled by a workflow, each with its default
# and the values it accepts, None meaning any text
Start_Settings_HTTP = {
    Workflow_Handler.Key_Responds:     (Workflow_Handler.Default_Responds, Workflow_Handler.Responds_List),
    Workflow_Handler.Key_Business_Key: (Workflow_Handler.Default_Business_Key, None),
}

Start_Settings_Kafka = {
    Workflow_Handler.Key_Business_Key:  (Workflow_Handler.Default_Business_Key, None),
    Workflow_Handler.Key_Offset_Commit: (Workflow_Handler.Default_Offset_Commit, Workflow_Handler.Offset_Commit_List),
}

Start_Settings_Job = {
    Workflow_Handler.Key_Overlap: (Workflow_Handler.Default_Overlap, Workflow_Handler.Overlap_List),
}

Start_Settings_File_Transfer = {
    Workflow_Handler.Key_Unit:         (Workflow_Handler.Default_Unit, Workflow_Handler.Unit_List),
    Workflow_Handler.Key_Business_Key: (Workflow_Handler.Default_Business_Key, None),
}

Start_Settings_HL7 = {
    Workflow_Handler.Key_Ack:          (Workflow_Handler.Default_Ack, Workflow_Handler.Ack_List),
    Workflow_Handler.Key_Business_Key: (Workflow_Handler.Default_Business_Key, None),
}

Start_Settings_MCP_Tool = {
    Workflow_Handler.Tool_Key_Description: ('', None),
    Workflow_Handler.Tool_Key_Data_Access: (Workflow_Handler.Default_Data_Access, Workflow_Handler.Data_Access_List),
    Workflow_Handler.Key_Responds:         (Workflow_Handler.Default_Responds, Workflow_Handler.Responds_List),
    Workflow_Handler.Key_Business_Key:     (Workflow_Handler.Default_Business_Key, None),
}

# ################################################################################################################################
# ################################################################################################################################

def validate_handler(service_name:'any_', workflow_name:'any_', object_description:'str') -> 'None':
    """ Rejects an object that names both a service and a workflow as its handler, or neither of them.
    """
    if service_name:
        if workflow_name:
            msg = f'{object_description} names both service `{service_name}` and workflow `{workflow_name}`'
            msg += ', exactly one of them is required'
            raise Exception(msg)

    # .. an object with no service requires a workflow.
    elif not workflow_name:
        msg = f'{object_description} names neither a service nor a workflow, exactly one of them is required'
        raise Exception(msg)

# ################################################################################################################################

def get_handler_names(data:'stranydict', object_description:'str') -> 'tuple[strnone, strnone]':
    """ Returns the name of the service and the name of the workflow of a dictionary, e.g. an enmasse entry,
    a Kafka channel, a routing rule or a file transfer schedule, exactly one of which is not None.
    Rejects a dictionary that has both keys or neither of them.
    """
    service_name = data.get(Workflow_Handler.Key_Service)
    workflow_name = data.get(Workflow_Handler.Key_Workflow)

    validate_handler(service_name, workflow_name, object_description)

    return service_name, workflow_name

# ################################################################################################################################

def validate_handler_keys(data:'stranydict', object_description:'str') -> 'None':
    """ Rejects a dictionary, e.g. a Kafka channel, a routing rule or a file transfer schedule, that has both the key
    of a service and the key of a workflow, or neither of them.
    """
    _ = get_handler_names(data, object_description)

# ################################################################################################################################

def get_handler_entry(service_name:'strnone', workflow_name:'strnone') -> 'stranydict':
    """ Returns the key of the handler of an object with its name, either `service` or `workflow`,
    as enmasse exports it.
    """
    if workflow_name:
        out = {Workflow_Handler.Key_Workflow: workflow_name}

    # .. anything else is handled by a service.
    else:
        out = {Workflow_Handler.Key_Service: service_name}

    return out

# ################################################################################################################################

def set_start_settings(data:'stranydict', settings:'stranydict', object_description:'str') -> 'None':
    """ Gives each start setting of an object handled by a workflow its default when the object does not set it,
    and rejects a value that the setting does not accept.
    """
    for key, (default, allowed) in settings.items():

        # A setting that an object does not set is at its default ..
        value = data.get(key)
        if not value:
            value = default

        # .. and one that it sets must be one of the values of the setting.
        if allowed is not None:
            if value not in allowed:
                msg = f'{object_description} sets `{key}` to `{value}`, which is not one of {allowed}'
                raise Exception(msg)

        data[key] = value

# ################################################################################################################################

def prepare_workflow_tools(workflow_tools:'anylist', services:'anylist', gateway_name:'str') -> 'None':
    """ Rejects a workflow tool of an MCP gateway without a workflow or with the name of another tool of the gateway,
    and gives each start setting of each tool its default when the tool does not set it.
    """
    tool_names = set(services)

    for workflow_tool in workflow_tools:

        tool_name = workflow_tool[Workflow_Handler.Tool_Key_Name]
        description = f'Workflow tool `{tool_name}` of MCP gateway `{gateway_name}`'

        if not workflow_tool[Workflow_Handler.Tool_Key_Workflow]:
            raise Exception(f'{description} names no workflow')

        if tool_name in tool_names:
            raise Exception(f'{description} has the name of another tool of the gateway')

        tool_names.add(tool_name)
        set_start_settings(workflow_tool, Start_Settings_MCP_Tool, description)

# ################################################################################################################################

def get_start_attrs(data:'stranydict', workflow_name:'strnone', settings:'stranydict', object_description:'str') -> 'stranydict':
    """ Returns the start settings of an object, e.g. an enmasse entry, each at its default when the object
    does not set it, or no settings for an object handled by a service.
    """
    out:'stranydict' = {}

    if workflow_name:
        for key in settings:
            if key in data:
                out[key] = data[key]
        set_start_settings(out, settings, object_description)

    return out

# ################################################################################################################################

def get_start_entry(data:'any_', workflow_name:'strnone', settings:'stranydict') -> 'stranydict':
    """ Returns the start settings of an object handled by a workflow that differ from their defaults,
    as enmasse exports them.
    """
    out:'stranydict' = {}

    if workflow_name:
        for key, (default, _) in settings.items():
            value = data[key]
            if value != default:
                out[key] = value

    return out

# ################################################################################################################################

class WorkflowBusinessKeyMissing(Exception):
    """ Raised for a request without the field that the business key setting of its channel names.
    """

# ################################################################################################################################

def get_business_key(data:'any_', field:'str', object_description:'str') -> 'str':
    """ Returns the value of the top-level field of a request that the business key setting of a channel names,
    as the key under which the workflow is started.
    """
    if not isinstance(data, dict):
        msg = f'{object_description} requires field `{field}` as its business key, the request is not a dictionary'
        raise WorkflowBusinessKeyMissing(msg)

    if field not in data:
        msg = f'{object_description} requires field `{field}` as its business key, the request does not have it'
        raise WorkflowBusinessKeyMissing(msg)

    value = data[field]

    out = str(value)
    return out

# ################################################################################################################################

class WorkflowInstanceNotCompleted(Exception):
    """ Raised by the start of a workflow that responds with the result of the instance it started,
    for an instance that failed or was terminated.
    """

# ################################################################################################################################

def parse_hl7_field_path(path:'str', object_description:'str') -> 'HL7FieldPath':
    """ Returns the segment, the field and the component, or zero for the whole field, that a path
    such as `PID-3` or `PID-3.1` names.
    """
    match = _hl7_field_path.match(path)

    if not match:
        msg = f'{object_description} names `{path}` as its business key, which is not an HL7 field such as PID-3 or PID-3.1'
        raise Exception(msg)

    segment, field, component = match.groups()

    if component is None:
        component_number = 0
    else:
        component_number = int(component)

    out = HL7FieldPath(segment, int(field), component_number)
    return out

# ################################################################################################################################

def get_hl7_business_key(message:'str', path:'str', object_description:'str') -> 'str':
    """ Returns the value of the field of an HL7 v2 message that the business key setting of a channel names,
    as the key under which the workflow is started.
    """
    field_path = parse_hl7_field_path(path, object_description)
    segments = _hl7_segment_separator.split(message)

    # The header of the message gives the separators of its fields and of their components ..
    header = segments[0]
    field_separator = header[_hl7_field_separator_index]
    component_separator = header[_hl7_component_separator_index]

    # .. the first segment of the type that the path names has the field ..
    for segment in segments:
        fields = segment.split(field_separator)
        if fields[0] == field_path.segment:
            break
    else:
        msg = f'{object_description} requires {path} as its business key, the message has no {field_path.segment} segment'
        raise WorkflowBusinessKeyMissing(msg)

    # .. counted from one, except in the header, whose first field is the field separator itself ..
    if field_path.segment == _hl7_header_segment:
        index = field_path.field - 1
    else:
        index = field_path.field

    if index >= len(fields):
        msg = f'{object_description} requires {path} as its business key, the message does not have it'
        raise WorkflowBusinessKeyMissing(msg)

    value = fields[index]

    # .. and a path that names a component takes that component alone.
    if field_path.component:
        components = value.split(component_separator)
        component_index = field_path.component - 1

        if component_index >= len(components):
            msg = f'{object_description} requires {path} as its business key, the message does not have it'
            raise WorkflowBusinessKeyMissing(msg)

        value = components[component_index]

    if not value:
        msg = f'{object_description} requires {path} as its business key, the message has it empty'
        raise WorkflowBusinessKeyMissing(msg)

    return value

# ################################################################################################################################

def get_soap_business_key(envelope:'bytes', field:'str', object_description:'str') -> 'str':
    """ Returns the text of the first element of the SOAP body whose local name the business key setting of a channel
    names, as the key under which the workflow is started.
    """
    root = fromstring(envelope, parser=xml_parser)

    # Find the body of the envelope ..
    for element in root:
        if QName(element).localname == _soap_body_local_name:
            body = element
            break
    else:
        msg = f'{object_description} requires element `{field}` as its business key, the request has no SOAP body'
        raise WorkflowBusinessKeyMissing(msg)

    # .. and the first element in it of the local name required.
    for element in body.iter():
        if isinstance(element.tag, str):
            if QName(element).localname == field:
                out = element.text
                break
    else:
        msg = f'{object_description} requires element `{field}` as its business key, the SOAP body does not have it'
        raise WorkflowBusinessKeyMissing(msg)

    if out is None:
        out = ''

    return out

# ################################################################################################################################

def get_handler_keys(handler:'str', handler_type:'str') -> 'stranydict':
    """ Returns the key and the name of the handler of an object, as a request to an admin service includes them,
    from the name of the handler and its type.
    """
    if handler_type == Workflow_Handler.Type_Workflow:
        out = {Workflow_Handler.Key_Workflow: handler}

    # .. anything else is a service.
    else:
        out = {Workflow_Handler.Key_Service: handler}

    return out

# ################################################################################################################################
# ################################################################################################################################
