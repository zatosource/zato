# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.test.expected_records import expected_records

# This suite
from wsgi_request import make_handler, make_request, ServerCtx

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist, byteslist, callable_

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:
    OK_Status    = '200 OK'
    Error_Status = '500 Internal Server Error'

    Server_Header       = 'Server'
    Application_Server  = 'Apache'
    Content_Type_Header = ('Content-Type', 'text/plain')

    # The logger that reports the exceptions of applications
    Server_Logger_Name = 'zato.common.webapp.server'

# ################################################################################################################################
# ################################################################################################################################

class ClosingBody:
    """ An iterable result of an application that records whether close was called.
    """
    def __init__(self, chunks:'byteslist') -> 'None':
        self.chunks = chunks
        self.is_closed = False

    def __iter__(self) -> 'any_':
        return iter(self.chunks)

    def close(self) -> 'None':
        self.is_closed = True

# ################################################################################################################################
# ################################################################################################################################

def _get_request() -> 'anydict':
    out = make_request('GET', '/zato/', b'', {})
    return out

# ################################################################################################################################

def _get_server_values(headers:'anylist') -> 'anylist':
    """ Returns the values of all the Server headers of a response, in any letter case.
    """
    out:'anylist' = []

    for name, value in headers:
        if name.lower() == ModuleCtx.Server_Header.lower():
            out.append(value)

    return out

# ################################################################################################################################
# ################################################################################################################################

def test_two_set_cookie_pairs() -> 'None':
    """ Two Set-Cookie headers of the application are returned as two pairs, in their original order.
    """
    application_headers = [
        ModuleCtx.Content_Type_Header,
        ('Set-Cookie', 'sessionid=abc; HttpOnly'),
        ('Set-Cookie', 'csrftoken=def'),
    ]

    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        _ = start_response(ModuleCtx.OK_Status, application_headers)
        return [b'']

    handler = make_handler(application)
    _, headers, _ = handler.handle(_get_request())

    set_cookie_values:'anylist' = []

    for name, value in headers:
        if name == 'Set-Cookie':
            set_cookie_values.append(value)

    assert set_cookie_values == ['sessionid=abc; HttpOnly', 'csrftoken=def']

# ################################################################################################################################

def test_list_body_is_joined() -> 'None':
    """ A list body is joined into bytes, preceded by what the application wrote through the write callable.
    """
    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        write = start_response(ModuleCtx.OK_Status, [ModuleCtx.Content_Type_Header])
        write(b'ab')
        return [b'cd', b'ef']

    handler = make_handler(application)
    status, _, body = handler.handle(_get_request())

    assert status == ModuleCtx.OK_Status
    assert body == b'abcdef'
    assert handler.in_progress == 0

# ################################################################################################################################

def test_iterator_body_is_closed() -> 'None':
    """ An iterable body is returned as an iterator, and closing it calls close of the application result.
    """
    result = ClosingBody([b'first', b'second'])

    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        _ = start_response(ModuleCtx.OK_Status, [ModuleCtx.Content_Type_Header])
        return result

    handler = make_handler(application)
    status, _, body = handler.handle(_get_request())

    # The request is in progress until the server closes the body ..
    assert status == ModuleCtx.OK_Status
    assert handler.in_progress == 1
    assert not result.is_closed

    chunks = list(body)
    body.close()

    # .. and the result is closed afterwards.
    assert chunks == [b'first', b'second']
    assert result.is_closed
    assert handler.in_progress == 0

# ################################################################################################################################

@expected_records(ModuleCtx.Server_Logger_Name)
def test_exception_returns_500() -> 'None':
    """ An exception of the application is answered with a 500 and an empty body.
    """
    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        raise Exception('Application error')

    handler = make_handler(application)
    status, headers, body = handler.handle(_get_request())

    assert status == ModuleCtx.Error_Status
    assert body == b''
    assert _get_server_values(headers) == [ServerCtx.Server_Software]
    assert handler.in_progress == 0

# ################################################################################################################################

@expected_records(ModuleCtx.Server_Logger_Name)
def test_result_is_closed_on_error() -> 'None':
    """ A result returned without a call to start_response is closed and the response is a 500.
    """
    result = ClosingBody([b'unused'])

    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        return result

    handler = make_handler(application)
    status, _, body = handler.handle(_get_request())

    assert status == ModuleCtx.Error_Status
    assert body == b''
    assert result.is_closed
    assert handler.in_progress == 0

# ################################################################################################################################

def test_server_header_added_when_missing() -> 'None':
    """ The Server header is added with the value of the handler when the application does not set one.
    """
    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        _ = start_response(ModuleCtx.OK_Status, [ModuleCtx.Content_Type_Header])
        return [b'']

    handler = make_handler(application)
    _, headers, _ = handler.handle(_get_request())

    assert _get_server_values(headers) == [ServerCtx.Server_Software]

# ################################################################################################################################

def test_server_header_kept_when_present() -> 'None':
    """ The Server header of the application, in any letter case, is kept and no other one is added.
    """
    def application(environ:'anydict', start_response:'callable_') -> 'any_':
        _ = start_response(ModuleCtx.OK_Status, [('server', ModuleCtx.Application_Server)])
        return [b'']

    handler = make_handler(application)
    _, headers, _ = handler.handle(_get_request())

    assert _get_server_values(headers) == [ModuleCtx.Application_Server]

# ################################################################################################################################
# ################################################################################################################################
