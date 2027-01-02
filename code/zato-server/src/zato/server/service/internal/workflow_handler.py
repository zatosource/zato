# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.api import Workflow_Handler
from zato.common.util.workflow_handler import validate_handler, validate_handler_keys
from zato.common.worker_slot import is_config_process
from zato.server.workflow_query import check_workflow_in_process, query_workflow_is_deployed

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, stranydict
    from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

def ensure_workflow_is_deployed(service:'Service', workflow_name:'str') -> 'None':
    """ Rejects the name of a workflow that is not deployed. Without the workflow engine in the server,
    the service that checks it does not exist and every workflow is rejected.
    """
    service_store = service.server.service_store

    if not service_store.is_deployed(Workflow_Handler.Service_Check):
        msg = f'Workflow `{workflow_name}` cannot be a handler because the workflow engine is not installed'
        raise Exception(msg)

    # The engine runs in the worker only, so the config process asks the worker ..
    if is_config_process():
        is_deployed = query_workflow_is_deployed(service.server, workflow_name)

    # .. and any other process checks it in its own engine.
    else:
        is_deployed = check_workflow_in_process(service.server, workflow_name)

    if not is_deployed:
        msg = f'Workflow `{workflow_name}` is not deployed'
        raise Exception(msg)

# ################################################################################################################################

def ensure_handler(service:'Service', service_name:'any_', workflow_name:'any_', object_description:'str') -> 'None':
    """ Rejects an object that does not name exactly one of a service and a workflow, or that names a workflow
    which is not deployed.
    """
    validate_handler(service_name, workflow_name, object_description)

    if workflow_name:
        ensure_workflow_is_deployed(service, workflow_name)

# ################################################################################################################################

def ensure_handler_keys(service:'Service', data:'stranydict', object_description:'str') -> 'None':
    """ Rejects a dictionary that does not have exactly one of the keys of a service and of a workflow,
    or whose workflow is not deployed.
    """
    validate_handler_keys(data, object_description)

    if workflow_name := data.get(Workflow_Handler.Key_Workflow):
        ensure_workflow_is_deployed(service, workflow_name)

# ################################################################################################################################

def ensure_handler_list(service:'Service', data_list:'anylist', object_description:'str') -> 'None':
    """ Applies ensure_handler_keys to each dictionary of a list, e.g. to the routing rules of a Kafka channel.
    """
    for data in data_list:
        ensure_handler_keys(service, data, object_description)

# ################################################################################################################################
# ################################################################################################################################
