# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import unittest
from dataclasses import dataclass
from decimal import Decimal

# Zato
from zato.common.api import DATA_FORMAT
from zato.common.ext.bunch import Bunch
from zato.common.marshal_.api import Model
from zato.common.util.message import Message
from zato.server.connection.http_soap.channel import serialize_response_payload
from zato.server.reqresp.response import Response

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict

# ################################################################################################################################
# ################################################################################################################################

_test_cid = 'test-cid-0001'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class CustomerResponse(Model):
    customer_id: int
    name: str

# ################################################################################################################################

class DataclassOutputIO:
    """ The input and output declaration of a service whose output is a model.
    """
    is_dataclass = True
    has_output_declared = True

# ################################################################################################################################

class CustomerRecord:
    """ An object that serializes itself to a dict.
    """
    def to_dict(self) -> 'anydict':
        out = {'customer_id': 123}
        return out

# ################################################################################################################################

class CustomerDocument:
    """ An object that serializes itself to JSON.
    """
    def to_json(self) -> 'str':
        out = '{"customer_id":123}'
        return out

# ################################################################################################################################

class CustomerAccount:
    """ An object that cannot be serialized without an output declaration.
    """
    def __init__(self, is_open:'bool') -> 'None':
        self.is_open = is_open

    def __bool__(self) -> 'bool':
        return self.is_open

    def __str__(self) -> 'str':
        return 'CustomerAccount'

# ################################################################################################################################
# ################################################################################################################################

def _new_response(data_format:'str'=DATA_FORMAT.JSON) -> 'Response':
    out = Response()
    out.init(_test_cid, None, data_format)
    return out

# ################################################################################################################################

def _new_customer() -> 'CustomerResponse':
    out = CustomerResponse()
    out.customer_id = 123
    out.name = 'John Smith'
    return out

# ################################################################################################################################
# ################################################################################################################################

class TestResponseDefaults(unittest.TestCase):
    """ A new response has an empty payload, the status 200 OK and the default content type.
    """

    def test_new_response(self) -> 'None':
        response = Response()

        self.assertEqual(response.payload_kind, 'unset')
        self.assertEqual(response.payload, '')
        self.assertEqual(len(response), 0)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.status_message, 'OK')
        self.assertEqual(response.result, 'ZATO_OK')
        self.assertEqual(response.headers, {})
        self.assertEqual(response.content_type, 'text/plain')
        self.assertFalse(response.content_type_changed)
        self.assertFalse(response.has_io_output)
        self.assertFalse(response.payload_vivified)

# ################################################################################################################################

    def test_content_type_change_is_recorded(self) -> 'None':
        response = Response()
        response.content_type = 'application/xml'

        self.assertEqual(response.content_type, 'application/xml')
        self.assertTrue(response.content_type_changed)

# ################################################################################################################################
# ################################################################################################################################

class TestResponseLazyMessage(unittest.TestCase):
    """ A service without declarations receives a free-form message on the first read of its payload.
    """

    def test_message_is_created_on_first_read(self) -> 'None':
        response = _new_response()
        self.assertEqual(response.payload_kind, 'pending_message')

        payload = response.payload

        self.assertIsInstance(payload, Message)
        self.assertEqual(response.payload_kind, 'message')
        self.assertIs(response.payload, payload)

# ################################################################################################################################

    def test_raw_payload_creates_no_message(self) -> 'None':
        response = _new_response()

        self.assertEqual(response.raw_payload(), '')
        self.assertEqual(response.payload_kind, 'pending_message')

# ################################################################################################################################
# ################################################################################################################################

class TestResponseFastPath(unittest.TestCase):
    """ The common types are stored as they are assigned, with their kinds.
    """

    def _assert_stored(self, value:'any_', kind:'str') -> 'None':
        response = _new_response()
        response.payload = value

        self.assertIs(response.payload, value)
        self.assertEqual(response.payload_kind, kind)

# ################################################################################################################################

    def test_dict(self) -> 'None':
        self._assert_stored({'customer_id': 123}, 'dict')

# ################################################################################################################################

    def test_list(self) -> 'None':
        self._assert_stored([{'customer_id': 123}], 'list')

# ################################################################################################################################

    def test_tuple(self) -> 'None':
        self._assert_stored(({'customer_id': 123},), 'list')

# ################################################################################################################################

    def test_text(self) -> 'None':
        self._assert_stored('Customer record accepted', 'text')

# ################################################################################################################################

    def test_bytes(self) -> 'None':
        self._assert_stored(b'Customer record accepted', 'bytes')

# ################################################################################################################################

    def test_scalars(self) -> 'None':
        self._assert_stored(123, 'scalar')
        self._assert_stored(1.5, 'scalar')
        self._assert_stored(True, 'scalar')

# ################################################################################################################################

    def test_falsy_values_are_stored(self) -> 'None':
        self._assert_stored({}, 'dict')
        self._assert_stored('', 'text')
        self._assert_stored(0, 'scalar')

# ################################################################################################################################
# ################################################################################################################################

class TestResponseOtherTypes(unittest.TestCase):
    """ Other types are stored according to the class of their type.
    """

    def test_dict_subclass(self) -> 'None':
        response = _new_response()
        value = Bunch(customer_id=123)
        response.payload = value

        self.assertIs(response.payload, value)
        self.assertEqual(response.payload_kind, 'dict')

# ################################################################################################################################

    def test_message(self) -> 'None':
        response = _new_response()
        value = Message()
        value.customer_id = 123
        response.payload = value

        self.assertIs(response.payload, value)
        self.assertEqual(response.payload_kind, 'message')

# ################################################################################################################################

    def test_iterator(self) -> 'None':
        response = _new_response()
        value = iter([b'first', b'second'])
        response.payload = value

        self.assertIs(response.payload, value)
        self.assertEqual(response.payload_kind, 'iterator')

# ################################################################################################################################

    def test_decimal(self) -> 'None':
        response = _new_response()
        value = Decimal('1250.75')
        response.payload = value

        self.assertIs(response.payload, value)
        self.assertEqual(response.payload_kind, 'other')

# ################################################################################################################################

    def test_object_with_to_dict(self) -> 'None':
        response = _new_response()
        response.payload = CustomerRecord()

        self.assertEqual(response.payload, {'customer_id': 123})
        self.assertEqual(response.payload_kind, 'other')

# ################################################################################################################################

    def test_object_with_to_json(self) -> 'None':
        response = _new_response()
        response.payload = CustomerDocument()

        self.assertEqual(response.payload, '{"customer_id":123}')
        self.assertEqual(response.payload_kind, 'other')

# ################################################################################################################################

    def test_unsupported_object_is_rejected(self) -> 'None':
        response = _new_response()

        with self.assertRaises(Exception) as context:
            response.payload = CustomerAccount(True)

        self.assertEqual(str(context.exception), 'Cannot serialise value without I/O output declaration (CustomerAccount)')

# ################################################################################################################################

    def test_falsy_unsupported_object_is_not_assigned(self) -> 'None':
        response = _new_response()
        response.payload = {'customer_id': 123}
        response.payload = CustomerAccount(False)

        self.assertEqual(response.payload, {'customer_id': 123})
        self.assertEqual(response.payload_kind, 'dict')

# ################################################################################################################################

    def test_same_type_assigned_twice(self) -> 'None':
        first = _new_response()
        first.payload = CustomerRecord()

        second = _new_response()
        second.payload = CustomerRecord()

        self.assertEqual(first.payload, second.payload)

# ################################################################################################################################
# ################################################################################################################################

class TestResponseModel(unittest.TestCase):
    """ A model under the JSON data format is read back as a dict and serialized as the model itself.
    """

    def test_model_under_json_is_read_as_dict(self) -> 'None':
        response = _new_response()
        customer = _new_customer()
        response.payload = customer

        self.assertEqual(response.payload_kind, 'model_as_dict')
        self.assertIs(response.raw_payload(), customer)

        payload = response.payload

        self.assertEqual(payload, {'customer_id': 123, 'name': 'John Smith'})
        self.assertEqual(response.payload_kind, 'dict')
        self.assertIs(response.payload, payload)

# ################################################################################################################################

    def test_model_under_dict_format_is_kept(self) -> 'None':
        response = _new_response(DATA_FORMAT.DICT)
        customer = _new_customer()
        response.payload = customer

        self.assertIs(response.payload, customer)
        self.assertEqual(response.payload_kind, 'model')

# ################################################################################################################################

    def test_model_is_serialized_in_its_state_at_serialization(self) -> 'None':
        response = _new_response()
        customer = _new_customer()
        response.payload = customer

        customer.name = 'Mary Johnson'

        body = serialize_response_payload(response.raw_payload(), DATA_FORMAT.JSON)
        self.assertEqual(body, b'{"customer_id":123,"name":"Mary Johnson"}')

# ################################################################################################################################
# ################################################################################################################################

class TestResponseVivification(unittest.TestCase):
    """ A service with an output model receives an instance of the model on the first read of its payload.
    """

    def _new_response(self) -> 'Response':
        out = Response()
        out.init(_test_cid, DataclassOutputIO(), DATA_FORMAT.JSON, CustomerResponse)
        return out

# ################################################################################################################################

    def test_model_is_created_on_first_read(self) -> 'None':
        response = self._new_response()
        self.assertFalse(response.payload_vivified)

        payload = response.payload

        self.assertIsInstance(payload, CustomerResponse)
        self.assertTrue(response.payload_vivified)
        self.assertEqual(response.payload_kind, 'model')
        self.assertIs(response.payload, payload)

# ################################################################################################################################

    def test_assignment_ends_vivification(self) -> 'None':
        response = self._new_response()
        _ = response.payload

        response.payload = {'customer_id': 123}

        self.assertFalse(response.payload_vivified)
        self.assertEqual(response.payload, {'customer_id': 123})

# ################################################################################################################################

    def test_output_that_is_not_a_model_class_is_not_created(self) -> 'None':
        response = Response()
        response.init(_test_cid, DataclassOutputIO(), DATA_FORMAT.JSON, list[CustomerResponse])

        self.assertEqual(response.payload, '')
        self.assertFalse(response.payload_vivified)

# ################################################################################################################################
# ################################################################################################################################

class TestResponsePublicAttributes(unittest.TestCase):
    """ The channel and the configuration process work with the response through its public attributes.
    """

    def test_has_io_output_is_writable(self) -> 'None':
        response = _new_response()
        response.has_io_output = True
        self.assertTrue(response.has_io_output)

        response.has_io_output = False
        response.payload = {'customer_id': 123}

        self.assertEqual(response.payload, {'customer_id': 123})

# ################################################################################################################################

    def test_set_encoded(self) -> 'None':
        response = Response()
        response.init(_test_cid, DataclassOutputIO(), DATA_FORMAT.JSON, CustomerResponse)
        _ = response.payload

        response.set_encoded(b'{"customer_id":123}')

        self.assertEqual(response.payload, b'{"customer_id":123}')
        self.assertEqual(response.payload_kind, 'encoded')
        self.assertFalse(response.payload_vivified)

# ################################################################################################################################

    def test_len(self) -> 'None':
        response = _new_response()
        response.payload = [1, 2, 3]
        self.assertEqual(len(response), 3)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = unittest.main()

# ################################################################################################################################
# ################################################################################################################################
