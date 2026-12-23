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
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.urls import re_path as url
from django.views.static import serve as static_serve

# Zato
from zato.admin.web.views import method_allowed

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from django.http import HttpResponse
    from zato.common.typing_ import any_, anylist, stranydict

    # Dummy assignments to satisfy type checkers
    any_ = any_
    anylist = anylist
    HttpResponse = HttpResponse
    stranydict = stranydict

# ################################################################################################################################
# ################################################################################################################################

Extra_Root_Env_Key = 'Zato_Extra_Root_01'

# The root of the additional screens, None if there are none
Extra_Root = os.environ.get(Extra_Root_Env_Key)

# The directory under the root whose files are served
_served_directory = 'dist/dashboard/'

# The module under the root that lists the screens
_screens_module = 'dashboard.screens'

if Extra_Root is not None:
    sys.path.append(Extra_Root)

# ################################################################################################################################
# ################################################################################################################################

def get_screens() -> 'anylist':
    """ The screens that the extra root adds, each with the name and pattern of its URL, its view, its menu and its label in that menu.
    """
    if Extra_Root is None:
        out = []
    else:
        module = import_module(_screens_module)
        out = module.screens

    return out

# ################################################################################################################################

def get_url_patterns() -> 'anylist':
    """ The URL patterns of the files and of the screens of the extra root.
    """

    # Our response to produce
    out = []

    if Extra_Root is None:
        return out

    # The files that the screens use ..
    file_pattern = url(r'^zato/extra-root/(?P<path>.+)$', login_required(extra_root_file), name='extra-root-file')
    out.append(file_pattern)

    # .. and the screens themselves.
    for screen in get_screens():
        view = login_required(screen.view)
        screen_pattern = url(screen.pattern, view, name=screen.name)
        out.append(screen_pattern)

    return out

# ################################################################################################################################

def menu_context(req:'any_') -> 'stranydict':
    """ The menus of the extra root, each with the screens that it links to.
    """
    menus:'stranydict' = {}

    for screen in get_screens():
        screens = menus.setdefault(screen.menu, [])
        screens.append(screen)

    out = {'extra_menus': menus}
    return out

# ################################################################################################################################

@method_allowed('GET')
def extra_root_file(req:'any_', path:'str') -> 'HttpResponse':
    """ A file from the served directory of the extra root.
    """

    # The path is normalized before it is checked ..
    path = normpath(path)

    # .. only the files under the served directory are served ..
    if not path.startswith(_served_directory):
        raise Http404()

    # .. and the path is resolved under the root, never outside of it.
    response = static_serve(req, path, document_root=Extra_Root)
    return response

# ################################################################################################################################
# ################################################################################################################################
