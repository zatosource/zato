# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The engine that files of rules are deployed to runs in the worker process only, so the config process, which receives
# each deployment, has the worker deploy the file through a query of the control channel and returns the refusal
# of the worker to the caller of the deployment.

# stdlib
from http.client import SERVICE_UNAVAILABLE
from logging import getLogger

# Zato
from zato.common.api import Event_Rules
from zato.common.exception import Reportable
from zato.server.config_forward import describe_error, raise_error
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

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    Key_Action    = 'action'
    Key_File_Path = 'file_path'
    Key_Error     = 'error'

    Action_Deploy = 'event-rules.deploy'

# ################################################################################################################################
# ################################################################################################################################

def deploy_rules_in_worker(server:'ParallelServer', cid:'str', file_path:'str') -> 'bool':
    """ Has the worker deploy a file of rules and raises the refusal of the worker, if there is one.
    Returns False if no worker is ready, in which case the file is not deployed.
    """
    body = {
        ModuleCtx.Key_Action: ModuleCtx.Action_Deploy,
        ModuleCtx.Key_File_Path: file_path,
    }

    result = server.worker.client.query(body)
    status = result['status']

    if status == EntryStatus.Unavailable:
        return False

    if status != EntryStatus.OK:
        message = f'The worker did not confirm the deployment of file of rules `{file_path}`, status `{status}`'
        raise Reportable(cid, message, SERVICE_UNAVAILABLE, needs_msg=True)

    error = result['body'][ModuleCtx.Key_Error]

    if error is not None:
        raise_error(cid, error)

    return True

# ################################################################################################################################

def is_event_rules_query(body:'stranydict') -> 'bool':
    """ Says whether a query of the config process is a deployment of a file of rules.
    """
    out = body[ModuleCtx.Key_Action] == ModuleCtx.Action_Deploy
    return out

# ################################################################################################################################

def handle_event_rules_query(server:'ParallelServer', body:'stranydict') -> 'stranydict':
    """ Deploys a file of rules in the worker and returns the error of the deployment, None for a file that is in effect.
    """
    file_path = body[ModuleCtx.Key_File_Path]
    error = None

    try:
        _ = server.invoke(Event_Rules.Service_Deploy_File, {'file_path': file_path})
    except Exception as e:

        # The caller of the deployment receives a refusal in full, while the traceback of any other error is only here
        if not isinstance(e, Reportable):
            logger.exception('Could not deploy file of rules `%s`', file_path)

        error = describe_error(e)

    out = {ModuleCtx.Key_Error: error}
    return out

# ################################################################################################################################
# ################################################################################################################################
