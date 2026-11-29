# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import atexit
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.client import FOUND, OK
from urllib.request import Request, urlopen

# pytest
import pytest

# PyYAML
import yaml

# Zato
from zato.common.api import CONNECTION, URL_TYPE
from zato.common.crypto.api import CryptoManager
from zato.common.json_internal import dumps, loads
from zato.common.test.process_util import kill_process_tree
from zato.common.test.zato_database import isolated_database_env

# The parent directory's helpers - the same lib the main Playwright conftest uses
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))

from cleanup_refs import cleanup_refs as _cleanup_refs
from process_output import ModuleCtx as Process_Output_Ctx, stream_output

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from client import ZatoClient
    from zato.common.typing_ import any_, anydict, anylist, strlist

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger('zato.test.playwright.api_portal')

_Zato_Base = os.environ['ZATO_TEST_BASE_DIR']
_Zato_Bin  = os.path.join(_Zato_Base, 'code', 'bin', 'zato')
_Zato_Py   = os.path.join(_Zato_Base, 'code', 'bin', 'py')

_Password = 'test.dashboard.openapi.' + CryptoManager.generate_hex_string()

_Server_Wait_Timeout = 120
_Quickstart_Timeout  = 180
_Enmasse_Timeout     = 120
_Ping_Poll_Interval  = 0.5
_Kill_Timeout        = 5

# How long enmasse waits for the fixture services to finish deploying, in seconds
_Missing_Wait_Time = '15'

# The channels the suite's tests operate on, inactive except for the prestarted one
_Channels_File = os.path.join(os.path.dirname(__file__), 'fixtures', 'channels.yaml')

# A channel without is_active in the channels file is created active, the same as enmasse creates it
_Default_Is_Active = True

# The server reports each endpoint that the reset of the channels removes from its document as a breaking change
_Reset_Expected_Record = 'OpenAPI breaking change:'

# Every process spawned by the fixture registers here so the atexit hook below can kill
# them all even if Ctrl-C arrives in the middle of setup, before the fixture's own teardown runs.
_processes_to_kill:'list' = []

# The fragments of the records that the current test expects in the output of the processes
_expected_records:'strlist' = []

def _cleanup_at_exit() -> 'None':
    for process in _processes_to_kill:
        kill_process_tree(process)

_ = atexit.register(_cleanup_at_exit)

# ################################################################################################################################
# ################################################################################################################################

def _load_channel_baseline() -> 'anylist':
    """ Returns the channels of the suite as the channels file defines them.
    """
    with open(_Channels_File, encoding='utf-8') as channels_file:
        config = yaml.safe_load(channels_file)

    out = config['channel_rest']
    return out

# ################################################################################################################################
# ################################################################################################################################

def _find_free_port() -> 'int':
    """ Binds to an ephemeral port and returns its number.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp_socket:
        tcp_socket.bind(('127.0.0.1', 0))
        address = tcp_socket.getsockname()
        out = address[1]

    return out

# ################################################################################################################################

def _wait_for_tcp(port:'int') -> 'None':
    """ Polls a TCP port until it accepts connections, or raises after timeout.
    """
    deadline = time.monotonic() + _Server_Wait_Timeout

    while time.monotonic() < deadline:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=1):
                return
        except OSError:
            time.sleep(_Ping_Poll_Interval)

    raise Exception(f'Port {port} did not accept connections within {_Server_Wait_Timeout}s')

# ################################################################################################################################

def _wait_for_http(url:'str') -> 'None':
    """ Polls an HTTP endpoint until it returns 200 or 302, or raises after timeout.
    """
    deadline = time.monotonic() + _Server_Wait_Timeout

    while time.monotonic() < deadline:
        try:
            request = Request(url, method='GET')
            with urlopen(request, timeout=_Kill_Timeout) as response:
                if response.status in (OK, FOUND):
                    return
        except Exception:
            pass

        time.sleep(_Ping_Poll_Interval)

    raise Exception(f'{url} did not respond within {_Server_Wait_Timeout}s')

# ################################################################################################################################

def _stream_output(process:'any_', label:'str', time_reference:'float') -> 'None':
    """ Streams subprocess stdout to the test console with timing information, marking the records
    that the current test declared as expected.
    """
    stream_output(process, label, time_reference, Process_Output_Ctx.No_Ready_Marker, threading.Event(), _expected_records)

# ################################################################################################################################

def _start_streaming(process:'any_', label:'str', time_reference:'float') -> 'None':
    """ Starts a daemon thread that streams a subprocess's output with the given label.
    """
    thread = threading.Thread(target=_stream_output, args=(process, label, time_reference), daemon=True)
    thread.start()

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def zato_dashboard() -> 'any_':
    """ Session-scoped fixture with a self-contained quickstart environment - server, dashboard,
    a dedicated Redis and the API portal process, with the suite's channels imported through enmasse.
    This overrides the fixture of the same name from the parent directory's conftest
    for the tests in this directory.
    """
    # The Zato database of the environment is a new PostgreSQL database, which every process of the environment
    # selects through the Zato_Database_* variables of this process.
    with isolated_database_env():
        yield from _run_zato_dashboard()

# ################################################################################################################################

def _run_zato_dashboard() -> 'any_':
    """ Creates and starts the environment of zato_dashboard, yields its details and stops it afterwards.
    """
    time_start = time.monotonic()

    server_port    = _find_free_port()
    dashboard_port = _find_free_port()
    broker_port    = _find_free_port()
    redis_port     = _find_free_port()
    portal_port    = _find_free_port()

    temporary_dir = tempfile.mkdtemp(prefix='zato_playwright_api_portal_test_')

    # The portal and the server exchange messages over Redis Streams under this prefix -
    # both processes must read the same value, so it is computed once here.
    stream_prefix = 'zato:openapi:test:' + CryptoManager.generate_hex_string()

    # .. 0) start a dedicated Redis instance on its own port so the portal streams never cross
    # paths with any other environment on this machine, and wait until it accepts connections ..

    redis_process = subprocess.Popen(
        ['redis-server', '--port', str(redis_port), '--save', '', '--appendonly', 'no'],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _processes_to_kill.append(redis_process)

    _wait_for_tcp(redis_port)
    logger.info(f'[TIMING] redis ready: {time.monotonic() - time_start:.1f}s')

    # .. 1) create a quickstart environment with both server and dashboard, pointing
    # it at our Redis so the server-side portal listener connects there too ..

    quickstart_env = os.environ.copy()
    _ = quickstart_env.pop('COVERAGE_PROCESS_START', None)

    quickstart_command = [
        _Zato_Bin, 'quickstart', 'create', temporary_dir,
        '--password', _Password,
        '--server-api-client-for-scheduler-password', _Password,
        '--no-scheduler',
        '--redis-host', '127.0.0.1',
        '--redis-port', str(redis_port),
    ]

    result = subprocess.run(quickstart_command, capture_output=True, text=True,
        timeout=_Quickstart_Timeout, env=quickstart_env)

    if result.returncode != 0:
        raise Exception(f'quickstart create failed:\nstdout: {result.stdout}\nstderr: {result.stderr}')

    logger.info(f'[TIMING] quickstart create: {time.monotonic() - time_start:.1f}s')

    # .. 2) patch server.conf to bind on our dynamic port ..

    server_dir = os.path.join(temporary_dir, 'server1')
    server_config_path = os.path.join(server_dir, 'config', 'repo', 'server.conf')

    with open(server_config_path, 'r') as server_config_file:
        server_config_content = server_config_file.read()

    server_config_content = re.sub(
        r'^(bind\s*=\s*)\S+',
        f'\\g<1>0.0.0.0:{server_port}',
        server_config_content,
        flags=re.MULTILINE,
    )

    with open(server_config_path, 'w') as server_config_file:
        _ = server_config_file.write(server_config_content)

    # .. 3) patch web-admin.conf to use our dashboard port ..

    dashboard_dir = os.path.join(temporary_dir, 'web-admin')
    dashboard_config_path = os.path.join(dashboard_dir, 'config', 'repo', 'web-admin.conf')

    with open(dashboard_config_path, 'r') as config_file:
        dashboard_config = loads(config_file.read())

    dashboard_config['host'] = '127.0.0.1'
    dashboard_config['port'] = dashboard_port

    with open(dashboard_config_path, 'w') as config_file:
        _ = config_file.write(dumps(dashboard_config))

    # .. 4) copy this suite's fixture services into the pickup directory so they deploy during
    # server boot, with no hot-deployment wait ..

    fixtures_services_dir = os.path.join(os.path.dirname(__file__), 'fixtures', 'services')
    pickup_services_dir = os.path.join(server_dir, 'pickup', 'incoming', 'services')

    os.makedirs(pickup_services_dir, exist_ok=True)

    for file_name in os.listdir(fixtures_services_dir):
        if file_name.endswith('.py'):
            source_path = os.path.join(fixtures_services_dir, file_name)
            _ = shutil.copy(source_path, pickup_services_dir)
            logger.info('[FIXTURES] copied %s to %s', file_name, pickup_services_dir)

    # .. 5) start the server with the portal stream environment ..

    server_env = os.environ.copy()
    server_env['Zato_Config_Bind_Port'] = str(server_port)
    server_env['Zato_Broker_HTTP_Port'] = str(broker_port)

    # The queue bridge listeners must use this session's dedicated Redis too - otherwise they poll
    # the shared default one, where any other session's quickstart create wipes the zato:* keys.
    server_env['Zato_Queue_Bridge_Redis_Port'] = str(redis_port)

    server_env['Zato_OpenAPI_Stream_Prefix'] = stream_prefix
    _ = server_env.pop('COVERAGE_PROCESS_START', None)

    server_process = subprocess.Popen(
        [_Zato_Bin, 'start', server_dir, '--fg'],
        env=server_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _processes_to_kill.append(server_process)

    time_after_server_start = time.monotonic()
    _start_streaming(server_process, 'SERVER', time_after_server_start)

    # .. 6) start the dashboard ..

    dashboard_env = os.environ.copy()
    _ = dashboard_env.pop('COVERAGE_PROCESS_START', None)
    dashboard_env['Zato_Server_Address'] = f'http://127.0.0.1:{server_port}'
    dashboard_env['Zato_Server_Dir'] = server_dir

    dashboard_process = subprocess.Popen(
        [_Zato_Bin, 'start', dashboard_dir, '--fg'],
        env=dashboard_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _processes_to_kill.append(dashboard_process)

    _start_streaming(dashboard_process, 'DASHBOARD', time_after_server_start)

    # .. 7) start the API portal, pointing it at the same Redis and stream prefix as the server ..

    portal_env = os.environ.copy()
    _ = portal_env.pop('COVERAGE_PROCESS_START', None)
    portal_env['Zato_API_Portal_Host'] = '127.0.0.1'
    portal_env['Zato_API_Portal_Port'] = str(portal_port)
    portal_env['Zato_OpenAPI_Redis_Host'] = '127.0.0.1'
    portal_env['Zato_OpenAPI_Redis_Port'] = str(redis_port)
    portal_env['Zato_OpenAPI_Stream_Prefix'] = stream_prefix

    portal_process = subprocess.Popen(
        [_Zato_Py, '-m', 'zato.openapi.app.run'],
        env=portal_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _processes_to_kill.append(portal_process)

    _start_streaming(portal_process, 'PORTAL', time_after_server_start)

    # .. 8) wait for everything to be ready ..

    host = '127.0.0.1'

    try:
        _wait_for_http(f'http://{host}:{server_port}/zato/ping')
        logger.info(f'[TIMING] server ready: {time.monotonic() - time_after_server_start:.1f}s')

        _wait_for_http(f'http://{host}:{dashboard_port}/accounts/login/')
        logger.info(f'[TIMING] dashboard ready: {time.monotonic() - time_after_server_start:.1f}s')

        _wait_for_http(f'http://{host}:{portal_port}/login')
        logger.info(f'[TIMING] portal ready: {time.monotonic() - time_after_server_start:.1f}s')

    except Exception:
        logger.error('Components did not become ready, stdout was streamed above')
        kill_process_tree(server_process)
        kill_process_tree(dashboard_process)
        kill_process_tree(portal_process)
        kill_process_tree(redis_process)
        raise

    # .. 9) import the channels the tests operate on ..

    enmasse_env = os.environ.copy()
    _ = enmasse_env.pop('COVERAGE_PROCESS_START', None)

    enmasse_command = [
        _Zato_Bin, 'enmasse', server_dir,
        '--verbose',
        '--import',
        '--input', _Channels_File,
        '--missing-wait-time', _Missing_Wait_Time,
    ]

    result = subprocess.run(enmasse_command, capture_output=True, text=True, timeout=_Enmasse_Timeout, env=enmasse_env)

    if result.returncode != 0:
        kill_process_tree(server_process)
        kill_process_tree(dashboard_process)
        kill_process_tree(portal_process)
        kill_process_tree(redis_process)
        raise Exception(f'enmasse import failed:\nstdout: {result.stdout}\nstderr: {result.stderr}')

    logger.info(f'[TIMING] enmasse import: {time.monotonic() - time_after_server_start:.1f}s')

    # .. 10) start the file pickup listener so hot-deployments through the pickup directory work ..

    listener_env = os.environ.copy()
    listener_env['Zato_Config_Bind_Port'] = str(server_port)
    listener_env['Zato_Web_Admin_Repo_Dir'] = os.path.join(dashboard_dir, 'config', 'repo')
    listener_env['Zato_Server_Dir'] = server_dir
    _ = listener_env.pop('COVERAGE_PROCESS_START', None)

    listener_process = subprocess.Popen(
        ['make', 'listener'],
        cwd=_Zato_Base,
        env=listener_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _processes_to_kill.append(listener_process)

    _start_streaming(listener_process, 'LISTENER', time_after_server_start)

    yield {
        'expected_records': _expected_records,
        'host': host,
        'server_port': server_port,
        'dashboard_port': dashboard_port,
        'dashboard_url': f'http://{host}:{dashboard_port}',
        'portal_port': portal_port,
        'portal_url': f'http://{host}:{portal_port}',
        'password': _Password,
        'server_dir': server_dir,
        'dashboard_dir': dashboard_dir,
        'temporary_dir': temporary_dir,
        'server_process': server_process,
        'dashboard_process': dashboard_process,
        'portal_process': portal_process,
        'listener_process': listener_process,
        'redis_process': redis_process,
        'redis_port': redis_port,
    }

    # .. teardown: stop everything ..
    kill_process_tree(listener_process)
    kill_process_tree(portal_process)
    kill_process_tree(server_process)
    kill_process_tree(dashboard_process)
    kill_process_tree(redis_process)

    # .. and remove the temporary directory only if all tests passed.
    if _cleanup_refs.get('has_failures'):
        logger.info('[TEARDOWN] Keeping temporary directory for debugging: %s', temporary_dir)
    elif os.path.isdir(temporary_dir):
        shutil.rmtree(temporary_dir, ignore_errors=True)

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(autouse=True)
def channel_baseline(api_client:'ZatoClient', zato_dashboard:'anydict') -> 'any_':
    """ Returns each channel of the suite to its definition in the channels file before each test, without security,
    so that no test depends on the state of the channels that another test left behind.
    """
    expected_records:'strlist' = zato_dashboard['expected_records']

    # The output of the processes is read in the background, so the breaking changes of the reset
    # remain expected for the duration of the test, whose own ones the check of the log files still reports ..
    expected_records.append(_Reset_Expected_Record)

    for channel in _load_channel_baseline():

        if 'is_active' in channel:
            is_active = channel['is_active']
        else:
            is_active = _Default_Is_Active

        current = api_client.invoke('zato.http-soap.get', {'name': channel['name']})

        # .. an edit without a security_id leaves the channel without security ..
        _ = api_client.invoke('zato.http-soap.edit', {
            'id': current['id'],
            'name': channel['name'],
            'url_path': channel['url_path'],
            'connection': CONNECTION.CHANNEL,
            'transport': URL_TYPE.PLAIN_HTTP,
            'service': channel['service'],
            'data_format': channel['data_format'],
            'is_active': is_active,
            'should_include_in_openapi': channel['should_include_in_openapi'],
        })

    yield

    expected_records.remove(_Reset_Expected_Record)

# ################################################################################################################################

@pytest.fixture
def checked_log_dirs(checked_log_dirs:'anylist', channel_baseline:'None') -> 'anylist':
    """ The log directories of the parent, provided only after the reset of the channels, so that the check
    of the log files after a test begins where the reset ended, and its breaking changes are not attributed to the test.
    """
    out = checked_log_dirs
    return out

# ################################################################################################################################
# ################################################################################################################################
