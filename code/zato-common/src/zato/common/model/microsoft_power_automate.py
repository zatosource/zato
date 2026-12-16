# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# ################################################################################################################################
# ################################################################################################################################

class MicrosoftPowerAutomateConfigObject:
    def __init__(self):
        self._config_attrs = []
        self.id: 'int' = -1
        self.name: 'str' = ''
        self.is_active: 'bool' = True
        self.address: 'str' = ''
        self.tenant_id: 'str' = ''
        self.client_id: 'str' = ''
        self.client_secret: 'str' = ''
        self.environment_id: 'str' = ''

# ################################################################################################################################
# ################################################################################################################################
