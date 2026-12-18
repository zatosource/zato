# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The statements that set a durability setting of a database, and the words in the name of an environment variable
# that may change when or how a write becomes durable.

# stdlib
import re

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # A statement that sets one of the settings of durability, whatever its value
    Setting_Patterns = (
        re.compile(r'\bpragma\s+(?:\w+\.)?(?:synchronous|journal_mode)\s*=', re.IGNORECASE),
        re.compile(r'\bpragma_update\s*\([^;]*?[\'"](?:synchronous|journal_mode)[\'"]', re.IGNORECASE),
        re.compile(r'\bsynchronous_commit\s*(?:=|\bto\b)', re.IGNORECASE),
    )

    # The words in the name of an environment variable that may change when or how a write becomes durable
    Environment_Variable_Keywords = ('Flush', 'Buffer', 'Async', 'Batch', 'Delay', 'Synchronous', 'Durab')

# ################################################################################################################################
# ################################################################################################################################

def has_durability_keyword(name:'str') -> 'bool':
    """ Returns whether the name of an environment variable contains one of the words of durability.
    """
    lower_name = name.lower()

    for keyword in ModuleCtx.Environment_Variable_Keywords:
        if keyword.lower() in lower_name:
            out = True
            break
    else:
        out = False

    return out

# ################################################################################################################################
# ################################################################################################################################
