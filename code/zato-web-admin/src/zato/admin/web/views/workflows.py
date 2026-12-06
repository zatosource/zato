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

# Django
from django.http import Http404
from django.views.static import serve as static_serve

# Zato
from zato.admin.web.views import method_allowed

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

Extra_Root_Env_Key = 'Zato_Extra_Root_01'

# The directory under the root whose files are served
_extra_root_served = 'dist/dashboard/'

_extra_root = os.environ.get(Extra_Root_Env_Key)

if _extra_root is None:
    _screens = None
else:
    sys.path.append(_extra_root)
    _screens = import_module('workflows.views')

# ################################################################################################################################
# ################################################################################################################################

def menu_context(req:'any_') -> 'stranydict':
    out = {'is_workflows_enabled': _extra_root is not None}
    return out

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('GET', 'POST')
def screen(req:'any_', path:'str') -> 'HttpResponse':

    if _screens is None:
        raise Http404()

    response = _screens.dispatch(req, path)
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
