# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from datetime import datetime, timezone
from unicodedata import category

# Zato
from zato.common.api import Event_Permission

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, intlist, stranydict, strlist, strnone

# ################################################################################################################################
# ################################################################################################################################

# The Unicode category of control characters
_control_category = 'Cc'

# The types of security definitions that may push events
_allowed_types = (Event_Permission.Kind_Basic_Auth, Event_Permission.Kind_API_Key)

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

def validate_retention(retention:'any_') -> 'None':
    """ Raises ValueError when a retention of the usage of a permission is not a whole number of days, 1 or more.
    """
    message = f'the usage retention is a whole number of days, 1 or more, not `{retention}`'

    # A boolean is a number to isinstance, hence the type itself is compared
    if type(retention) is not int:
        raise ValueError(message)

    if retention < 1:
        raise ValueError(message)

# ################################################################################################################################

def resolve_definitions(pattern:'str', names:'strlist', definitions:'stranydict') -> 'intlist':
    """ Returns the IDs of the security definitions of a permission, given their names and all the definitions
    keyed by name, each with its id and type. Raises ValueError for an unknown definition or for one that cannot push events.
    """
    out:'intlist' = []

    for name in names:

        if name not in definitions:
            raise ValueError(f'Event permission `{pattern}` refers to an unknown security definition `{name}`')

        definition = definitions[name]
        definition_type = definition['type']

        if definition_type not in _allowed_types:
            raise ValueError(
                f'Event permission `{pattern}` refers to the security definition `{name}` of type `{definition_type}`, ' + \
                'only Basic Auth and API key definitions can push events')

        out.append(definition['id'])

    out = sorted(set(out))
    return out

# ################################################################################################################################

def deactivation_time(is_active:'bool', previous:'strnone') -> 'strnone':
    """ Returns when a permission became inactive, in ISO 8601, None for an active one. The previous time is the one
    that the permission has, None when it is active or new.
    """
    if is_active:
        return None

    if previous:
        return previous

    now = datetime.now(timezone.utc)

    out = now.isoformat()
    return out

# ################################################################################################################################
# ################################################################################################################################
