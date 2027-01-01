# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os

# Django
from django.http import HttpRequest, JsonResponse

# Zato
from zato.admin.web.views import method_allowed
from zato.common.util.updates import Updater, UpdaterConfig

# ################################################################################################################################
# ################################################################################################################################

current_dir = os.path.dirname(os.path.abspath(__file__))

updater_config = UpdaterConfig(current_dir=current_dir)
updater = Updater(updater_config)

# ################################################################################################################################
# ################################################################################################################################

@method_allowed('GET')
def check_availability(req:'HttpRequest') -> 'JsonResponse':
    """ Returns information on whether a newer version is available.
    """

    # Our response to produce
    out = {'updates_available': False}

    # This runs on each dashboard page load, so it must not use git clone
    # which takes 10+ seconds and blocks the single-threaded worker for that long.
    result = updater.check_latest_version(allow_git_clone=False)

    if result['success']:
        current_version = updater.get_zato_version()
        out['updates_available'] = current_version != result['version']

    return JsonResponse(out)

# ################################################################################################################################
# ################################################################################################################################
