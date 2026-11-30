# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys
import tempfile
import time
from http.client import HTTPConnection, OK
from typing import Generator

_this_directory = os.path.dirname(__file__)

sys.path.insert(0, os.path.join(_this_directory, '..', '..', 'zato-common', 'lib'))

# pytest
import pytest  # noqa: E402

# Live environment
from live_environment.quickstart import Host, ZatoEnvironment  # noqa: E402

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    Directory_Prefix = 'zato-head-request-'
    Password_Prefix  = 'test.head-request'

    Service_File = 'test_head_request_service.py'
    Channel_File = 'test_head_request_channel.yaml'

    Channel_Path = '/test/http-server/head-request'

    # How long to wait for the imported channel to answer
    Ready_Timeout  = 60.0
    Ready_Interval = 0.5

    Request_Timeout = 10.0

    Content_Length_Header = 'Content-Length'

    Service_Source = """
from zato.server.service import Service

class HeadRequestService(Service):
    name = 'test.http-server.head-request'

    def handle(self) -> 'None':
        self.response.payload = '{"message": "This body is sent only in reply to GET"}'
        self.response.content_type = 'application/json'
"""

    Channel_Definitions = """
channel_rest:

  - name: test.http-server.head-request
    service: test.http-server.head-request
    url_path: /test/http-server/head-request
    data_format: json
"""

# ################################################################################################################################
# ################################################################################################################################

environment_gen = Generator[ZatoEnvironment, None, None]

# ################################################################################################################################
# ################################################################################################################################

def _wait_for_channel(server_port:'int') -> 'None':
    """ Waits until the imported channel answers a GET request with OK.
    """
    deadline = time.monotonic() + ModuleCtx.Ready_Timeout

    while time.monotonic() < deadline:

        connection = HTTPConnection(Host, server_port, timeout=ModuleCtx.Request_Timeout)
        connection.request('GET', ModuleCtx.Channel_Path)
        response = connection.getresponse()
        _ = response.read()
        connection.close()

        if response.status == OK:
            return

        time.sleep(ModuleCtx.Ready_Interval)

    raise Exception(f'Channel {ModuleCtx.Channel_Path} did not answer within {ModuleCtx.Ready_Timeout}s')

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='module')
def environment() -> 'environment_gen':
    """ A quickstart environment with a REST channel imported through enmasse.
    """
    directory = tempfile.mkdtemp(prefix=ModuleCtx.Directory_Prefix)
    out = ZatoEnvironment(directory, password_prefix=ModuleCtx.Password_Prefix)

    try:
        out.create()
        out.start({})

        out.deploy(ModuleCtx.Service_File, ModuleCtx.Service_Source)
        _ = out.import_yaml(ModuleCtx.Channel_File, ModuleCtx.Channel_Definitions)

        _wait_for_channel(out.server_port)

        yield out

    finally:
        out.stop()

# ################################################################################################################################
# ################################################################################################################################

def test_head_request_matches_get_without_body(environment:'ZatoEnvironment') -> 'None':
    """ A HEAD request to a REST channel returns the status and the content-length of the corresponding GET response,
    without a body, and the GET request that follows on the same connection is parsed correctly.
    """
    connection = HTTPConnection(Host, environment.server_port, timeout=ModuleCtx.Request_Timeout)

    connection.request('GET', ModuleCtx.Channel_Path)
    get_response = connection.getresponse()
    get_body = get_response.read()
    get_length = get_response.getheader(ModuleCtx.Content_Length_Header)

    connection.request('HEAD', ModuleCtx.Channel_Path)
    head_response = connection.getresponse()
    head_body = head_response.read()
    head_length = head_response.getheader(ModuleCtx.Content_Length_Header)

    connection.request('GET', ModuleCtx.Channel_Path)
    next_response = connection.getresponse()
    next_body = next_response.read()

    connection.close()

    assert get_response.status == OK
    assert head_response.status == OK
    assert next_response.status == OK

    assert len(get_body) > 0
    assert get_length == str(len(get_body))
    assert head_length == get_length

    assert head_body == b''
    assert next_body == get_body

# ################################################################################################################################
# ################################################################################################################################
