# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from http.client import OK
from json import dumps, loads

# Zato
from zato.common.crypto.api import CryptoManager
from zato.common.test.playwright_pubsub import create_basic_auth

from api_portal_lib import portal_login, edit_channel_by_name, relay_invoke, spec_paths, wait_for_spec, \
    Admin_Username, Path_Prestarted, Path_Typed, Service_Typed, Typed_Expected_Response, Typed_Request

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from playwright.sync_api import Page
    from zato.common.typing_ import anydict

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

_Test_Name_Prefix = 'test.openapi.adminview.' + CryptoManager.generate_hex_string(32) + '.'

# ################################################################################################################################
# ################################################################################################################################

class TestAPIPortalAdminView:
    """ Verifies that the admin account sees every active endpoint regardless of security
    assignments and that the admin can invoke any of them through the relay.
    """

# ################################################################################################################################

    def test_admin_sees_all_active_endpoints(self, logged_in_page:'Page', zato_dashboard:'anydict') -> 'None':
        """ Signs in to the portal as admin and asserts the document and the relay
        cover both a secured and an open endpoint.
        """
        page = logged_in_page
        base_url = zato_dashboard['dashboard_url']
        portal_url = zato_dashboard['portal_url']
        password = zato_dashboard['password']

        # Activate the typed channel and secure it with a definition other than the admin's ..
        definition = create_basic_auth(page, base_url, _Test_Name_Prefix, 'typed')

        _ = edit_channel_by_name(page, base_url, Service_Typed, {
            'is_active': True,
            'security': f'Basic Auth/{definition["name"]}',
        })

        # .. sign in to the portal with the environment's admin credentials ..
        portal_login(page, portal_url, Admin_Username, password)

        # .. the admin document contains every active endpoint - the secured typed one
        # and the open prestarted one alike ..
        def has_all_active_paths(spec:'anydict') -> 'bool':
            out = {Path_Typed, Path_Prestarted} <= spec_paths(spec)
            return out

        _ = wait_for_spec(page, portal_url, has_all_active_paths)

        # .. a try-it invocation of the open endpoint returns its response ..
        response = relay_invoke(page, portal_url, 'POST', Path_Prestarted, '{}')
        assert response.status == OK, f'Expected OK from the ping relay, got {response.status}: {response.text()}'

        data = loads(response.text())
        assert data == {'ping': 'pong'}, f'Unexpected ping response: {data}'

        # .. and the admin invokes the secured endpoint too, with no channel-specific credentials.
        body = dumps(Typed_Request)
        response = relay_invoke(page, portal_url, 'POST', Path_Typed, body)
        assert response.status == OK, f'Expected OK from the typed relay, got {response.status}: {response.text()}'

        data = loads(response.text())
        assert data == Typed_Expected_Response, f'Unexpected typed response: {data}'

# ################################################################################################################################
# ################################################################################################################################
