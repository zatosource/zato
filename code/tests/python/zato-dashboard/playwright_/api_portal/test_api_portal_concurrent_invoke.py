# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from http.client import OK
from json import dumps

# Zato
from api_portal_lib import get_csrf_token, portal_login, spec_paths, wait_for_spec, Admin_Username, Content_Type_Header, \
    Content_Type_JSON, CSRF_Token_Header, Path_Slow, Portal_Path, Relay_Base_Path, Relay_Method

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from playwright.sync_api import Page
    from zato.common.typing_ import any_, anydict, intlist

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The kinds of resources whose responses are checked
    Resource_Types = ('script', 'stylesheet')

    # How long to wait for the slow invocation to complete, in milliseconds
    Slow_Timeout_MS = 30_000

    # Starts the relayed invocation without waiting for it and records its outcome in the page
    Start_Slow_Invoke = """
        (request) => {
            window.zatoSlowInvoke = {isDone: false, status: null};
            fetch(request.url, {
                method: request.method,
                headers: request.headers,
                body: request.body,
                credentials: 'same-origin'
            }).then((response) => {
                window.zatoSlowInvoke.status = response.status;
                window.zatoSlowInvoke.isDone = true;
            });
        }
    """

    Is_Slow_Invoke_Done = 'window.zatoSlowInvoke.isDone'
    Slow_Invoke_Status  = 'window.zatoSlowInvoke.status'

# ################################################################################################################################
# ################################################################################################################################

class TestAPIPortalConcurrentInvoke:
    """ Verifies that the portal serves its pages while an invocation through its relay waits for a service.
    """

# ################################################################################################################################

    def test_pages_load_during_invoke(
        self, logged_in_page:'Page', playwright_browser:'any_', zato_dashboard:'anydict') -> 'None':
        """ Starts a relayed invocation of a service that replies after a delay and loads the portal
        in a second page, which completes before the invocation does.
        """
        page = logged_in_page
        portal_url = zato_dashboard['portal_url']
        password = zato_dashboard['password']

        # The admin signs in to the portal and sees the slow endpoint ..
        portal_login(page, portal_url, Admin_Username, password)

        def has_slow_path(spec:'anydict') -> 'bool':
            out = Path_Slow in spec_paths(spec)
            return out

        _ = wait_for_spec(page, portal_url, has_slow_path)

        # .. the second page uses a context of its own, so its scripts and style sheets are not served
        # from the cache of the first one, and the session of the first one is copied into it ..
        second_context = playwright_browser.new_context()
        second_context.add_cookies(page.context.cookies())
        second_page = second_context.new_page()

        resource_statuses:'intlist' = []

        def on_response(response:'any_') -> 'None':
            if response.request.resource_type in ModuleCtx.Resource_Types:
                resource_statuses.append(response.status)

        second_page.on('response', on_response)

        envelope = {'method': 'POST', 'path': Path_Slow, 'query': '', 'headers': {}, 'body': None}

        slow_request = {
            'url': f'{portal_url}{Relay_Base_Path}',
            'method': Relay_Method,
            'headers': {
                Content_Type_Header: Content_Type_JSON,
                CSRF_Token_Header: get_csrf_token(page, portal_url),
            },
            'body': dumps(envelope),
        }

        try:
            # .. the invocation is started in the first page ..
            _ = page.evaluate(ModuleCtx.Start_Slow_Invoke, slow_request)

            # .. the portal loads completely in the second page ..
            _ = second_page.goto(f'{portal_url}{Portal_Path}', wait_until='load')

            # .. while the invocation is still waiting for the service ..
            is_slow_done_after_load = page.evaluate(ModuleCtx.Is_Slow_Invoke_Done)

            # .. and the invocation completes afterwards.
            _ = page.wait_for_function(ModuleCtx.Is_Slow_Invoke_Done, timeout=ModuleCtx.Slow_Timeout_MS)
            slow_status = page.evaluate(ModuleCtx.Slow_Invoke_Status)

        finally:
            second_page.close()
            second_context.close()

        assert not is_slow_done_after_load, 'The invocation completed before the second page loaded'
        assert slow_status == OK, f'Unexpected status of the invocation: {slow_status}'

        assert len(resource_statuses) > 0, 'The portal loaded no scripts or style sheets'

        for status in resource_statuses:
            assert status == OK, f'Unexpected status of a script or style sheet: {resource_statuses}'

# ################################################################################################################################
# ################################################################################################################################
