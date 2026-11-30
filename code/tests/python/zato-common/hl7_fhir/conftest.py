# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys

# Make this directory importable so that test modules can import helpers from conftest.
_conftest_dir = os.path.dirname(__file__)
sys.path.insert(0, _conftest_dir)

# pytest
import pytest

# Zato
from zato.hl7.mappings.config import load_mapping_config
from zato.hl7v2 import parse_hl7

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, strnone
    from zato.hl7.mappings.config import FHIRMappingConfig
    any_ = any_
    FHIRMappingConfig = FHIRMappingConfig

# ################################################################################################################################
# ################################################################################################################################

_here = os.path.dirname(__file__)

# The base directory for all test fixtures.
Fixtures_Dir = os.path.join(_here, 'fixtures')

# The IG's ConceptMap and CodeSystem JSON files.
V2_Mappings_Dir = os.path.join(Fixtures_Dir, 'v2mappings')

# The IG's agreed message-to-Bundle test conversion pairs.
Test_Conversions_Dir = os.path.join(Fixtures_Dir, 'test_conversions')

# Published sample HL7 v2 messages.
Samples_Dir = os.path.join(Fixtures_Dir, 'messages', 'samples')

# Messages taken from integration reports.
Reports_Dir = os.path.join(Fixtures_Dir, 'messages', 'reports')

# ################################################################################################################################
# ################################################################################################################################

def load_message(file_path:'str') -> 'str':
    """ Reads an ER7 fixture, preserving the carriage returns HL7 uses as segment delimiters.
    """
    with open(file_path, newline='') as file_object:
        out = file_object.read()

    # Some fixture files contain a byte order mark, which is not part of the message.
    out = out.lstrip('\ufeff')

    # Some fixtures use LF or CRLF between segments, the parser expects CR.
    out = out.replace('\r\n', '\r')
    out = out.replace('\n', '\r')

    return out

# ################################################################################################################################

def list_messages(dir_path:'str') -> 'anylist':
    """ Returns the full paths of all the .hl7 fixtures in a directory, sorted by name.
    """
    out = []

    for file_name in sorted(os.listdir(dir_path)):
        if file_name.endswith('.hl7'):
            full_path = os.path.join(dir_path, file_name)
            out.append(full_path)

    return out

# ################################################################################################################################

def rep(text:'str') -> 'anylist':
    """ Builds one repetition - a list of components, each a list of subcomponents -
    from an ER7-style string like 123^^^MYHOSP&1.2&ISO^MR.
    """
    out = []

    for component in text.split('^'):
        out.append(component.split('&'))

    return out

# ################################################################################################################################

def segment(segment_id:'str', fields:'dict[int, str]') -> 'str':
    """ Builds one ER7 segment from values keyed by 1-based field position, so a test
    can name the far-off fields it sets without counting pipes.
    """
    last_position = max(fields)

    values = []

    for position in range(1, last_position + 1):
        value = ''
        if position in fields:
            value = fields[position]
        values.append(value)

    out = '|'.join([segment_id] + values)
    return out

# ################################################################################################################################

def convert(*segments:'str', config:'strnone'=None) -> 'any_':
    """ Parses ER7 segments into a message and converts it to a typed FHIR bundle.
    """
    joined = '\r'.join(segments)
    raw = joined + '\r'
    msg = parse_hl7(raw, validate=False)

    out = msg.to_fhir(config=config)
    return out

# ################################################################################################################################

def convert_fixture(file_name:'str') -> 'any_':
    """ Parses one test conversion fixture and converts it to a bundle.
    """
    file_path = os.path.join(Test_Conversions_Dir, file_name)

    raw = load_message(file_path)
    msg = parse_hl7(raw, validate=False)

    out = msg.to_fhir()
    return out

# ################################################################################################################################

def resources_of_type(bundle:'any_', resource_type:'str') -> 'anylist':
    """ Returns the resource dicts of one type from a bundle, in entry order.
    """
    bundle_dict = bundle.to_dict()

    out = []

    for entry in bundle_dict['entry']:
        resource = entry['resource']
        if resource['resourceType'] == resource_type:
            out.append(resource)

    return out

# ################################################################################################################################

def one_resource(bundle:'any_', resource_type:'str') -> 'any_':
    """ Returns the only resource of one type from a bundle, asserting there is exactly one.
    """
    resources = resources_of_type(bundle, resource_type)
    assert len(resources) == 1, f'Expected one {resource_type}, found {len(resources)}'

    out = resources[0]
    return out

# ################################################################################################################################

def full_url_of(bundle:'any_', resource:'any_') -> 'str':
    """ The bundle-internal URL a resource dict was entered under.
    """
    for entry in bundle.to_dict()['entry']:
        if entry['resource'] == resource:
            out = entry['fullUrl']
            break
    else:
        raise Exception('Resource not found in bundle')

    return out

# ################################################################################################################################

def organization_named(bundle:'any_', name:'str') -> 'any_':
    """ Returns the only Organization with a given name from a bundle, asserting there is exactly one.
    """
    matches = []

    for organization in resources_of_type(bundle, 'Organization'):
        if organization['name'] == name:
            matches.append(organization)

    assert len(matches) == 1, f'Expected one Organization named {name}, found {len(matches)}'

    out = matches[0]
    return out

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def default_config() -> 'FHIRMappingConfig':
    """ The config to_fhir uses when it is called without any.
    """
    out = load_mapping_config(None)
    return out

# ################################################################################################################################
# ################################################################################################################################
