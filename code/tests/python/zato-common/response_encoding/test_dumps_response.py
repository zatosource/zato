# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import unittest
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

# BSON
from bson import ObjectId

# Zato
from zato.common.json_ import _default_handler, dumps_response
from zato.common.json_internal import handle_default
from zato.common.marshal_.api import Model
from zato.common.typing_ import datetimez

# ################################################################################################################################
# ################################################################################################################################

_object_id = '5f1e1a1a1a1a1a1a1a1a1a1a'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class Address(Model):
    street: str
    city: str

# ################################################################################################################################

@dataclass(init=False)
class Customer(Model):
    customer_id: int
    name: str
    address: Address

# ################################################################################################################################
# ################################################################################################################################

def _new_address() -> 'Address':
    out = Address()
    out.street = 'Main Street'
    out.city = 'Springfield'
    return out

# ################################################################################################################################

def _new_customer(customer_id:'int', name:'str') -> 'Customer':
    out = Customer()
    out.customer_id = customer_id
    out.name = name
    out.address = _new_address()
    return out

# ################################################################################################################################
# ################################################################################################################################

class TestDumpsResponseContainers(unittest.TestCase):
    """ Dicts, lists and tuples are serialized into compact UTF-8 JSON.
    """

    def test_dict_with_int_keys(self) -> 'None':
        out = dumps_response({1: 'John Smith', 2: 'Mary Johnson'})
        self.assertEqual(out, b'{"1":"John Smith","2":"Mary Johnson"}')

# ################################################################################################################################

    def test_nested_lists_and_tuples(self) -> 'None':
        out = dumps_response({'orders': [(1, 2), [3, (4, 5)]], 'total': (6,)})
        self.assertEqual(out, b'{"orders":[[1,2],[3,[4,5]]],"total":[6]}')

# ################################################################################################################################

    def test_non_ascii_text_is_utf8(self) -> 'None':
        out = dumps_response({'city': 'Zürich'})
        self.assertEqual(out, '{"city":"Zürich"}'.encode('utf8'))

# ################################################################################################################################

    def test_scalars(self) -> 'None':
        out = dumps_response([1, 1.5, True, None, 'active'])
        self.assertEqual(out, b'[1,1.5,true,null,"active"]')

# ################################################################################################################################
# ################################################################################################################################

class TestDumpsResponseModels(unittest.TestCase):
    """ Models are serialized directly, with no conversion to dicts first.
    """

    def test_model(self) -> 'None':
        out = dumps_response(_new_address())
        self.assertEqual(out, b'{"street":"Main Street","city":"Springfield"}')

# ################################################################################################################################

    def test_nested_model(self) -> 'None':
        out = dumps_response(_new_customer(1, 'John Smith'))
        expected = b'{"customer_id":1,"name":"John Smith","address":{"street":"Main Street","city":"Springfield"}}'
        self.assertEqual(out, expected)

# ################################################################################################################################

    def test_list_of_models(self) -> 'None':
        out = dumps_response([_new_customer(1, 'John Smith'), _new_customer(2, 'Mary Johnson')])

        first = b'{"customer_id":1,"name":"John Smith","address":{"street":"Main Street","city":"Springfield"}}'
        second = b'{"customer_id":2,"name":"Mary Johnson","address":{"street":"Main Street","city":"Springfield"}}'
        expected = b'[' + first + b',' + second + b']'

        self.assertEqual(out, expected)

# ################################################################################################################################

    def test_model_without_some_fields(self) -> 'None':
        customer = Customer()
        customer.customer_id = 1

        out = dumps_response(customer)
        self.assertEqual(out, b'{"customer_id":1}')

# ################################################################################################################################

    def test_model_under_handle_default(self) -> 'None':
        out = dumps_response(_new_address(), handle_default)
        self.assertEqual(out, b'{"street":"Main Street","city":"Springfield"}')

# ################################################################################################################################
# ################################################################################################################################

class TestDumpsResponseDefaultHandler(unittest.TestCase):
    """ Values that JSON has no type for go through the default handler of response bodies.
    """

    def test_decimal(self) -> 'None':
        out = dumps_response({'balance': Decimal('1250.75')})
        self.assertEqual(out, b'{"balance":"1250.75"}')

# ################################################################################################################################

    def test_date(self) -> 'None':
        out = dumps_response({'birth_date': date(1990, 5, 17)})
        self.assertEqual(out, b'{"birth_date":"1990-05-17"}')

# ################################################################################################################################

    def test_naive_datetime(self) -> 'None':
        out = dumps_response({'created': datetime(2026, 1, 2, 3, 4, 5)})
        self.assertEqual(out, b'{"created":"2026-01-02T03:04:05"}')

# ################################################################################################################################

    def test_naive_datetime_with_zone_is_utc(self) -> 'None':
        out = dumps_response({'created': datetimez(2026, 1, 2, 3, 4, 5)})
        self.assertEqual(out, b'{"created":"2026-01-02T03:04:05+00:00"}')

# ################################################################################################################################

    def test_aware_datetime(self) -> 'None':
        zone = timezone(timedelta(hours=2))
        out = dumps_response({'created': datetime(2026, 1, 2, 3, 4, 5, tzinfo=zone)})
        self.assertEqual(out, b'{"created":"2026-01-02T03:04:05+02:00"}')

# ################################################################################################################################

    def test_bytes(self) -> 'None':
        out = dumps_response({'document': b'Customer record accepted'})
        self.assertEqual(out, b'{"document":"Customer record accepted"}')

# ################################################################################################################################

    def test_object_id(self) -> 'None':
        out = dumps_response({'id': ObjectId(_object_id)})
        self.assertEqual(out, b'{"id":"ObjectId(5f1e1a1a1a1a1a1a1a1a1a1a)"}')

# ################################################################################################################################

    def test_default_handler_is_the_default(self) -> 'None':
        value = {'created': datetimez(2026, 1, 2, 3, 4, 5)}
        self.assertEqual(dumps_response(value), dumps_response(value, _default_handler))

# ################################################################################################################################
# ################################################################################################################################

class TestDumpsResponseHandleDefault(unittest.TestCase):
    """ The audit log serializes payloads with the default handler of internal JSON.
    """

    def test_decimal(self) -> 'None':
        out = dumps_response({'balance': Decimal('1250.75')}, handle_default)
        self.assertEqual(out, b'{"balance":"1250.75"}')

# ################################################################################################################################

    def test_date(self) -> 'None':
        out = dumps_response({'birth_date': date(1990, 5, 17)}, handle_default)
        self.assertEqual(out, b'{"birth_date":"1990-05-17"}')

# ################################################################################################################################

    def test_naive_datetime_with_zone_stays_naive(self) -> 'None':
        out = dumps_response({'created': datetimez(2026, 1, 2, 3, 4, 5)}, handle_default)
        self.assertEqual(out, b'{"created":"2026-01-02T03:04:05"}')

# ################################################################################################################################

    def test_aware_datetime(self) -> 'None':
        out = dumps_response({'created': datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)}, handle_default)
        self.assertEqual(out, b'{"created":"2026-01-02T03:04:05+00:00"}')

# ################################################################################################################################

    def test_bytes_are_rejected(self) -> 'None':
        with self.assertRaises(TypeError):
            _ = dumps_response({'document': b'Customer record accepted'}, handle_default)

# ################################################################################################################################

    def test_object_id_is_rejected(self) -> 'None':
        with self.assertRaises(TypeError):
            _ = dumps_response({'id': ObjectId(_object_id)}, handle_default)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = unittest.main()

# ################################################################################################################################
# ################################################################################################################################
