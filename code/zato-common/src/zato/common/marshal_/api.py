# -*- coding: utf-8 -*-

"""
Copyright (C) 2023, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from dataclasses import asdict, _FIELDS, make_dataclass, MISSING, _PARAMS # type: ignore
from http.client import BAD_REQUEST
from inspect import getattr_static, isclass
from traceback import extract_stack
from types import UnionType
from typing import Any, get_args, get_origin, NamedTuple, Union

try:
    from typing import _GenericAlias as _ListBaseClass # type: ignore
except ImportError:
    class _Sentinel:
        pass
    _ListBaseClass = _Sentinel

# BSON (MongoDB)
from bson import ObjectId

# SQLAlchemy
from sqlalchemy.sql.schema import Table

# typing-utils
from typing_utils import issubtype

# Zato
from zato.common.api import ZatoNotGiven
from zato.common.exception import BackendInvocationError
from zato.common.json_ import _default_handler, dumps_response
from zato.common.marshal_.model import BaseModel
from zato.common.typing_ import cast_, datetimez, extract_from_union, is_union, isotimestamp, optional, type_
from zato.common.util.time_ import parse_datetime

# Zato - Rust
from zato_common_core.zato_common_core import MarshalContext, ModelPlan

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from dataclasses import Field
    from zato.common.typing_ import any_, anydict, boolnone, callable_, dictnone, strset, tuplist
    from zato.server.base.parallel import ParallelServer
    from zato.server.service import Service
    boolnone = boolnone
    callable_ = callable_
    tuplist = tuplist
    Field = Field
    ParallelServer = ParallelServer
    Service = Service

# ################################################################################################################################
# ################################################################################################################################

_None_Type = type(None)

# Where a model keeps the names of the fields that a read created rather than the caller.
_vivified_names_key = '_zato_vivified_names_set'

# ################################################################################################################################
# ################################################################################################################################

# The origins of the type hints of unions - typing.Union, typing.Optional and the X | None form.
_union_origins = (Union, UnionType)

# A list of the plans of the fields of a model.
field_plan_list = list['_FieldPlan']

# ################################################################################################################################
# ################################################################################################################################

def is_list(field_type:'Field', is_class:'bool') -> 'bool':

    # Using str is the only reliable method
    if 'typing.Union' in str(field_type):
        type_to_check = field_type.__args__[0] # type: ignore
    else:
        type_to_check = field_type

    # This will exist if input is, for instance abc = type_[Service]
    # Again, this is the only reliable way to check it.
    is_type = 'typing.Type' in str(type_to_check)

    # If it is a type object, we know it cannot be a list so we can return here.
    if is_type:
        return False

    is_list_base_class_instance = isinstance(type_to_check, _ListBaseClass)
    is_list_sub_type = issubtype(type_to_check, list) # type: ignore

    if is_list_base_class_instance:
        result = True
    elif (is_class and is_list_sub_type):
        result = True
    else:
        result = False

    return result

# ################################################################################################################################
# ################################################################################################################################

def extract_model_class(field_type:'Field') -> 'Model | None':

    # The attribute is defined by typing.List but not by list elements,
    # hence the getattr call ..
    type_args = getattr(field_type, '__args__', None)

    # .. if there are any arguments found ..
    if type_args:

        # .. the first one will be our model class.
        return type_args[0]

# ################################################################################################################################
# ################################################################################################################################

class _FieldPlan(NamedTuple):
    """ What from_dict does with one field of a model, decided once per model class.
    """
    name: 'str'
    is_required: 'bool'
    field_type: 'any_'
    is_model: 'bool'
    is_list: 'bool'
    model_class: 'any_'
    default: 'any_'
    default_factory: 'callable_ | None'
    missing_factory: 'callable_'

# ################################################################################################################################
# ################################################################################################################################

def missing_none() -> 'None':
    """ The value of an optional field without a default that the input does not have, if its type has no empty value.
    """
    return None

# The empty value of each type of an optional field without a default that the input does not have,
# with bool before int, since bool is a subclass of int.
_missing_factories = (
    (bool, bool),
    (str, str),
    (int, int),
    (list, list),
    (dict, dict),
    (float, float),
)

# ################################################################################################################################

def get_missing_factory(field_type:'any_') -> 'callable_':
    """ Returns what creates the value of an optional field without a default that the input does not have.
    """
    origin = get_origin(field_type)

    if origin is list:
        out = list
    elif origin is dict:
        out = dict
    elif field_type is Any:
        out = missing_none
    elif isclass(field_type):
        for base_class, factory in _missing_factories:
            if issubclass(field_type, base_class):
                out = factory
                break
        else:
            out = missing_none
    else:
        out = missing_none

    return out

# ################################################################################################################################
# ################################################################################################################################

def _build_field_plan(field:'Field') -> '_FieldPlan':
    """ Decides what from_dict does with one field of a model.
    """
    field_type = field.type
    is_required = True

    # A union with None is an optional field, and the first type of a union other than None is the type of the field ..
    if get_origin(field_type) in _union_origins:
        union_args = get_args(field_type)

        if _None_Type in union_args:
            is_required = False

        for union_arg in union_args:
            if union_arg is not _None_Type:
                field_type = union_arg
                break

    # .. a field is a nested model, a list or a value of any other type ..
    is_class = isclass(field_type)
    is_model = False
    is_list = get_origin(field_type) is list
    model_class = None

    if is_class:
        is_model = issubclass(field_type, Model)
        if not is_list:
            is_list = issubclass(field_type, list)

    # .. a nested model is built from its own class, and the elements of a list from the class of its elements, if it has one ..
    if is_model:
        model_class = field_type

    elif is_list:
        if list_args := get_args(field_type):
            element_type = list_args[0]
            if hasattr(element_type, _FIELDS):
                model_class = element_type

    # .. and the defaults are what the declaration of the field gives.
    default = field.default
    if default is MISSING:
        default = ZatoNotGiven

    default_factory = field.default_factory
    if default_factory is MISSING:
        default_factory = None

    missing_factory = get_missing_factory(field_type)

    out = _FieldPlan(
        field.name,
        is_required,
        field_type,
        is_model,
        is_list,
        model_class,
        default,
        default_factory,
        missing_factory,
    )
    return out

# ################################################################################################################################

def _can_build_dict(DataClass:'any_', field_names:'any_', has_init:'bool') -> 'bool':
    """ Whether an instance of a model class can be created by filling in its __dict__,
    which is all that its constructor and its __setattr__ would do with the values of its fields.
    """
    # Our response to produce
    out = True

    # A class with a constructor of its own, a __new__ of its own or a __setattr__ that does more than
    # Model.__setattr__ does for a new instance is created the way the class defines ..
    if has_init:
        out = False
    elif DataClass.__init__ is not object.__init__:
        out = False
    elif DataClass.__new__ is not object.__new__:
        out = False
    elif DataClass.__setattr__ not in (Model.__setattr__, object.__setattr__):
        out = False

    # .. so is a class whose instances have no __dict__ ..
    elif not DataClass.__dictoffset__:
        out = False

    # .. and a class with a descriptor in place of any of its fields.
    else:
        for name in field_names:
            class_attribute = getattr_static(DataClass, name, None)
            if hasattr(type(class_attribute), '__set__'):
                out = False
                break

    return out

# ################################################################################################################################

def _build_model_plan(DataClass:'any_') -> 'ModelPlan':
    """ Decides what from_dict does with a model class, in the order of the names of its fields.
    """
    fields_by_name: 'anydict' = getattr(DataClass, _FIELDS)

    # Whether the dataclass defines the __init__method
    dataclass_params = getattr(DataClass, _PARAMS, None)
    has_init = dataclass_params.init if dataclass_params else False

    field_plans:'field_plan_list' = []

    for _ignored_name, field in sorted(fields_by_name.items()):
        field_plan = _build_field_plan(field)
        field_plans.append(field_plan)

    builds_dict = _can_build_dict(DataClass, fields_by_name, has_init)
    has_after_created = getattr(DataClass, 'after_created', None) is not None

    out = ModelPlan({
        'context': _marshal_context,
        'data_class': DataClass,
        'fields': field_plans,
        'has_init': has_init,
        'builds_dict': builds_dict,
        'has_after_created': has_after_created,
    })
    return out

# ################################################################################################################################

def _get_model_plan(DataClass:'any_') -> 'ModelPlan':
    """ Returns the plan of a model class, which is built when the class is used for the first time
    and is kept by the class itself, so that a subclass is checked to have a plan of its own.
    """
    plan = getattr(DataClass, '_zato_marshal_plan', None)

    if plan is None:
        plan = _build_model_plan(DataClass)
        DataClass._zato_marshal_plan = plan

    elif plan.data_class is not DataClass:
        plan = _build_model_plan(DataClass)
        DataClass._zato_marshal_plan = plan

    return plan

# ################################################################################################################################
# ################################################################################################################################

class Model(BaseModel):
    __name__: 'str'
    after_created = None

    def __getattr__(self, name:'str') -> 'any_':

        # Underscore names never vivify - pickling, copying and dataclass internals probe them.
        if name.startswith('_'):
            raise AttributeError(name)

        # Not a dataclass yet (the decorator is missing) - nothing to reason about.
        fields = getattr(type(self), _FIELDS, None)
        if fields is None:
            raise AttributeError(name)

        # A name outside the declared fields is a typo - report what the fields are.
        if name not in fields:
            raise AttributeError('No such field `{}` in `{}` among `{}`'.format(
                name, type(self).__name__, sorted(fields)))

        zato_field = fields[name]

        # Models are declared with init=False so the dataclass-generated __init__ that would
        # run the factories never exists - the first read is what materialises such a field.
        default_factory = zato_field.default_factory
        if default_factory is not MISSING:
            value = default_factory()
            self._zato_set_vivified(name, value)
            return value

        # An optional field resolves to its underlying type first.
        field_type = zato_field.type
        if is_union(field_type):
            _, field_type, _ = extract_from_union(field_type)

        # A nested model field vivifies an instance of its class and registers it,
        # so repeated reads return the same object and assignments below it stick.
        if isclass(field_type) and issubclass(field_type, Model):
            instance = field_type.__new__(field_type)
            self._zato_set_vivified(name, instance)
            return instance

        # A scalar field that was never set cannot vivify - only nested models can.
        raise AttributeError('Field `{}` of `{}` is `{}`, not a nested model'.format(
            name, type(self).__name__, field_type))

    def __setattr__(self, name:'str', value:'any_') -> 'None':

        fields = getattr(type(self), _FIELDS, None)

        # Underscore names are internal helpers and a class that is not a dataclass yet accepts anything -
        # otherwise, only declared fields may be assigned so typos fail at the assignment line.
        if fields is None or name.startswith('_') or name in fields:

            # An explicit assignment overrides whatever a read had vivified before it,
            # tested against __dict__ directly so a plain assignment never builds the set.
            instance_dict = self.__dict__
            if _vivified_names_key in instance_dict:
                instance_dict[_vivified_names_key].discard(name)

            object.__setattr__(self, name, value)
        else:
            raise AttributeError('No such field `{}` in `{}` among `{}`'.format(
                name, type(self).__name__, sorted(fields)))

    @property
    def _zato_vivified_names(self) -> 'strset':
        """ The fields that a read created rather than the caller, kept apart from
        the assigned ones so an untouched model stays recognisable.
        """
        instance_dict = self.__dict__

        if _vivified_names_key not in instance_dict:
            instance_dict[_vivified_names_key] = set()

        return instance_dict[_vivified_names_key]

    def _zato_set_vivified(self, name:'str', value:'any_') -> 'None':

        # Bypasses __setattr__ because that is what clears the flag an assignment overrides.
        self._zato_vivified_names.add(name)
        object.__setattr__(self, name, value)

    def zato_has_content(self) -> 'bool':
        """ True if anything in this model, at any depth, came from the caller rather than
        from a read - an empty container or an untouched nested model is not content.
        """
        vivified = self._zato_vivified_names

        for name, value in self.__dict__.items():

            # Internal bookkeeping says nothing about what the caller did.
            if name.startswith('_'):
                continue

            # Anything assigned outright is content, no matter what its value is.
            if name not in vivified:
                return True

            # A vivified nested model only counts if something was put into it.
            if isinstance(value, Model):
                if value.zato_has_content():
                    return True

            # A vivified container only counts once it has elements.
            elif value:
                return True

        return False

    def __getitem__(self, name, default=None):
        if not isinstance(name, str):
            name = str(name)
        return getattr(self, name, default)

    def __contains__(self, name):
        return hasattr(self, name)

    def get(self, name):
        return self.__getitem__(name)

    @classmethod
    def zato_get_fields(class_:'any_') -> 'anydict':
        fields: 'anydict' = getattr(class_, _FIELDS)
        return fields

    @classmethod
    def _zato_from_dict(class_, data, extra=None):
        api = MarshalAPI()
        return api.from_dict(cast_('Service', None), data, class_, extra=extra)

    from_dict = _zato_from_dict

    def to_dict(self):
        try:
            return asdict(self)
        except TypeError as e:
            if 'asdict() should be called on dataclass instances' in str(e):
                stack = extract_stack()

                for frame in reversed(stack):
                    if '/opt/' in frame.filename and '/zato/' not in frame.filename:
                        line_len = len(frame.line)
                        msg = f'Class {self.__class__.__name__} is not a dataclass. Add "@dataclass(init=False)" so it looks like below:\n\n'
                        msg += '@dataclass(init=False)\n'
                        msg += f'class {self.__class__.__name__}(Model):\n'
                        msg += '  ..\n\n'
                        msg += f'File "{frame.filename}", line {frame.lineno}, in {frame.name}\n'
                        msg += f'  {frame.line}\n'
                        msg += f'  {"^" * line_len}'
                        break
                else:
                    msg = f'Class {self.__class__.__name__} is not a dataclass. Add "@dataclass(init=False)" so it looks like below:\n\n'
                    msg += '@dataclass(init=False)\n'
                    msg += f'class {self.__class__.__name__}(Model):\n'
                    msg += '  ..'

                raise BackendInvocationError(
                    None,
                    msg,
                    needs_msg=True
                )
            else:
                raise

    def _json_default_serializer(self, value):

        # Serialize BSON / MongoDB objects
        if isinstance(value, ObjectId):
            return str(value)

        elif isinstance(value, bytes):
            return value.decode('utf8')

        # Dates, decimals and nested models are serialized the way every other response serializes them
        return _default_handler(value)

    def to_json(self, default:'callable_ | None'=None) -> 'bytes':
        return dumps_response(self, default or self._json_default_serializer)

    def clone(self) -> 'any_':
        data = self.to_dict()
        out = self.__class__._zato_from_dict(data)
        return out

    @staticmethod
    def build_model_from_flat_input(
        server:'ParallelServer',
        io_processor_class,       # type: ignore
        name:'str',
        input:'str | tuplist',
    ) -> 'type_[BaseModel]':

        # Local imports
        from zato.input_output import is_io_bool, is_io_int

        # Local aliases
        model_fields = []

        # Make sure this is a list-like container ..
        if isinstance(input, str):
            input = [input]

        # .. build an actual I/O handler ..
        io_processor = io_processor_class() # type: ignore

        # .. now, go through everything we have on input ..
        for item in input:

            # .. find out if this is a required element or not ..
            is_optional = item.startswith('-')
            is_required = not is_optional

            # .. turn each element into a typed one ..
            io_elem = io_processor.convert_to_elem_instance(item, is_required) # type: ignore

            # .. check if it is not a string ..
            is_int:'bool'  = is_io_int(io_elem)
            is_bool:'bool' = is_io_bool(io_elem)

            # .. turn the type into a model-compatible name ..
            if is_int:
                _model_type = int
            elif is_bool:
                _model_type = bool
            else:
                _model_type = str

            # .. optional elements are unions with None, which is how from_dict tells them apart from required ones ..
            if is_optional:
                _model_type = optional[_model_type]

            # .. append a model-compatible definition of this field for later use ..
            model_fields.append((io_elem.name, _model_type))

        model = make_dataclass(name, model_fields, bases=(Model,))
        return model # type: ignore

# ################################################################################################################################
# ################################################################################################################################

class ModelCtx:
    service: 'Service'
    data: 'anydict | Model'
    DataClass: 'any_'

# ################################################################################################################################
# ################################################################################################################################

class ModelValidationError(Exception):
    """ Base class for model validation errors.
    """
    def __init__(self, elem_path:'str'):
        self.elem_path   = elem_path
        self.reason = self.msg = self.get_reason()
        self.status = BAD_REQUEST
        self.needs_msg = True # Added for compatibility with BadRequest as used in channel.py:dispatch

# ################################################################################################################################

    def get_reason(self):
        raise NotImplementedError()

# ################################################################################################################################
# ################################################################################################################################

class ElementMissing(ModelValidationError):

    def __repr__(self):
        return '<{} at {} -> {}>'.format(self.__class__.__name__, hex(id(self)), self.reason)

    __str__ = __repr__

    def get_reason(self):
        return 'Element missing: {}'.format(self.elem_path)

class ElementIsNotAList(ElementMissing):

    def get_reason(self):
        return 'Element is not a list: {}'.format(self.elem_path)

# ################################################################################################################################
# ################################################################################################################################

# The Python objects that the building of models in Rust uses.
_marshal_context = MarshalContext({
    'not_given': ZatoNotGiven,
    'model': Model,
    'base_model': BaseModel,
    'table': Table,
    'element_missing': ElementMissing,
    'element_is_not_a_list': ElementIsNotAList,
    'model_ctx': ModelCtx,
    'parse_datetime': parse_datetime,
    'get_model_plan': _get_model_plan,
    'datetimez': datetimez,
    'isotimestamp': isotimestamp,
    'object_new': object.__new__,
})

# ################################################################################################################################
# ################################################################################################################################

class MarshalAPI:

# ################################################################################################################################

    def from_dict(
        self,
        service:      'Service',
        current_dict: 'anydict | BaseModel',
        DataClass:    'any_',
        extra:        'dictnone' = None,
        ) -> 'any_':
        """ Builds a model from a dict or from another model, validating it against the declaration of the model.
        """
        plan = _get_model_plan(DataClass)

        out = plan.build(service, current_dict, extra)
        return out

# ################################################################################################################################

    def unmarshall(self, data:'dict', class_:'any_') -> 'any_':
        """ A publicly available convenience method to unmarshall arbitrary dicts into model classes.
        """
        return self.from_dict(cast_('Service', None), data, class_)

# ################################################################################################################################
# ################################################################################################################################
