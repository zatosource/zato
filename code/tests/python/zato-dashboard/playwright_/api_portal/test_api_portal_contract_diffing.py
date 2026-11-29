# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
import os

# pytest
import pytest

from api_portal_lib import portal_login, edit_channel_by_name, read_fixture_services_source, \
    redeploy_fixture_services, snapshot_log_offsets, spec_paths, wait_for_log_line, wait_for_spec, \
    Admin_Username, Path_Diffing, Service_Diffing

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from playwright.sync_api import Page
    from zato.common.typing_ import anydict

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# The lines the new version of the module no longer carries - one output field is gone
_Removed_Field_Line      = '    total_value:   int\n'
_Removed_Assignment_Line = '        out.total_value = 10_000\n'

# The output field that the new version removes and the schema of the output that carries it
_Removed_Field   = 'total_value'
_Contract_Schema = 'ContractResponse'

# The exact warning the rebuild after the deployment must produce
_Expected_Change = 'OpenAPI breaking change: response field removed: total_value in POST ' + Path_Diffing

# ################################################################################################################################
# ################################################################################################################################

class TestAPIPortalContractDiffing:
    """ Verifies that redeploying a service whose output lost a field makes the server
    report the breaking change against the previous document.
    """

# ################################################################################################################################

    @pytest.mark.expect_log_errors('OpenAPI breaking change:')
    def test_contract_diffing(self, logged_in_page:'Page', zato_dashboard:'anydict') -> 'None':
        """ Activates the diffing endpoint, hot-deploys a version with one output field removed
        and asserts the breaking-change warning in the server log.
        """
        page = logged_in_page
        base_url = zato_dashboard['dashboard_url']
        portal_url = zato_dashboard['portal_url']
        server_dir = zato_dashboard['server_dir']
        password = zato_dashboard['password']

        # Activate the diffing channel so its endpoint enters the document ..
        _ = edit_channel_by_name(page, base_url, Service_Diffing, {
            'is_active': True,
        })

        # .. sign in as admin and wait until the endpoint shows up, which confirms the servers
        # rebuilt their documents and now hold the pre-change contract to compare against ..
        portal_login(page, portal_url, Admin_Username, password)

        def has_diffing_path(spec:'anydict') -> 'bool':
            out = Path_Diffing in spec_paths(spec)
            return out

        _ = wait_for_spec(page, portal_url, has_diffing_path)

        # .. build the new version of the module, with one output field removed ..
        source = read_fixture_services_source()

        assert _Removed_Field_Line in source, 'Expected the field line in the fixture source'
        assert _Removed_Assignment_Line in source, 'Expected the assignment line in the fixture source'

        source = source.replace(_Removed_Field_Line, '')
        source = source.replace(_Removed_Assignment_Line, '')

        # .. record the current log state and hot-deploy the new version ..
        logs_dir = os.path.join(server_dir, 'logs')
        offsets = snapshot_log_offsets(logs_dir)

        try:
            redeploy_fixture_services(server_dir, source)

            # .. the rebuild after the deployment reports the removed field as a warning ..
            line = wait_for_log_line(logs_dir, offsets, _Expected_Change)
            assert ' - WARNING - ' in line, f'Expected a WARNING line, got: {line}'

        # .. and the original module is deployed again, so that the services match their fixture for the other tests.
        finally:

            def has_removed_field(spec:'anydict') -> 'bool':
                properties = spec['components']['schemas'][_Contract_Schema]['properties']
                out = _Removed_Field in properties
                return out

            redeploy_fixture_services(server_dir, read_fixture_services_source())
            _ = wait_for_spec(page, portal_url, has_removed_field)

# ################################################################################################################################
# ################################################################################################################################
