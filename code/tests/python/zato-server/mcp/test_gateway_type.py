# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from unittest import TestCase

# Zato
from zato.common.api import GENERIC as COMMON_GENERIC
from zato.common.typing_ import cast_
from zato.server.service.internal.generic import connection as conn_module
from zato.common.util.gateway import on_mcp_gateway_create_edit

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.ext.bunch import Bunch
    from zato.common.typing_ import any_
    from zato.server.service.internal import AdminService

    AdminService = AdminService
    Bunch = Bunch

# ################################################################################################################################
# ################################################################################################################################

class HookRegistration(TestCase):
    """ Tests that the MCP create/edit hook is registered.
    """

# ################################################################################################################################

    def test_hook_registered_for_gateway_mcp(self) -> 'None':
        """ Verifies that the hook dict contains the MCP gateway type.
        """

        # The hook dict must contain our type ..
        hook = conn_module.hook
        mcp_type = COMMON_GENERIC.CONNECTION.TYPE.GATEWAY_MCP

        # .. and it must point to the correct function.
        self.assertIn(mcp_type, hook)
        self.assertIs(hook[mcp_type], on_mcp_gateway_create_edit)

# ################################################################################################################################

    def test_instance_hook_exists(self) -> 'None':
        """ Verifies that the instance_hook function exists and is callable.
        """

        # The module must define instance_hook for delete support.
        self.assertTrue(hasattr(conn_module, 'instance_hook'))
        self.assertTrue(callable(conn_module.instance_hook))

# ################################################################################################################################
# ################################################################################################################################

class InstanceHookDispatch(TestCase):
    """ Tests that instance_hook only calls on_mcp_gateway_delete for MCP types.
    """

# ################################################################################################################################

    def test_instance_hook_skips_non_mcp(self) -> 'None':
        """ Verifies that instance_hook does not call delete for non-MCP types.
        """

        # Track whether on_mcp_gateway_delete was called ..
        calls = []
        original = conn_module.on_mcp_gateway_delete

        def _mock_delete(service:'any_', session:'any_', gateway_name:'str') -> 'None':
            calls.append((service, session, gateway_name))

        conn_module.on_mcp_gateway_delete = cast_('any_', _mock_delete)

        class _MockInstance:
            type_ = 'channel-kafka'
            name = 'test'

        class _MockAttrs:
            _meta_session = None

        service = cast_('AdminService', None)
        hook_input = cast_('Bunch', {})

        try:
            conn_module.instance_hook(service, hook_input, _MockInstance(), _MockAttrs())
        finally:
            conn_module.on_mcp_gateway_delete = original

        # .. must not have been called for non-MCP types.
        self.assertEqual(len(calls), 0)

# ################################################################################################################################

    def test_instance_hook_calls_delete_for_mcp(self) -> 'None':
        """ Verifies that instance_hook calls delete for MCP gateway types.
        """

        # Track whether on_mcp_gateway_delete was called ..
        calls = []

        class _MockInstance:
            type_ = COMMON_GENERIC.CONNECTION.TYPE.GATEWAY_MCP
            name = 'my-mcp'

        class _MockAttrs:
            _meta_session = 'fake-session'

        # .. patch the delete function temporarily ..
        original = conn_module.on_mcp_gateway_delete

        def _mock_delete(service:'any_', session:'any_', gateway_name:'str') -> 'None':
            calls.append((service, session, gateway_name))

        conn_module.on_mcp_gateway_delete = cast_('any_', _mock_delete)

        service = cast_('AdminService', None)
        hook_input = cast_('Bunch', {})

        try:
            conn_module.instance_hook(service, hook_input, _MockInstance(), _MockAttrs())
        finally:
            conn_module.on_mcp_gateway_delete = original

        # .. verify the call was made with the correct arguments.
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], (None, 'fake-session', 'my-mcp'))

# ################################################################################################################################
# ################################################################################################################################
