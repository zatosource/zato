# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import socket
import subprocess
import time
from http.client import HTTPConnection, OK
from threading import Thread

# Zato
from zato.common.webapp.server import ModuleCtx as ServerCtx

# Live environment
from live_environment.quickstart import Host

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import anydict
    from dashboard_ctx import DashboardCtx

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # A static file of the Dashboard and the same path with one character percent-encoded
    Static_Path         = '/static/css/alerting.css'
    Static_Path_Encoded = '/static/css/%61lerting.css'

    # The endpoint that waits 3.3 seconds before it responds
    Slow_Path = '/zato/monitoring/dashboard/try/'

    # How long a client waits for any response
    Request_Timeout = 10.0

    # How much earlier or later than the idle timeout the server may close an idle connection
    Idle_Tolerance = 1.0
    Idle_Margin    = 5.0

    # How long after the slow request starts zato stop is invoked
    Stop_Delay = 1.0

    # How long zato stop and the drain may take
    Stop_Timeout = 60.0

# ################################################################################################################################
# ################################################################################################################################

def test_head_request_for_static_file_has_no_body(dashboard:'DashboardCtx') -> 'None':
    """ A HEAD request for a static file returns the content-length of the file and no body,
    and the GET request that follows on the same connection is parsed correctly.
    """
    connection = HTTPConnection(Host, dashboard.port, timeout=ModuleCtx.Request_Timeout)

    connection.request('HEAD', ModuleCtx.Static_Path)
    head_response = connection.getresponse()
    head_body = head_response.read()
    head_length = head_response.getheader('Content-Length')

    connection.request('GET', ModuleCtx.Static_Path)
    get_response = connection.getresponse()
    get_body = get_response.read()

    connection.close()

    assert head_response.status == OK
    assert get_response.status == OK

    assert head_body == b''
    assert len(get_body) > 0
    assert head_length == str(len(get_body))

# ################################################################################################################################

def test_percent_encoded_path_to_static_file_is_served(dashboard:'DashboardCtx') -> 'None':
    """ A percent-encoded path is decoded before routing, so it serves the same file as the plain path.
    """
    connection = HTTPConnection(Host, dashboard.port, timeout=ModuleCtx.Request_Timeout)

    connection.request('GET', ModuleCtx.Static_Path)
    plain_response = connection.getresponse()
    plain_body = plain_response.read()

    connection.request('GET', ModuleCtx.Static_Path_Encoded)
    encoded_response = connection.getresponse()
    encoded_body = encoded_response.read()

    connection.close()

    assert plain_response.status == OK
    assert encoded_response.status == OK
    assert encoded_body == plain_body

# ################################################################################################################################

def test_idle_connection_is_closed_after_idle_timeout(dashboard:'DashboardCtx') -> 'None':
    """ A connection that sends nothing is closed by the server once the idle timeout expires.
    """
    wait_timeout = ServerCtx.Idle_Timeout + ModuleCtx.Idle_Margin
    started = time.monotonic()

    with socket.create_connection((Host, dashboard.port), timeout=wait_timeout) as client_socket:
        data = client_socket.recv(1)

    elapsed = time.monotonic() - started

    assert data == b''
    assert elapsed >= ServerCtx.Idle_Timeout - ModuleCtx.Idle_Tolerance

# ################################################################################################################################

def test_stop_completes_request_in_progress(dashboard:'DashboardCtx') -> 'None':
    """ zato stop lets a request in progress complete, after which the Dashboard exits and removes its pid file.
    This test stops the Dashboard, so it runs last in the module.
    """
    result:'anydict' = {}

    def send_slow_request() -> 'None':
        connection = HTTPConnection(Host, dashboard.port, timeout=ModuleCtx.Stop_Timeout)
        connection.request('POST', ModuleCtx.Slow_Path)
        response = connection.getresponse()
        result['status'] = response.status
        result['body'] = response.read()
        connection.close()

    # The slow request is sent first ..
    request_thread = Thread(target=send_slow_request)
    request_thread.start()

    # .. the Dashboard is stopped while the request is in progress ..
    time.sleep(ModuleCtx.Stop_Delay)
    zato_bin = os.path.join(os.environ['ZATO_TEST_BASE_DIR'], 'code', 'bin', 'zato')
    _ = subprocess.run([zato_bin, 'stop', dashboard.dashboard_dir], check=True, timeout=ModuleCtx.Stop_Timeout)

    # .. the request completes ..
    request_thread.join(ModuleCtx.Stop_Timeout)

    # .. and the process exits.
    _ = dashboard.process.wait(timeout=ModuleCtx.Stop_Timeout)

    assert result['status'] == OK
    assert not os.path.exists(dashboard.pidfile_path)

# ################################################################################################################################
# ################################################################################################################################
