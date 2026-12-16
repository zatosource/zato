# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import sys

# Zato
from wsgi_request import make_handler, make_request, ServerCtx

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist, callable_

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:
    OK_Status = '200 OK'
    No_Headers:'anylist' = []

# ################################################################################################################################
# ################################################################################################################################

class EnvironCapture:
    """ A WSGI application that stores the environ of the last request and the body that it read from wsgi.input.
    """
    def __init__(self) -> 'None':
        self.environ:'anydict' = {}
        self.body = b''

    def __call__(self, environ:'anydict', start_response:'callable_') -> 'any_':
        self.environ = environ
        self.body = environ['wsgi.input'].read()
        _ = start_response(ModuleCtx.OK_Status, ModuleCtx.No_Headers)
        return [b'']

# ################################################################################################################################
# ################################################################################################################################

def test_pep_3333_keys() -> 'None':
    """ The environ contains the keys that PEP 3333 requires, with the values of a single-process server behind a proxy.
    """
    application = EnvironCapture()
    handler = make_handler(application)

    request = make_request('GET', '/zato/?cluster=1', b'', {})
    _ = handler.handle(request)

    environ = application.environ

    assert environ['REQUEST_METHOD'] == 'GET'
    assert environ['SCRIPT_NAME'] == ''
    assert environ['PATH_INFO'] == '/zato/'
    assert environ['QUERY_STRING'] == 'cluster=1'
    assert environ['SERVER_NAME'] == ServerCtx.Server_Name
    assert environ['SERVER_PORT'] == str(ServerCtx.Server_Port)
    assert environ['SERVER_PROTOCOL'] == ServerCtx.Server_Protocol

    assert environ['wsgi.version'] == (1, 0)
    assert environ['wsgi.url_scheme'] == 'http'
    assert environ['wsgi.errors'] is sys.stderr
    assert environ['wsgi.multithread'] is True
    assert environ['wsgi.multiprocess'] is False
    assert environ['wsgi.run_once'] is False

# ################################################################################################################################

def test_percent_encoded_path_is_decoded() -> 'None':
    """ PATH_INFO is decoded from its percent-encoded form, while the query string is passed as received.
    """
    application = EnvironCapture()
    handler = make_handler(application)

    request = make_request('GET', '/static/css/%61lerting%20file.css?name=a%20b', b'', {})
    _ = handler.handle(request)

    assert application.environ['PATH_INFO'] == '/static/css/alerting file.css'
    assert application.environ['QUERY_STRING'] == 'name=a%20b'

# ################################################################################################################################

def test_non_ascii_path_is_latin_1() -> 'None':
    """ The bytes of a decoded path are stored as a latin-1 string, which the application re-encodes to obtain them.
    """
    application = EnvironCapture()
    handler = make_handler(application)

    request = make_request('GET', '/caf%C3%A9', b'', {})
    _ = handler.handle(request)

    path_info = application.environ['PATH_INFO']

    assert path_info == '/caf\u00c3\u00a9'
    assert path_info.encode('latin-1').decode('utf-8') == '/caf\u00e9'

# ################################################################################################################################

def test_body_is_read_from_wsgi_input() -> 'None':
    """ The body of the request is read through wsgi.input, and the content headers are passed under their CGI names.
    """
    application = EnvironCapture()
    handler = make_handler(application)

    body = b'{"name": "zato"}'
    headers = {'CONTENT_TYPE': 'application/json', 'CONTENT_LENGTH': str(len(body))}

    request = make_request('POST', '/zato/service/invoke/', body, headers)
    _ = handler.handle(request)

    assert application.body == body
    assert application.environ['CONTENT_TYPE'] == 'application/json'
    assert application.environ['CONTENT_LENGTH'] == str(len(body))

# ################################################################################################################################
# ################################################################################################################################
