# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys
from importlib import import_module
from posixpath import normpath
from typing import NamedTuple

# Django
from django.http import Http404
from django.views.static import serve as static_serve

# Zato
from zato.admin.web.views import method_allowed
from zato.common.api import Workflow_Handler

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from django.http import HttpResponse
    from zato.common.typing_ import any_, stranydict

    # Dummy assignments to satisfy type checkers
    any_ = any_
    HttpResponse = HttpResponse
    stranydict = stranydict

# ################################################################################################################################
# ################################################################################################################################

workflow_item_list = list['WorkflowItem']

# ################################################################################################################################
# ################################################################################################################################

Extra_Root_Env_Key = 'Zato_Extra_Root_01'

# The directory under the root whose files are served
_extra_root_served = 'dist/dashboard/'

_extra_root = os.environ.get(Extra_Root_Env_Key)

if _extra_root is not None:
    sys.path.append(_extra_root)

# ################################################################################################################################
# ################################################################################################################################

class WorkflowItem(NamedTuple):
    name: str
    version: int

# ################################################################################################################################
# ################################################################################################################################

def get_workflow_list(req:'any_') -> 'workflow_item_list':
    """ The deployed workflows, each with the number of its latest version, which are exactly the workflows
    that the server accepts as the handler of a channel, a job or a schedule.
    """
    out:'workflow_item_list' = []

    # Without the root of the workflows, there are no workflows ..
    if _extra_root is None:
        return out

    # .. otherwise, the server lists the workflows that its engine has deployed.
    response = req.zato.client.invoke(Workflow_Handler.Service_Get_List)

    for workflow in response.data:
        item = WorkflowItem(workflow['name'], workflow['version'])
        out.append(item)

    return out

# ################################################################################################################################
# ################################################################################################################################

def menu_context(req:'any_') -> 'stranydict':
    out = {'is_workflows_enabled': _extra_root is not None}
    return out

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('GET', 'POST')
def screen(req:'any_', path:'str') -> 'HttpResponse':

    if _extra_root is None:
        raise Http404()

    screens = import_module('workflows.views')
    response = screens.dispatch(req, path)
    return response

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('GET')
def extra_root_file(req:'any_', path:'str') -> 'HttpResponse':

    if _extra_root is None:
        raise Http404()

    # The path is normalized before it is checked ..
    path = normpath(path)

    # .. only the files under the served directory are served ..
    if not path.startswith(_extra_root_served):
        raise Http404()

    # .. and the path is resolved under the root, never outside of it.
    response = static_serve(req, path, document_root=_extra_root)
    return response

# ################################################################################################################################
# ################################################################################################################################
