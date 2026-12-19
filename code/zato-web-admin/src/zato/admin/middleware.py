# -*- coding: utf-8 -*-

"""
Copyright (C) 2022, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
from http import HTTPStatus
from logging import getLogger

# Bunch
from zato.common.ext.bunch import Bunch

# Django
from django.urls import resolve

# Zato
from zato.admin.settings import ADMIN_INVOKE_NAME, ADMIN_INVOKE_PASSWORD, SASession
from zato.admin.web.forms import SearchForm
from zato.admin.web.util import get_user_profile
from zato.client import ZatoClient
from zato.common.const import ServiceConst
from zato.common.config_db import get_default_env_file_path, refresh_env_from_file
from zato.common.json_internal import loads
from zato.common.util.api import asbool
from zato.common.version import get_version

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, callable_

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# Zato version
version = get_version()

# ################################################################################################################################
# ################################################################################################################################

# Code below is taken from http://djangosnippets.org/snippets/136/
# Slightly modified for Zato's purposes.

###
# Copyright (c) 2006-2007, Jared Kuolt
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
#     * Redistributions of source code must retain the above copyright notice,
#       this list of conditions and the following disclaimer.
#     * Redistributions in binary form must reproduce the above copyright
#       notice, this list of conditions and the following disclaimer in the
#       documentation and/or other materials provided with the distribution.
#     * Neither the name of the SuperJared.com nor the names of its
#       contributors may be used to endorse or promote products derived from
#       this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
# LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
# CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
# SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
# INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
# CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
# ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
# POSSIBILITY OF SUCH DAMAGE.
###

# ################################################################################################################################
# ################################################################################################################################

class HeadersEnrichedException(Exception):
    headers: 'any_'
    status_code: 'int'

# ################################################################################################################################
# ################################################################################################################################

class Client(ZatoClient):
    def __init__(self, req:'any_', *args:'any_', **kwargs:'any_') -> 'None':
        self.forwarded_for = req.META.get('HTTP_X_FORWARDED_FOR') or req.META.get('REMOTE_ADDR')

        # The person signed in to the Dashboard, so config audit can record who changed what
        if req.user.is_authenticated:
            self.zato_user = req.user.username
        else:
            self.zato_user = ''

        super(Client, self).__init__(*args, **kwargs)

# ################################################################################################################################

    def invoke(self, name:'str', *args:'any_', **kwargs:'any_') -> 'any_':
        headers = kwargs.pop('headers', {})
        headers['X-Zato-Forwarded-For'] = self.forwarded_for
        headers['X-Zato-User'] = self.zato_user

        kwargs_keys = list(kwargs.keys())
        logger.info('WebAdmin Client.invoke service=%s, kwargs_keys=%r', name, kwargs_keys)

        response = super(Client, self).invoke(name, *args, headers=headers, **kwargs)

        data_type = type(response.data).__name__
        logger.info('WebAdmin Client.invoke response ok=%s, status=%s, data_type=%s',
            response.ok, response.inner.status_code, data_type)

        if response.inner.status_code != HTTPStatus.OK:

            json_data = loads(response.inner.text)
            cid = json_data.get('cid')
            err_details = json_data.get('details')
            full_details = 'CID: {}, nDetails: {}'.format(cid, err_details)

            if not err_details:
                err_details = json_data

            if kwargs.get('needs_exception', True):
                logger.warning(full_details)
                msg = err_details[0] if isinstance(err_details, list) else err_details

                exc = HeadersEnrichedException(msg)
                exc.headers = response.inner.headers
                exc.status_code = response.inner.status_code
                raise exc

            else:
                logger.warning(err_details)
        return response

# ################################################################################################################################

    def invoke_async(self, *args:'any_', **kwargs:'any_') -> 'any_':
        headers = kwargs.pop('headers', {})
        headers['X-Zato-Forwarded-For'] = self.forwarded_for
        headers['X-Zato-User'] = self.zato_user
        response = super(Client, self).invoke_async(*args, headers=headers, **kwargs)
        return response

# ################################################################################################################################
# ################################################################################################################################

_Auth_Paths = {'/accounts/login/', '/logout/', '/zato/session-keepalive/'}

class ZatoMiddleware:

    def __init__(self, get_response:'callable_') -> 'None':
        self.get_response = get_response

    def __call__(self, req:'any_') -> 'any_':
        self.process_request(req)
        try:
            response = self.get_response(req)
            response.headers['Server'] = 'Apache'
            if req.user.is_authenticated:
                response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0'
                response.headers['Pragma'] = 'no-cache'
                response.headers['Expires'] = '0'
            return response
        finally:
            req.zato.odb.close()

    def process_request(self, req:'any_') -> 'None':

        # A Config DB save may have been made by another process - re-apply the env file
        # this process reads its audit log database configuration from when it changed.
        self._refresh_env_file()

        # Makes each Django view have an access to the 'zato.odb' attribute of the request object,
        # which is an SQLAlchemy session of the configuration database defined in app's settings.py
        req.zato = Bunch()
        req.zato.odb = SASession()
        req.zato.args = Bunch() # Arguments read from URL

        # Auth-related paths do not need the invoke client
        if req.path in _Auth_Paths:
            return

        # Whether this request to web-admin was served over TLS
        req.zato.is_tls = req.META.get('HTTP_X_FORWARDED_PROTO', '').lower() == 'https'

        try:
            resolved_kwargs = resolve(req.path).kwargs
            req.zato.id = resolved_kwargs.get('id')

            if url := os.environ.get('Zato_Server_Address'):
                pass
            else:
                url = 'http://127.0.0.1:17010'

            auth = (ADMIN_INVOKE_NAME, ADMIN_INVOKE_PASSWORD)
            req.zato.client = Client(req, url, ServiceConst.API_Invoke_Url_Path, auth, to_bunch=True)

            req.zato.search_form = SearchForm(req.GET)

            if not req.user.is_anonymous:
                needs_logging = not req.get_full_path().endswith(('.js', '.css', '.png'))
                req.zato.user_profile = get_user_profile(req.user, needs_logging)
            else:
                req.zato.user_profile = None
        except Exception:
            req.zato.odb.rollback()
            raise

# ################################################################################################################################

    def _refresh_env_file(self):

        # The same well-known location the dashboard's startup loads on its own -
        # config_dir is a lowercase setting, which Django's settings proxy does not expose,
        # so it is read from the settings module directly.
        from zato.admin import settings as admin_settings

        repo_location = os.path.join(admin_settings.config_dir, 'config', 'repo')
        env_path = get_default_env_file_path(repo_location)
        _ = refresh_env_from_file(env_path)

# ################################################################################################################################

    def process_response(self, req:'any_', resp:'any_') -> 'any_':
        if getattr(req, 'zato', None):
            req.zato.odb.close()

        return resp

# ################################################################################################################################

    def process_template_response(self, req:'any_', resp:'any_') -> 'any_':
        if resp.context_data:
            resp.context_data['zato_version'] = version
        else:
            context_data:'anydict' = {'zato_version':version}
            resp.context_data = context_data

        resp.context_data['security_posture_enabled'] = asbool(os.environ.get('Zato_Security_Posture_Enabled', 'false'))
        if req.path not in _Auth_Paths:

            # Anonymous users have no profile and therefore no marker
            user_profile = req.zato.user_profile

            if user_profile is not None:
                marker = user_profile.environment_color_markers.first()
                if marker is not None:
                    resp.context_data['environment_color'] = marker.color

        resp.render()

        return resp

# ################################################################################################################################
# ################################################################################################################################
