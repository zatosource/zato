# -*- coding: utf-8 -*-

"""
Copyright (C) 2022, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# JSON libraries used by Zato tend to be changed from time to time
# and this is the place where .dumps and .loads can be imported from
# so as not to require each part of Zato to know what library to use,
# unless they have some specific needs in which case they can just
# import their own required library themselves.

# stdlib
from dataclasses import is_dataclass
from datetime import date, timezone
from decimal import Decimal
from enum import Enum
from json import dumps as stdlib_json_dumps, load, loads
from uuid import UUID

# BSON
from bson import ObjectId

# uJSON
try:
    from ujson import dump, dumps as json_dumps
except ImportError:
    from json import dump, dumps as json_dumps

# Zato
from zato.common.typing_ import datetime_, datetimez

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, callable_, intnone

    # Dummy assignments to satisfy type checkers
    any_ = any_
    callable_ = callable_
    intnone = intnone

# ################################################################################################################################
# ################################################################################################################################

# These are needed for pyflakes

# Note that dumps is defined in a function below
dump  = dump

load  = load
loads = loads

# ################################################################################################################################
# ################################################################################################################################

_utc = timezone.utc

# Response bodies are compact JSON, with no whitespace after separators
_compact_separators = (',', ':')

# ################################################################################################################################
# ################################################################################################################################

def _default_handler(value:'any_') -> 'any_':

    # Useful in various contexts
    if isinstance(value, (date, datetime_, datetimez)):

        # If it should be a time-zone-aware datetime object
        # but it does not have any TZ, assume UTC.
        if isinstance(value, datetimez):
            if not value.tzinfo:
                value = value.replace(tzinfo=_utc)

        # Now, we can format it as a string object
        return value.isoformat()

    # Always use Unicode
    elif isinstance(value, bytes):
        return value.decode('utf8')

    # For Decimal objects
    elif isinstance(value, Decimal):
        return str(value)

    # For MongoDB queries
    elif isinstance(value, ObjectId):
        return 'ObjectId({})'.format(value)

    # For Zato models
    elif hasattr(value, 'to_dict'):
        return value.to_dict()

    else:
        # We do not know how to serialize it
        raise TypeError('Cannot serialize `{}` ({})'.format(value, type(value)))

# ################################################################################################################################

def dumps(data:'any_', indent:'intnone'=4) -> 'str':
    return json_dumps(data, indent=indent, default=_default_handler)

# ################################################################################################################################

def dumps_response(data:'any_', default:'callable_'=_default_handler) -> 'bytes':
    """ Serializes the payload of a service response, including dataclass models, into compact UTF-8 JSON.
    """

    # Dataclass instances, UUIDs and enums are serialized directly, all the other values go to the default handler ..
    def _response_handler(value:'any_') -> 'any_':

        if is_dataclass(value) and not isinstance(value, type):
            return value.__dict__

        elif isinstance(value, UUID):
            return str(value)

        elif isinstance(value, Enum):
            return value.value

        else:
            return default(value)

    # .. serialize the payload with non-ASCII characters kept as they are ..
    out = stdlib_json_dumps(data, default=_response_handler, ensure_ascii=False, separators=_compact_separators)

    # .. and encode it, because response bodies are bytes.
    out = out.encode('utf8')
    return out

# ################################################################################################################################
# ################################################################################################################################
