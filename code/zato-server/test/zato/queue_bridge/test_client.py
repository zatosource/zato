# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
from unittest import main, TestCase
from unittest.mock import patch

# Zato
from zato.server.queue_bridge.client import ModuleCtx, QueueBridgeClient, QueueBridgeNotConfigured

# ################################################################################################################################
# ################################################################################################################################

class QueueBridgeClientConfigTestCase(TestCase):

    def test_missing_port_variable_names_the_variable(self) -> 'None':

        environ = dict(os.environ)
        _ = environ.pop(ModuleCtx.Port_Variable, None)

        with patch.dict(os.environ, environ, clear=True):
            with patch('zato.server.queue_bridge.client.Redis') as redis_class:
                with self.assertRaises(QueueBridgeNotConfigured) as ctx:
                    _ = QueueBridgeClient()

        # The message names the variable and the client did not connect to Redis
        self.assertIn(f'`{ModuleCtx.Port_Variable}` is not set', str(ctx.exception))
        redis_class.assert_not_called()

# ################################################################################################################################

    def test_empty_port_variable_names_the_variable(self) -> 'None':

        with patch.dict(os.environ, {ModuleCtx.Port_Variable: ''}):
            with patch('zato.server.queue_bridge.client.Redis') as redis_class:
                with self.assertRaises(QueueBridgeNotConfigured) as ctx:
                    _ = QueueBridgeClient()

        self.assertIn(f'`{ModuleCtx.Port_Variable}` is not set', str(ctx.exception))
        redis_class.assert_not_called()

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = main()

# ################################################################################################################################
# ################################################################################################################################
