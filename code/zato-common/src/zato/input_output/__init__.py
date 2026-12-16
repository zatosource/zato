# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Re-export from the native Rust extension installed as a flat module
from zato_input_output import * # noqa: F401,F403
from zato_input_output import ( # noqa: F401
    Bool as Bool,
    Int as Int,
    Text as Text,
    AsIs as AsIs,
    Float as Float,
    CSV as CSV,
    Date as Date,
    DateTime as DateTime,
    Decimal as Decimal,
    Dict as Dict,
    DictList as DictList,
    Elem as Elem,
    IOProcessor as IOProcessor,
    List as List,
    Secret as Secret,
    ServiceInput as ServiceInput,
    UTC as UTC,
    UUID as UUID,
    is_io_bool as is_io_bool,
    is_io_int as is_io_int,
)
