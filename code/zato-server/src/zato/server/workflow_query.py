# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The workflow engine runs in the worker process only, so the config process, which runs the services that change
# configuration, asks the worker through a query of the control channel whether a workflow that an object names
# as its handler is deployed.

# Zato
from zato.common.api import Workflow_Handler
from zato.server.control.hub import EntryStatus

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import stranydict
    from zato.server.base.parallel import ParallelServer

    ParallelServer = ParallelServer
    stranydict = stranydict

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    Key_Action = 'action'
    Key_Workflow_Name = 'workflow_name'
    Key_Is_Deployed = 'is_deployed'

    Action_Check = 'workflow.check'

# ################################################################################################################################
# ################################################################################################################################

class WorkflowQueryError(Exception):
    """ The worker did not answer whether a workflow is deployed.
    """

# ################################################################################################################################
# ################################################################################################################################

def check_workflow_in_process(server:'ParallelServer', workflow_name:'str') -> 'bool':
    """ Returns whether a workflow is deployed in the engine of this process.
    """
    request = {ModuleCtx.Key_Workflow_Name: workflow_name}
    response = server.invoke(Workflow_Handler.Service_Check, request, serialize=False, skip_response_elem=True)

    out = response[ModuleCtx.Key_Is_Deployed]
    return out

# ################################################################################################################################

def query_workflow_is_deployed(server:'ParallelServer', workflow_name:'str') -> 'bool':
    """ Returns whether a workflow is deployed in the engine of the worker, which the config process asks.
    """
    body = {
        ModuleCtx.Key_Action: ModuleCtx.Action_Check,
        ModuleCtx.Key_Workflow_Name: workflow_name,
    }

    result = server.worker.client.query(body)
    status = result['status']

    if status != EntryStatus.OK:
        raise WorkflowQueryError(f'The worker did not answer whether workflow `{workflow_name}` is deployed, status `{status}`')

    out = result['body'][ModuleCtx.Key_Is_Deployed]
    return out

# ################################################################################################################################

def is_workflow_query(body:'stranydict') -> 'bool':
    """ Says whether a query of the config process asks about a workflow.
    """
    out = body[ModuleCtx.Key_Action] == ModuleCtx.Action_Check
    return out

# ################################################################################################################################

def handle_workflow_query(server:'ParallelServer', body:'stranydict') -> 'stranydict':
    """ Answers a query of the config process about a workflow in the worker.
    """
    workflow_name = body[ModuleCtx.Key_Workflow_Name]
    is_deployed = check_workflow_in_process(server, workflow_name)

    out = {ModuleCtx.Key_Is_Deployed: is_deployed}
    return out

# ################################################################################################################################
# ################################################################################################################################
