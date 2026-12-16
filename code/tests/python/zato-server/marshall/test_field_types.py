# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from unittest import main, TestCase

# Zato
from zato.common.ext.dataclasses import dataclass
from zato.common.marshal_.api import ElementIsNotAList, ElementMissing, MarshalAPI, Model
from zato.common.typing_ import anydict, anydictnone, cast_, list_, optional

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.server.service import Service
    Service = Service

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class Street(Model):
    name: str

@dataclass(init=False)
class OrderLine(Model):
    product: str
    street: Street

@dataclass(init=False)
class Order(Model):
    lines: list_[OrderLine]
    street: Street

@dataclass(init=False)
class Customer(Model):
    name: str
    street: optional[Street]
    previous_streets: optional[list_[Street]]

@dataclass(init=False)
class CustomerProfile(Model):
    attributes: anydict
    preferences: anydictnone
    nickname: str | None
    is_active: optional[bool]

@dataclass(init=False)
class TagList(Model):
    tags: list

@dataclass(init=False)
class Invoice(Model):
    number: str
    lines: list_[OrderLine]

@dataclass(init=False)
class ExtendedInvoice(Invoice):
    currency: str

# ################################################################################################################################
# ################################################################################################################################

class FieldTypesTestCase(TestCase):

    def setUp(self) -> 'None':
        self.service = cast_('Service', None)
        self.api = MarshalAPI()

# ################################################################################################################################

    def test_path_of_nested_model_in_list_element(self) -> 'None':

        data = {
            'lines': [
                {'product': 'Coffee', 'street': {'name': 'Main Street'}},
                {'product': 'Tea', 'street': {}},
            ],
            'street': {'name': 'Main Street'},
        }

        with self.assertRaises(ElementMissing) as cm:
            self.api.from_dict(self.service, data, Order)

        self.assertEqual(cm.exception.reason, 'Element missing: /lines[1]/street/name')

# ################################################################################################################################

    def test_path_of_nested_model_after_list(self) -> 'None':

        line = {'product': 'Coffee', 'street': {'name': 'Main Street'}}

        data = {
            'lines': [line, line, line],
            'street': {},
        }

        with self.assertRaises(ElementMissing) as cm:
            self.api.from_dict(self.service, data, Order)

        self.assertEqual(cm.exception.reason, 'Element missing: /street/name')

# ################################################################################################################################

    def test_optional_nested_model_given(self) -> 'None':

        data = {
            'name': 'John Smith',
            'street': {'name': 'Main Street'},
        }

        result = self.api.from_dict(self.service, data, Customer)

        self.assertIsInstance(result.street, Street)
        self.assertEqual(result.street.name, 'Main Street')

# ################################################################################################################################

    def test_optional_nested_model_missing_or_null(self) -> 'None':

        result = self.api.from_dict(self.service, {'name': 'John Smith'}, Customer)
        self.assertIsNone(result.street)

        result = self.api.from_dict(self.service, {'name': 'John Smith', 'street': None}, Customer)
        self.assertIsNone(result.street)

# ################################################################################################################################

    def test_optional_nested_model_validated(self) -> 'None':

        data = {
            'name': 'John Smith',
            'street': {},
        }

        with self.assertRaises(ElementMissing) as cm:
            self.api.from_dict(self.service, data, Customer)

        self.assertEqual(cm.exception.reason, 'Element missing: /street/name')

# ################################################################################################################################

    def test_optional_list_of_models_given(self) -> 'None':

        data = {
            'name': 'John Smith',
            'previous_streets': [{'name': 'Main Street'}, {'name': 'Oak Avenue'}],
        }

        result = self.api.from_dict(self.service, data, Customer)

        self.assertEqual(len(result.previous_streets), 2)
        self.assertIsInstance(result.previous_streets[0], Street)
        self.assertEqual(result.previous_streets[1].name, 'Oak Avenue')

# ################################################################################################################################

    def test_optional_list_of_models_validated(self) -> 'None':

        data = {
            'name': 'John Smith',
            'previous_streets': [{'name': 'Main Street'}, {}],
        }

        with self.assertRaises(ElementMissing) as cm:
            self.api.from_dict(self.service, data, Customer)

        self.assertEqual(cm.exception.reason, 'Element missing: /previous_streets[1]/name')

# ################################################################################################################################

    def test_optional_list_of_models_not_a_list(self) -> 'None':

        data = {
            'name': 'John Smith',
            'previous_streets': {'name': 'Main Street'},
        }

        with self.assertRaises(ElementIsNotAList) as cm:
            self.api.from_dict(self.service, data, Customer)

        self.assertEqual(cm.exception.reason, 'Element is not a list: /previous_streets')

# ################################################################################################################################

    def test_dict_fields(self) -> 'None':

        data = {
            'attributes': {'segment': 'Retail'},
        }

        result = self.api.from_dict(self.service, data, CustomerProfile)

        self.assertEqual(result.attributes, {'segment': 'Retail'})
        self.assertEqual(result.preferences, {})

# ################################################################################################################################

    def test_union_with_none_is_optional(self) -> 'None':

        data = {
            'attributes': {'segment': 'Retail'},
        }

        result = self.api.from_dict(self.service, data, CustomerProfile)

        self.assertEqual(result.nickname, '')

# ################################################################################################################################

    def test_optional_bool_missing(self) -> 'None':

        data = {
            'attributes': {'segment': 'Retail'},
        }

        result = self.api.from_dict(self.service, data, CustomerProfile)

        self.assertIs(result.is_active, False)

# ################################################################################################################################

    def test_list_without_element_type_not_a_list(self) -> 'None':

        data = {
            'tags': {'name': 'Priority'},
        }

        with self.assertRaises(ElementIsNotAList) as cm:
            self.api.from_dict(self.service, data, TagList)

        self.assertEqual(cm.exception.reason, 'Element is not a list: /tags')

# ################################################################################################################################

    def test_clone_with_empty_list(self) -> 'None':

        data = {
            'number': 'INV-001',
            'lines': [],
        }

        invoice = self.api.from_dict(self.service, data, Invoice)
        clone = invoice.clone()

        self.assertIsNot(clone, invoice)
        self.assertEqual(clone.number, 'INV-001')
        self.assertEqual(clone.lines, [])

# ################################################################################################################################

    def test_subclass_has_fields_of_its_own(self) -> 'None':

        invoice_data = {
            'number': 'INV-001',
            'lines': [],
        }

        extended_data = {
            'number': 'INV-002',
            'lines': [],
            'currency': 'USD',
        }

        invoice = self.api.from_dict(self.service, invoice_data, Invoice)
        extended = self.api.from_dict(self.service, extended_data, ExtendedInvoice)

        self.assertEqual(invoice.number, 'INV-001')
        self.assertEqual(extended.currency, 'USD')

        with self.assertRaises(ElementMissing) as cm:
            self.api.from_dict(self.service, invoice_data, ExtendedInvoice)

        self.assertEqual(cm.exception.reason, 'Element missing: /currency')

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = main()

# ################################################################################################################################
# ################################################################################################################################
