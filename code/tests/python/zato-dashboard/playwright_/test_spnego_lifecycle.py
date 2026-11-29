# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.test.playwright_pubsub import wait_for_row_removed
from zato.common.crypto.api import CryptoManager
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from playwright.sync_api import Page, Response
    from zato.common.typing_ import any_, anydict

# ################################################################################################################################
# ################################################################################################################################

_Page_Url_Pattern = '/zato/security/spnego/'

_Test_Name_Prefix = 'test.spnego.life.' + CryptoManager.generate_hex_string(32) + '.'

_Console_Noise_Patterns = [
    'favicon.ico',
    'ERR_CONNECTION_REFUSED',
    'live-form-updates',
    'Content-Security-Policy',
]

# ################################################################################################################################
# ################################################################################################################################

def _create_definition(page:'Page', suffix:'str') -> 'dict':
    """ Creates a Kerberos (SPNEGO) definition via the UI and returns its details.
    """

    name = _Test_Name_Prefix + suffix
    principal = f'{name}@EXAMPLE.COM'
    keytab_path = f'/opt/hot-deploy/krb5/{name}.keytab'

    # Open the create dialog ..
    page.click('#markup .page_prompt a')
    _ = page.wait_for_selector('#create-div', state='visible')

    # .. fill in the fields ..
    page.fill('#id_name', name)
    page.fill('#id_principal', principal)
    page.fill('#id_keytab_path', keytab_path)

    # .. submit and wait for the dialog to close ..
    page.click('#create-div input[type="submit"]')
    _ = page.wait_for_selector('#create-div', state='hidden', timeout=10000)

    # .. wait for the row to appear.
    row_selector = f'#data-table tbody tr:has(td:text-is("{name}"))'
    _ = page.wait_for_selector(row_selector, state='visible', timeout=5000)

    out = {
        'name': name,
        'principal': principal,
        'keytab_path': keytab_path,
    }

    return out

# ################################################################################################################################

def _get_item_id(page:'Page', name:'str') -> 'str':
    """ Extracts the server-side ID of a row by its name.
    """

    row_selector = f'#data-table tbody tr:has(td:text-is("{name}"))'
    row = cast_('any_', page.query_selector(row_selector))
    id_cell = row.query_selector('td[class*="item_id_"]')
    out = id_cell.inner_text().strip()

    return out

# ################################################################################################################################

def _do_full_crud(page:'Page', base_url:'str', suffix:'str') -> 'None':
    """ Performs a full CRUD cycle: create, edit, delete.
    """

    # Navigate ..
    _ = page.goto(f'{base_url}{_Page_Url_Pattern}')
    _ = page.wait_for_selector('#data-table', state='visible')

    # .. create ..
    defn = _create_definition(page, suffix)

    # .. edit ..
    item_id = _get_item_id(page, defn['name'])
    page.evaluate(f'$.fn.zato.security.spnego.edit("{item_id}")')
    _ = page.wait_for_selector('#edit-div', state='visible', timeout=5000)

    edited_name = defn['name'] + '-edited'
    page.fill('#id_edit-name', '')
    page.fill('#id_edit-name', edited_name)

    page.click('#edit-div input[type="submit"]')
    _ = page.wait_for_selector('#edit-div', state='hidden', timeout=10000)

    # .. delete.
    page.evaluate(f'$.fn.zato.security.spnego.delete_("{item_id}")')
    _ = page.wait_for_selector('#popup_container', state='visible', timeout=5000)
    page.click('#popup_ok')
    wait_for_row_removed(page, item_id)

# ################################################################################################################################
# ################################################################################################################################

class TestSPNEGOLifecycle:
    """ Tests for console errors, HTTP 500s and full CRUD on the Kerberos (SPNEGO) page.
    """

    def test_09_no_console_errors_during_crud(self, logged_in_page:'Page', zato_dashboard:'anydict') -> 'None':
        """ Performs a full CRUD session and asserts no console.error messages appear.
        """

        page = logged_in_page
        base_url = zato_dashboard['dashboard_url']

        # Collect console errors ..
        console_errors = [] # type: list

        def _on_console(msg:'object') -> 'None':
            if cast_('any_', msg).type == 'error':
                console_errors.append(cast_('any_', msg).text)

        page.on('console', _on_console)

        # .. perform the full CRUD cycle ..
        _do_full_crud(page, base_url, 'console-check')

        # .. filter known noise ..
        real_errors = [] # type: list

        for error_text in console_errors:
            is_noise = False
            for noise_pattern in _Console_Noise_Patterns:
                if noise_pattern in error_text:
                    is_noise = True
                    break

            if not is_noise:
                real_errors.append(error_text)

        # .. assert no real errors.
        assert not real_errors, 'Console errors during CRUD:\n' + '\n'.join(real_errors)

# ################################################################################################################################

    def test_10_no_http_500_during_crud(self, logged_in_page:'Page', zato_dashboard:'anydict') -> 'None':
        """ Performs a full CRUD session and asserts no HTTP 500+ responses.
        """

        page = logged_in_page
        base_url = zato_dashboard['dashboard_url']

        # Collect server errors ..
        server_errors = [] # type: list

        def _on_response(response:'Response') -> 'None':
            if response.status >= 500:
                server_errors.append(f'{response.status} {response.url}')

        page.on('response', _on_response)

        # .. perform the full CRUD cycle ..
        _do_full_crud(page, base_url, 'http500-check')

        # .. assert no 500s.
        assert not server_errors, 'HTTP 500+ responses during CRUD:\n' + '\n'.join(server_errors)

# ################################################################################################################################

    def test_11_full_crud_cycle(self, logged_in_page:'Page', zato_dashboard:'anydict') -> 'None':
        """ Create, verify, edit, verify, delete, verify gone.
        """

        page = logged_in_page
        base_url = zato_dashboard['dashboard_url']

        # Navigate ..
        _ = page.goto(f'{base_url}{_Page_Url_Pattern}')
        _ = page.wait_for_selector('#data-table', state='visible')

        # .. create ..
        defn = _create_definition(page, 'crud')

        # .. verify row exists ..
        row = page.query_selector(f'#data-table tbody tr:has(td:text-is("{defn["name"]}"))')
        assert row is not None, f'Row "{defn["name"]}" should exist after create'

        # .. edit the name ..
        item_id = _get_item_id(page, defn['name'])
        page.evaluate(f'$.fn.zato.security.spnego.edit("{item_id}")')
        _ = page.wait_for_selector('#edit-div', state='visible', timeout=5000)

        edited_name = defn['name'] + '-edited'
        page.fill('#id_edit-name', '')
        page.fill('#id_edit-name', edited_name)

        page.click('#edit-div input[type="submit"]')
        _ = page.wait_for_selector('#edit-div', state='hidden', timeout=10000)

        # .. verify old name gone, new name present ..
        old_row = page.query_selector(f'#data-table tbody tr:has(td:text-is("{defn["name"]}"))')
        assert old_row is None, f'Old name "{defn["name"]}" should be gone after edit'

        new_row = page.query_selector(f'#data-table tbody tr:has(td:text-is("{edited_name}"))')
        assert new_row is not None, f'Edited name "{edited_name}" should be present'

        # .. delete ..
        page.evaluate(f'$.fn.zato.security.spnego.delete_("{item_id}")')
        _ = page.wait_for_selector('#popup_container', state='visible', timeout=5000)
        page.click('#popup_ok')
        wait_for_row_removed(page, item_id)

        # .. verify gone.
        row_after_delete = page.query_selector(f'#data-table tbody tr:has(td:text-is("{edited_name}"))')
        assert row_after_delete is None, f'Row "{edited_name}" should be gone after delete'

# ################################################################################################################################
# ################################################################################################################################
