# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from http.client import FOUND

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, strlist

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The cookies that the sign-in response sets, each in a Set-Cookie header of its own
    Session_Cookie = 'sessionid'
    CSRF_Cookie    = 'csrftoken'

    # The sign-in page and the form submitted after sign-in
    Login_Path         = '/accounts/login/'
    Landing_Path       = '/zato/'
    Settings_Path      = '/account/settings/basic/'
    Settings_Save_Path = '/account/settings/basic/save/'

    Username = 'admin'

    Set_Cookie_Header = 'set-cookie'
    Post_Method       = 'POST'

# ################################################################################################################################
# ################################################################################################################################

def _is_sign_in_response(response:'any_') -> 'bool':
    out = response.request.method == ModuleCtx.Post_Method and ModuleCtx.Login_Path in response.url
    return out

# ################################################################################################################################

def _is_settings_save_response(response:'any_') -> 'bool':
    out = response.request.method == ModuleCtx.Post_Method and response.url.endswith(ModuleCtx.Settings_Save_Path)
    return out

# ################################################################################################################################

def _get_set_cookie_names(response:'any_') -> 'strlist':
    """ Returns the name of the cookie of each Set-Cookie header of a response.
    """
    out:'strlist' = []

    for header in response.headers_array():
        if header['name'].lower() == ModuleCtx.Set_Cookie_Header:
            cookie_name = header['value'].split('=', 1)[0]
            out.append(cookie_name)

    return out

# ################################################################################################################################
# ################################################################################################################################

def test_sign_in_sets_cookies_and_form_is_accepted(zato_dashboard:'anydict', playwright_context:'any_') -> 'None':
    """ The sign-in response sets the session cookie and the CSRF cookie,
    and a form submitted after sign-in passes the CSRF check.
    """
    dashboard_url = zato_dashboard['dashboard_url']
    password = zato_dashboard['password']

    login_url = f'{dashboard_url}{ModuleCtx.Login_Path}?next={ModuleCtx.Landing_Path}'

    playwright_context.clear_cookies()
    page = playwright_context.new_page()

    try:
        # A keepalive request of a tab closed earlier may restore its session and redirect the sign-in page,
        # in which case the cookies are cleared again ..
        _ = page.goto(login_url)

        if page.url != login_url:
            playwright_context.clear_cookies()
            _ = page.goto(login_url)

        # .. the sign-in form is submitted ..
        page.fill('input[name="username"]', ModuleCtx.Username)
        page.fill('input[name="password"]', password)

        with page.expect_response(_is_sign_in_response) as sign_in_info:
            page.click('text=Log in')

        # The headers of a response are read while its page is still open
        sign_in_response = sign_in_info.value
        cookie_names = _get_set_cookie_names(sign_in_response)

        page.wait_for_url(f'{dashboard_url}{ModuleCtx.Landing_Path}')

        # .. and a form with a CSRF token is submitted after sign-in.
        _ = page.goto(f'{dashboard_url}{ModuleCtx.Settings_Path}')

        with page.expect_response(_is_settings_save_response) as save_info:
            page.click('#save_settings')

        save_response = save_info.value
        page.wait_for_url(f'{dashboard_url}{ModuleCtx.Settings_Path}')

    finally:
        page.close()

    assert ModuleCtx.Session_Cookie in cookie_names, f'No session cookie in the sign-in response: {cookie_names}'
    assert ModuleCtx.CSRF_Cookie in cookie_names, f'No CSRF cookie in the sign-in response: {cookie_names}'

    assert save_response.status == FOUND, f'The form was not accepted, status: {save_response.status}'

# ################################################################################################################################
# ################################################################################################################################
