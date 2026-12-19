# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import dataclasses
import sys
import types
from datetime import date as stdlib_date
from datetime import datetime as stdlib_datetime
from decimal import Decimal as stdlib_Decimal
from inspect import get_annotations
from logging import getLogger
from typing import get_args, get_origin, Union
from uuid import UUID as stdlib_UUID

# Zato
from zato.common import typing_ as zato_typing
from zato.common.marshal_.io import DataClassIO
from zato.input_output import AsIs, Bool, CSV, Date, DateTime, Decimal, Dict, DictList, Elem, Float, \
    Int, IOProcessor, List, Secret, Text, UTC, UUID

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from _typeshed import DataclassInstance
    from zato.common.typing_ import any_, anydict, stranydict
    from zato.common.typing_ import stranydict as _stranydict
    _stranydict = _stranydict

    dataclass_type = type[DataclassInstance]

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger('zato')

# ################################################################################################################################
# ################################################################################################################################

# Maps each I/O Elem subclass to the JSON Schema dict
# that describes values of that type in an MCP tool's inputSchema.
_elem_class_to_json_schema:'anydict' = {
    AsIs:     {'type': 'string'},
    Bool:     {'type': 'boolean'},
    CSV:      {'type': 'string'},
    Date:     {'type': 'string', 'format': 'date'},
    DateTime: {'type': 'string', 'format': 'date-time'},
    Decimal:  {'type': 'string'},
    Dict:     {'type': 'object'},
    DictList: {'type': 'array', 'items': {'type': 'object'}},
    Float:    {'type': 'number'},
    Int:      {'type': 'integer'},
    List:     {'type': 'array'},
    Secret:   {'type': 'string'},
    Text:     {'type': 'string'},
    UTC:      {'type': 'string', 'format': 'date-time'},
    UUID:     {'type': 'string', 'format': 'uuid'},
}

# Default for unknown or user-defined Elem subclasses
_default_elem_schema:'stranydict' = {'type': 'string'}

# Python type annotation to JSON Schema mapping for dataclass-based IO
_python_type_to_json_schema:'anydict' = {
    str:              {'type': 'string'},
    int:              {'type': 'integer'},
    float:            {'type': 'number'},
    bool:             {'type': 'boolean'},
    list:             {'type': 'array'},
    dict:             {'type': 'object'},
    stdlib_date:      {'type': 'string', 'format': 'date'},
    stdlib_datetime:  {'type': 'string', 'format': 'date-time'},
    stdlib_Decimal:   {'type': 'string'},
    stdlib_UUID:      {'type': 'string', 'format': 'uuid'},
}

# ################################################################################################################################
# ################################################################################################################################

def _get_elem_json_schema(elem:'Elem') -> 'stranydict':
    """ Returns the JSON Schema fragment for a single I/O Elem instance.
    Looks up the elem's class in the mapping, uses default for unknown types.
    """

    # Try the exact class first ..
    elem_class = type(elem)
    schema = _elem_class_to_json_schema.get(elem_class)

    if schema:
        out = dict(schema)
        return out

    # .. walk the MRO for subclasses of known types ..
    for parent_class in elem_class.__mro__:
        schema = _elem_class_to_json_schema.get(parent_class)

        if schema:
            out = dict(schema)
            return out

    # .. otherwise use the default.
    out = dict(_default_elem_schema)
    return out

# ################################################################################################################################
# ################################################################################################################################

def io_definition_to_schema(definition:'any_') -> 'stranydict':
    """ Converts an I/O definition into a JSON Schema dict.
    Walks the required and optional input element lists,
    maps each Elem to its JSON Schema type, and builds the schema.
    """

    # Our response to produce
    out:'stranydict' = {'type': 'object'}

    # Check if there is any input declared at all ..
    if not definition.has_input_declared:
        return out

    properties:'stranydict' = {}
    required:'list[str]' = []

    # .. collect required input elements ..
    required_elems = definition.get_input_required()

    for elem in required_elems:
        properties[elem.name] = _get_elem_json_schema(elem)
        required.append(elem.name)

    # .. collect optional input elements ..
    optional_elems = definition.get_input_optional()

    for elem in optional_elems:
        properties[elem.name] = _get_elem_json_schema(elem)

    # .. only include properties and required if we have any.
    if properties:
        out['properties'] = properties

    if required:
        out['required'] = sorted(required)

    return out

# ################################################################################################################################
# ################################################################################################################################

def output_definition_to_schema(definition:'any_') -> 'stranydict':
    """ Converts the output side of an I/O definition into a JSON Schema dict.
    The output declaration only exposes element names, so each one is turned into
    a typed Elem through the same name-based inference bare input names go through.
    """

    # Our response to produce
    out:'stranydict' = {'type': 'object'}

    # Check if there is any output declared at all ..
    if not definition.has_output_declared:
        return out

    properties:'stranydict' = {}

    # .. map each output element to its JSON Schema type ..
    for elem_name in definition.all_output_elem_names:
        elem = definition.convert_to_elem_instance(elem_name, True)
        properties[elem_name] = _get_elem_json_schema(elem)

    # .. only include properties if we have any. Whether an output element is
    # required is not part of the declaration, so there is no required list here.
    if properties:
        out['properties'] = properties

    return out

# ################################################################################################################################
# ################################################################################################################################

def _python_annotation_to_schema(annotation:'any_') -> 'stranydict':
    """ Converts a Python type annotation to a JSON Schema dict.
    Handles basic types, Optional, List[T], and nested dataclasses.
    """

    # Check if it's a direct match in the mapping ..
    schema = _python_type_to_json_schema.get(annotation)

    if schema:
        out = dict(schema)
        return out

    # .. handle generic types like Optional[T], List[T], Dict[str, T] ..
    origin = get_origin(annotation)

    # Both typing.Union and the X | Y syntax (types.UnionType) need handling
    if origin is Union or isinstance(annotation, types.UnionType):

        args = get_args(annotation)

        # Optional[T] is Union[T, None] ..
        non_none_args:'list' = []

        for arg in args:
            if arg is not type(None):
                non_none_args.append(arg)

        if len(non_none_args) == 1:
            out = _python_annotation_to_schema(non_none_args[0])
            return out

        # .. multi-type Union uses string as the default.
        out:'stranydict' = {'type': 'string'}
        return out

    if origin is list:

        args = get_args(annotation)

        if args:
            items_schema = _python_annotation_to_schema(args[0])
            out:'stranydict' = {'type': 'array', 'items': items_schema}
            return out

        out:'stranydict' = {'type': 'array'}
        return out

    if origin is dict:
        out:'stranydict' = {'type': 'object'}
        return out

    # .. handle nested dataclasses ..
    if dataclasses.is_dataclass(annotation):
        if isinstance(annotation, type):
            out = dataclass_model_to_schema(annotation)
            return out

    # .. unknown type uses string as the default.
    out:'stranydict' = {'type': 'string'}
    return out

# ################################################################################################################################
# ################################################################################################################################

def _is_field_required(field:'dataclasses.Field', annotation:'any_') -> 'bool':
    """ A dataclass field is required if it has no default, no default_factory,
    and its type is not Optional.
    """

    # If it has a default value, it is not required ..
    if field.default is not dataclasses.MISSING:
        return False

    # .. same for default_factory ..
    if field.default_factory is not dataclasses.MISSING:
        return False

    # .. if the type is Optional[T] (Union[T, None]) or T | None, it is not required.
    origin = get_origin(annotation)

    if origin is Union or isinstance(annotation, types.UnionType):

        args = get_args(annotation)

        for arg in args:
            if arg is type(None):
                return False

    return True

# ################################################################################################################################
# ################################################################################################################################

def _resolve_annotation(annotation:'any_', namespace:'stranydict') -> 'any_':
    """ Returns the type that a string annotation names in the namespace of the module of its class and of the Zato
    type aliases, or the string itself if it names a type that exists only for type checkers.
    """
    if not isinstance(annotation, str):
        return annotation

    try:
        out = eval(annotation, namespace)
    except NameError:
        out = annotation

    return out

# ################################################################################################################################

def dataclass_model_to_schema(input_class:'dataclass_type') -> 'stranydict':
    """ Converts a dataclass class to a JSON Schema dict.
    Walks dataclasses.fields() and __annotations__ to build properties and required lists.
    """

    # Our response to produce
    out:'stranydict' = {'type': 'object'}

    fields = dataclasses.fields(input_class)

    if not fields:
        return out

    # A field may be declared in a base class, whose annotations the class itself does not include,
    # and a subclass that redeclares a field replaces the annotation of its base class.
    annotations:'stranydict' = {}

    for class_ in reversed(input_class.__mro__):

        namespace = dict(vars(zato_typing))
        namespace.update(vars(sys.modules[class_.__module__]))

        for name, annotation in get_annotations(class_).items():
            annotations[name] = _resolve_annotation(annotation, namespace)

    properties:'stranydict' = {}
    required:'list[str]' = []

    for field in fields:
        annotation = annotations[field.name]
        properties[field.name] = _python_annotation_to_schema(annotation)

        if _is_field_required(field, annotation):
            required.append(field.name)

    out['properties'] = properties

    if required:
        out['required'] = sorted(required)

    return out

# ################################################################################################################################
# ################################################################################################################################

def io_to_json_schema(service_class:'any_') -> 'stranydict':
    """ Top-level dispatcher. Takes a service class and returns a JSON Schema dict
    for its input, suitable for use as an MCP tool's inputSchema.
    """
    io = getattr(service_class, '_io', None)

    if io is None:
        out:'stranydict' = {'type': 'object'}
        return out

    if isinstance(io, DataClassIO):

        # The input model is genuinely optional - output-only services are commonplace
        if io.has_input_declared:
            out = dataclass_model_to_schema(io.input_model_class)
            return out

        out:'stranydict' = {'type': 'object'}
        return out

    if isinstance(io, IOProcessor):
        out = io_definition_to_schema(io)
        return out

    out:'stranydict' = {'type': 'object'}
    return out

# ################################################################################################################################
# ################################################################################################################################

def io_to_output_json_schema(service_class:'any_') -> 'stranydict':
    """ Top-level dispatcher for the output side. Takes a service class and returns
    a JSON Schema dict for its output, suitable for use as an MCP tool's outputSchema.
    """
    io = getattr(service_class, '_io', None)

    if io is None:
        out:'stranydict' = {'type': 'object'}
        return out

    if isinstance(io, DataClassIO):

        # The output model is genuinely optional - input-only services are commonplace
        if io.has_output_declared:
            out = dataclass_model_to_schema(io.output_model_class)
            return out

        out:'stranydict' = {'type': 'object'}
        return out

    if isinstance(io, IOProcessor):
        out = output_definition_to_schema(io)
        return out

    out:'stranydict' = {'type': 'object'}
    return out

# ################################################################################################################################
# ################################################################################################################################
