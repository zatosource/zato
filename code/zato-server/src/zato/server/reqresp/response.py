# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# lxml
from lxml.etree import _Element as EtreeElement
from lxml.objectify import ObjectifiedElement

# SQLAlchemy
from sqlalchemy.engine import Row as KeyedTuple

# Zato
from zato.common.api import DATA_FORMAT, RESTAdapterResponse, simple_types
from zato.common.marshal_.api import Model
from zato.common.util.message import Message
from zato.server.reqresp.payload import IOPayload
from zato_common_core.zato_common_core import configure_response_types, Response

# ################################################################################################################################
# ################################################################################################################################

# The types that a service response stores as they are assigned
direct_payload:'tuple' = simple_types + (RESTAdapterResponse, EtreeElement, ObjectifiedElement)

# ################################################################################################################################
# ################################################################################################################################

# The response class compares assigned payloads with these types
configure_response_types({
    'model': Model,
    'message': Message,
    'io_payload': IOPayload,
    'direct_payload': direct_payload,
    'keyed_tuple': KeyedTuple,
    'json_format': DATA_FORMAT.JSON,
})

# ################################################################################################################################
# ################################################################################################################################

__all__ = ['direct_payload', 'Response']

# ################################################################################################################################
# ################################################################################################################################
