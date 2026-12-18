# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import re

# Zato
from zato.common.test.sql_conformance.durability import has_durability_keyword
from zato.common.test.sql_conformance.linked import get_linked_entries, ModuleCtx as LinkedModuleCtx
from zato.common.test.sql_conformance.sources import get_source_files, ModuleCtx as SourcesModuleCtx

# Local
from registry import Environment_Variables

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The name of an environment variable of Zato
    Name_Pattern = re.compile(r'\bZato_[A-Za-z0-9_]+')

# ################################################################################################################################
# ################################################################################################################################

def test_environment_variables_listed() -> 'None':
    """ Each environment variable of production code whose name suggests that it changes when or how a write
    becomes durable is listed with what it controls, so that a new one fails until it is examined.
    """
    found:'set[str]' = set()

    for source in get_source_files():
        if source.is_production:
            if source.path.endswith(SourcesModuleCtx.Python_Suffix):
                text = source.read()

                for match in ModuleCtx.Name_Pattern.finditer(text):
                    name = match.group(0)
                    if has_durability_keyword(name):
                        found.add(name)

    listed:'set[str]' = set()

    for name, _ in Environment_Variables:
        listed.add(name)

    for name, _ in get_linked_entries(LinkedModuleCtx.Environment_Variables):
        listed.add(name)

    unlisted = found - listed
    stale = listed - found

    assert not unlisted, f'Not listed: {sorted(unlisted)}'
    assert not stale, f'Listed but no longer used: {sorted(stale)}'

# ################################################################################################################################
# ################################################################################################################################
