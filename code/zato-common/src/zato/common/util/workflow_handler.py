# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.api import Workflow_Handler

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, stranydict, strnone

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
