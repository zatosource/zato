# -*- coding: utf-8 -*-

"""
Copyright (C) Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
from typing import TypeVar

# Django
from django import template
from django.utils.safestring import mark_safe

# ################################################################################################################################

register = template.Library()

# A function that the library registers and returns unchanged
_template_function = TypeVar('_template_function')

# ################################################################################################################################

def _filter(function:'_template_function') -> '_template_function':
    """ Registers a function as a template filter under the name of the function.
    """
    out = register.filter(function)
    return out

# ################################################################################################################################

def _simple_tag(function:'_template_function') -> '_template_function':
    """ Registers a function as a simple template tag under the name of the function.
    """
    out = register.simple_tag(function)
    return out

# ################################################################################################################################

# Taken from https://djangosnippets.org/snippets/38/ and slightly updated

@_filter
def bunchget(obj, args):
    """ Try to get an attribute from an object.

    Example: {% if block|bunchget:"editable,True" %}

    Beware that the default is always a string, if you want this
    to return False, pass an empty second argument:
    {% if block|bunchget:"editable," %}
    """
    args = str(args).split(',')
    if len(args) == 1:
        (attribute, default) = [args[0], '']
    else:
        (attribute, default) = args

    if attribute in obj:
        return obj[attribute]

    return default

# ################################################################################################################################

# Taken from https://stackoverflow.com/a/16609498

@_simple_tag
def url_replace(request, field, value):
    dict_ = request.GET.copy()
    dict_[field] = value

    return dict_.urlencode()

# ################################################################################################################################

@_filter
def no_value_indicator(value):
    return value or mark_safe('<span class="form_hint">---</span>')

# ################################################################################################################################

@_filter
def format_float(value, digits=5):

    if not value:
        return 0

    value = str(value)
    as_float = float(value)
    as_int = int(as_float)

    if as_int == as_float:
        result = as_int
    else:
        result = round(as_float, digits)

    result = str(result)

    return result

# ################################################################################################################################

@_filter
def get_item(elems, idx):
    try:
        value = elems[idx]
        return value
    except Exception:
        return None

# ################################################################################################################################

@_filter
def endswith(value, suffix):
    if value and suffix:
        return value.endswith(suffix)

# ################################################################################################################################

@_filter
def get_os_variable(_ignored, name):
    return os.environ.get(name)

# ################################################################################################################################

@_filter
def replace_in_string(item, config):
    config = config.strip()
    config = config.split(',')
    config = [elem.strip() for elem in config]
    old_value, new_value = config
    return item.replace(old_value, new_value)

# ################################################################################################################################
