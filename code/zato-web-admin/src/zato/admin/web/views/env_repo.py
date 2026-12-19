# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import re
import time
from datetime import datetime, timezone
from json import dumps
from logging import getLogger

# Django
from django.template.response import TemplateResponse

# Zato
from zato.admin.web.env_repo_local import ensure_key, handle_request as handle_request_locally, handle_request_now
from zato.admin.web.views import method_allowed
from zato.admin.web.views.settings.base import SettingsBaseView
from zato.admin.web.views.settings.config import env_repo_page_config
from zato.admin.web.views.settings.utils import json_response
from zato.common.env_repo import Env_Repo, get_link_dir, get_new_repo_url, is_host_mode, parse_repo_name, read_current, \
    read_public_key, read_status, set_local_dir, write_request
from zato.common.util.updates import Updater, UpdaterConfig

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from django.http import HttpRequest, HttpResponse, QueryDict
    from zato.common.typing_ import anydict, anydictnone

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

current_dir = os.path.dirname(os.path.abspath(__file__))

updater_config = UpdaterConfig(current_dir=current_dir)
updater = Updater(updater_config)

_Branch_Pattern = re.compile(r'^[A-Za-z0-9_./-]+$')

# How long the page waits for a host to check the address before it is served, in seconds.
_Host_Check_Timeout = 20
_Host_Check_Interval = 0.25

# What the page's button does first, decided here so the page comes out that way and does not get there in the browser.
_Mode_Connect = 'connect'
_Mode_Allow   = 'allow'
_Mode_Switch  = 'switch'
_Mode_Pull    = 'pull'

# ################################################################################################################################
# ################################################################################################################################

def _get_param(query:'QueryDict', name:'str') -> 'str':

    value = query.get(name, '')

    out = str(value).strip()
    return out

# ################################################################################################################################

def _set_local_dir() -> 'None':
    """ Points the link directory at a directory under the dashboard's base directory, with the dashboard's own deploy key in it.
    """
    # config_dir is set at startup, after this module is imported.
    from zato.admin import settings as admin_settings

    path = os.path.join(admin_settings.config_dir, Env_Repo.Local_Dir_Name)
    set_local_dir(path)

    if not is_host_mode():
        ensure_key()

# ################################################################################################################################
# ################################################################################################################################

class EnvRepoView(SettingsBaseView):

    def __init__(self) -> 'None':
        super().__init__(env_repo_page_config, updater, 'zato/env-repo/index.html')

# ################################################################################################################################

    def get_index_context(self) -> 'anydict':

        _set_local_dir()

        current = read_current() or {}
        current_repo = parse_repo_name(current.get('url', ''))

        context = super().get_index_context()
        context['public_key'] = read_public_key()
        context['new_repo_url'] = get_new_repo_url()
        context['new_repo_name'] = Env_Repo.New_Repo_Name
        context['current_branch'] = current.get('branch', '')

        # The address is shown the way a browser shows it.
        context['current_url'] = current_repo.https_url if current_repo else ''

        # The page opens with the address of the repository that runs now.
        context['address'] = context['current_url']

        return context

# ################################################################################################################################

    def _check_now(self, address:'str') -> 'anydictnone':
        """ Checks the address with GitHub before the page is served, so the page comes out with the branches in it.
        A host does the check itself, and the page waits for its answer for a while.
        """
        repo = parse_repo_name(address)

        if not repo:
            return None

        url = repo.ssh_url

        if not is_host_mode():
            out = handle_request_now(Env_Repo.Action_Check, url, '')
            return out

        started = datetime.now(timezone.utc)
        write_request(Env_Repo.Action_Check, url, '')

        deadline = time.time() + _Host_Check_Timeout

        while time.time() < deadline:
            time.sleep(_Host_Check_Interval)
            status = read_status()

            if not status or status.get('url') != url:
                continue

            if datetime.fromisoformat(status['time']) < started:
                continue

            if status['state'] in (Env_Repo.State_OK, Env_Repo.State_Error):
                return status

        logger.info('Host did not check %s in %s seconds', url, _Host_Check_Timeout)
        return None

# ##############################################################################################################################

    def _add_connection_context(self, context:'anydict') -> 'None':
        """ Adds what the page shows about the address it opens with - the branches, the one chosen, and what the button does.
        """
        status = None
        address = context['address']

        if address:
            status = self._check_now(address)

        branches = (status or {}).get('branches') or []
        is_checked = bool(status) and status['state'] == Env_Repo.State_OK

        # The branch that runs now comes first, then main, then whatever is first.
        selected = ''

        if context['current_branch'] in branches:
            selected = context['current_branch']
        elif Env_Repo.Default_Branch in branches:
            selected = Env_Repo.Default_Branch
        elif branches:
            selected = branches[0]

        if not address:
            mode = _Mode_Connect
        elif not status or not is_checked:
            mode = _Mode_Allow if status else _Mode_Connect
        elif not is_host_mode():
            mode = _Mode_Pull
        elif address == context['current_url'] and selected == context['current_branch']:
            mode = _Mode_Pull
        else:
            mode = _Mode_Switch

        context['mode']            = mode
        context['is_host']         = is_host_mode()
        context['is_checked']      = is_checked
        context['branches']        = branches
        context['selected_branch'] = selected
        context['initial_status']  = dumps(status) if status else ''

# ##############################################################################################################################

    @method_allowed('GET')
    def index(self, req:'HttpRequest') -> 'HttpResponse':

        context = self.get_index_context()
        self._add_connection_context(context)

        return TemplateResponse(req, self.template_name, context)

# ################################################################################################################################

    @method_allowed('GET')
    def get_status(self, req:'HttpRequest') -> 'HttpResponse':

        _set_local_dir()

        data = {
            'status':  read_status(),
            'current': read_current(),
        }

        return json_response(data)

# ################################################################################################################################

    def _handle_request(self, req:'HttpRequest', action:'str') -> 'HttpResponse':
        """ Writes the request for the host if there is one, otherwise handles it in this process.
        """
        _set_local_dir()

        repo = parse_repo_name(_get_param(req.POST, 'url'))
        branch = _get_param(req.POST, 'branch')

        if not repo:
            return json_response({'error': 'Repository address must look like https://github.com/owner/name'}, success=False)

        if action in (Env_Repo.Action_Switch, Env_Repo.Action_Pull) and not _Branch_Pattern.match(branch):
            return json_response({'error': 'Branch name is not valid'}, success=False)

        url = repo.ssh_url

        try:
            if is_host_mode():
                write_request(action, url, branch)
            else:
                handle_request_locally(action, url, branch, getattr(req, 'zato').client)
        except OSError as exception:
            logger.warning('Request not written to %s: %s', get_link_dir(), exception)
            return json_response({'error': f'Request could not be written: {exception}'}, success=False)

        data = {
            'full_name': repo.full_name,
            'url':       url,
            'https_url': repo.https_url,
        }

        return json_response(data)

# ################################################################################################################################

    @method_allowed('POST')
    def check(self, req:'HttpRequest') -> 'HttpResponse':
        return self._handle_request(req, Env_Repo.Action_Check)

# ################################################################################################################################

    @method_allowed('POST')
    def switch(self, req:'HttpRequest') -> 'HttpResponse':
        return self._handle_request(req, Env_Repo.Action_Switch)

# ################################################################################################################################

    def _handle_current(self, req:'HttpRequest', action:'str', is_current_needed:'bool'=True) -> 'HttpResponse':
        """ Writes a request about the repository the environment runs now, or about the one in the page if none does
        and the action does not need one.
        """
        _set_local_dir()

        current = read_current() or {}
        url     = current.get('url', '')
        branch  = current.get('branch', '')

        if not url:
            if is_current_needed:
                return json_response({'error': 'No repository is connected'}, success=False)

            repo = parse_repo_name(_get_param(req.POST, 'url'))
            url  = repo.ssh_url if repo else ''

        try:
            if is_host_mode():
                write_request(action, url, branch)
            else:
                handle_request_locally(action, url, branch, getattr(req, 'zato').client)
        except OSError as exception:
            logger.warning('Request not written to %s: %s', get_link_dir(), exception)
            return json_response({'error': f'Request could not be written: {exception}'}, success=False)

        return json_response({'url': url})

# ################################################################################################################################

    @method_allowed('POST')
    def disconnect(self, req:'HttpRequest') -> 'HttpResponse':
        """ Disconnects from the repository entirely, a host that ran a repository goes back to the public blueprint.
        """
        return self._handle_current(req, Env_Repo.Action_Disconnect, is_current_needed=False)

# ################################################################################################################################

    @method_allowed('POST')
    def pull(self, req:'HttpRequest') -> 'HttpResponse':
        """ Brings the checkout of the repository and branch in the page up to date, without a restart.
        """
        return self._handle_request(req, Env_Repo.Action_Pull)

# ################################################################################################################################
# ################################################################################################################################

env_repo_view = EnvRepoView()

# ################################################################################################################################
# ################################################################################################################################
