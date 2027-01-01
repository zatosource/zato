# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from unicodedata import category

# Zato
from zato.common.api import Event_Permission

# ################################################################################################################################
# ################################################################################################################################

# The Unicode category of control characters
_control_category = 'Cc'

# ################################################################################################################################
# ################################################################################################################################

def _is_literal_part(part:'str') -> 'bool':
    """ Whether a part of a pattern has at least one character and neither a star, a space nor a control character.
    """
    if not part:
        return False

    for character in part:
        if character == Event_Permission.One_Part:
            return False
        if character.isspace():
            return False
        if category(character) == _control_category:
            return False

    return True

# ################################################################################################################################

def validate_pattern(pattern:'str') -> 'None':
    """ Raises ValueError when a pattern of an event permission is not valid. The rules are those of the engine,
    which refuses a set of permissions with an invalid pattern.
    """
    if not isinstance(pattern, str):
        raise ValueError(f'a pattern is a text, not `{pattern}`')

    if not pattern:
        raise ValueError('a pattern is not empty')

    if len(pattern) > Event_Permission.Max_Pattern_Length:
        raise ValueError(f'the pattern `{pattern}` has more than {Event_Permission.Max_Pattern_Length} characters')

    wildcards = (Event_Permission.One_Part, Event_Permission.Many_Parts)

    for part in pattern.split(Event_Permission.Part_Separator):

        if part in wildcards:
            continue

        if not _is_literal_part(part):
            raise ValueError(
                f'each part of the pattern `{pattern}` has to be `{Event_Permission.One_Part}`, ' + \
                f'`{Event_Permission.Many_Parts}` or a text without a star or a space')

# ################################################################################################################################
# ################################################################################################################################
