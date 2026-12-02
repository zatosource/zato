# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from unittest import TestCase

# Zato
import zato.server.base.config_manager as config_manager_module
import zato.server.base.config_manager.generic as config_manager_generic_module
from zato.common.ext.bunch import Bunch
from zato.common.api import GENERIC as COMMON_GENERIC
from zato.common.typing_ import cast_
from zato.server.generic.api.gateway_mcp import GatewayMCPWrapper, GatewayMCPWrapper as Imported

# Zato - test helpers
from connection_stubs import StubConfigManager

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.server.base.parallel import ParallelServer

    ParallelServer = ParallelServer

# ################################################################################################################################
# ################################################################################################################################

def _new_wrapper(config:'Bunch', server:'Bunch') -> 'GatewayMCPWrapper':
    """ Builds a GatewayMCPWrapper on a Bunch that stands in for the server.
    """
    parallel_server = cast_('ParallelServer', server)

    out = GatewayMCPWrapper(config, parallel_server)
    return out

# ################################################################################################################################
# ################################################################################################################################

class GatewayMCPConstant(TestCase):
    """ Tests that the GATEWAY_MCP constant is correctly defined.
    """

# ################################################################################################################################

    def test_constant_value(self) -> 'None':
        """ Verifies that the GATEWAY_MCP constant has the expected string value.
        """

        self.assertEqual(COMMON_GENERIC.CONNECTION.TYPE.GATEWAY_MCP, 'gateway-mcp')

# ################################################################################################################################

    def test_constant_is_string(self) -> 'None':
        """ Verifies that the GATEWAY_MCP constant is a string type.
        """

        self.assertIsInstance(COMMON_GENERIC.CONNECTION.TYPE.GATEWAY_MCP, str)

# ################################################################################################################################
# ################################################################################################################################

class GatewayMCPWrapperInit(TestCase):
    """ Tests that the GatewayMCPWrapper can be instantiated and has the expected interface.
    """

# ################################################################################################################################

    def test_wrapper_stores_config_and_server(self) -> 'None':
        """ Verifies that the wrapper stores config and server references.
        """

        config = Bunch(name='test-mcp-gateway')
        server = Bunch()

        wrapper = _new_wrapper(config, server)

        self.assertIs(wrapper.config, config)
        self.assertIs(wrapper.server, server)

# ################################################################################################################################

    def test_build_wrapper_callable(self) -> 'None':
        """ Verifies that build_wrapper can be called without error.
        """

        service_store = Bunch(services={}, name_to_impl_name={})
        config = Bunch(name='test-mcp-gateway', public_name='test-mcp-gateway')
        server = Bunch(service_store=service_store, repo_location='', config_manager=StubConfigManager())

        wrapper = _new_wrapper(config, server)
        wrapper.build_wrapper()

# ################################################################################################################################

    def test_delete_callable(self) -> 'None':
        """ Verifies that delete can be called without error.
        """

        config = Bunch(name='test-mcp-gateway')
        server = Bunch()

        wrapper = _new_wrapper(config, server)
        wrapper.delete()

# ################################################################################################################################
# ################################################################################################################################

class ConfigManagerGenericConnWiring(TestCase):
    """ Tests that ConfigManager maps include the GATEWAY_MCP type.
    """

# ################################################################################################################################

    def test_generic_conn_api_has_mcp(self) -> 'None':
        """ Verifies that the config manager source references GATEWAY_MCP.
        """

        source = config_manager_module.__file__

        with open(source) as source_file:
            content = source_file.read()

        self.assertIn('GATEWAY_MCP', content)
        self.assertIn('self.gateway_mcp', content)

# ################################################################################################################################

    def test_wrapper_location_has_mcp(self) -> 'None':
        """ Verifies that the generic connection source names the module and the class of the MCP gateway wrapper.
        """

        source = config_manager_generic_module.__file__

        with open(source) as source_file:
            content = source_file.read()

        self.assertIn('zato.server.generic.api.gateway_mcp', content)
        self.assertIn('GatewayMCPWrapper', content)

# ################################################################################################################################

    def test_wrapper_import(self) -> 'None':
        """ Verifies that the wrapper import resolves to the same class.
        """

        self.assertIs(Imported, GatewayMCPWrapper)

# ################################################################################################################################
# ################################################################################################################################
