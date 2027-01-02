# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from typing import NamedTuple

# Zato
from zato.admin.web.extra_root import Extra_Root
from zato.common.api import Workflow_Handler

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

    # Dummy assignments to satisfy type checkers
    any_ = any_

# ################################################################################################################################
# ################################################################################################################################

workflow_item_list = list['WorkflowItem']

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
    if Extra_Root is None:
        return out

    # .. otherwise, the server lists the workflows that its engine has deployed.
    response = req.zato.client.invoke(Workflow_Handler.Service_Get_List)

    for workflow in response.data:
        item = WorkflowItem(workflow['name'], workflow['version'])
        out.append(item)

    return out

# ################################################################################################################################
# ################################################################################################################################
