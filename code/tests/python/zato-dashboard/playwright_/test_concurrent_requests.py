# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from http.client import OK

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from playwright.sync_api import Page
    from zato.common.typing_ import any_, anydict, intlist

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The endpoint that waits 3.3 seconds before it responds
    Slow_Path = '/zato/monitoring/dashboard/try/'

    # The page loaded while the slow request is in progress
    Page_Path = '/zato/'

    # The kinds of resources whose responses are checked
    Resource_Types = ('script', 'stylesheet')

    # How long to wait for the slow request to complete, in milliseconds
    Slow_Timeout_MS = 30_000

    # Starts the slow request without waiting for it and records its outcome in the page
    Start_Slow_Request = """
        (url) => {
            window.zatoSlowRequest = {isDone: false, status: null};
            fetch(url, {method: 'POST', credentials: 'same-origin'}).then((response) => {
                window.zatoSlowRequest.status = response.status;
                window.zatoSlowRequest.isDone = true;
            });
        }
    """

    Is_Slow_Request_Done  = 'window.zatoSlowRequest.isDone'
    Slow_Request_Status   = 'window.zatoSlowRequest.status'

# ################################################################################################################################
# ################################################################################################################################

def test_page_loads_while_slow_request_in_progress(
    logged_in_page:'Page', playwright_browser:'any_', zato_dashboard:'anydict') -> 'None':
    """ While a request that takes 3.3 seconds is in progress in one page, a second page loads completely,
    with all its scripts and style sheets, before that request completes.
    """
    dashboard_url = zato_dashboard['dashboard_url']

    # The second page uses a context of its own, so its scripts and style sheets are not served
    # from the cache of the first one, and the session of the first one is copied into it ..
    second_context = playwright_browser.new_context()
    second_context.add_cookies(logged_in_page.context.cookies())
    second_page = second_context.new_page()

    resource_statuses:'intlist' = []

    def on_response(response:'any_') -> 'None':
        if response.request.resource_type in ModuleCtx.Resource_Types:
            resource_statuses.append(response.status)

    second_page.on('response', on_response)

    try:
        # .. the slow request is started in the first page ..
        _ = logged_in_page.evaluate(ModuleCtx.Start_Slow_Request, f'{dashboard_url}{ModuleCtx.Slow_Path}')

        # .. the second page loads completely ..
        _ = second_page.goto(f'{dashboard_url}{ModuleCtx.Page_Path}', wait_until='load')

        # .. while the slow request is still in progress ..
        is_slow_done_after_load = logged_in_page.evaluate(ModuleCtx.Is_Slow_Request_Done)

        # .. and the slow request completes afterwards.
        _ = logged_in_page.wait_for_function(ModuleCtx.Is_Slow_Request_Done, timeout=ModuleCtx.Slow_Timeout_MS)
        slow_status = logged_in_page.evaluate(ModuleCtx.Slow_Request_Status)

    finally:
        second_page.close()
        second_context.close()

    assert not is_slow_done_after_load, 'The slow request completed before the second page loaded'
    assert slow_status == OK, f'Unexpected status of the slow request: {slow_status}'

    assert len(resource_statuses) > 0, 'The second page loaded no scripts or style sheets'

    for status in resource_statuses:
        assert status == OK, f'Unexpected status of a script or style sheet: {resource_statuses}'

# ################################################################################################################################
# ################################################################################################################################
