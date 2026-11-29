# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import atexit
import glob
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
import traceback
from http.client import OK, FOUND
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'lib'))

# The live SOAP test server lives in the zato-common SOAP suite so both suites share one implementation.
_soap_lib_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'zato-common', 'soap', 'lib'))
if _soap_lib_dir not in sys.path:
    sys.path.insert(0, _soap_lib_dir)

# The live LLM provider simulator lives in the zato-server LLM suite so both suites share one implementation.
_llm_lib_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'zato-server', 'llm', 'lib'))
if _llm_lib_dir not in sys.path:
    sys.path.insert(0, _llm_lib_dir)

# The live test container helpers, e.g. the Kerberos KDC, live in the shared zato-common library.
_common_lib_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'zato-common', 'lib'))
if _common_lib_dir not in sys.path:
    sys.path.insert(0, _common_lib_dir)

# pytest
import pytest
from _pytest.runner import runtestprotocol
from playwright._impl._errors import TargetClosedError
from playwright.sync_api import sync_playwright

# Zato
from zato.common.crypto.api import CryptoManager
from zato.common.json_internal import dumps, loads

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist, strlist

# ################################################################################################################################
# ################################################################################################################################

from cleanup_refs import cleanup_refs as _cleanup_refs
from client import ZatoClient
from failure_reports import Rerun_Pending_Key
from live_kerberos.containers import ModuleCtx as _KerberosCtx
from login import login as login_to_dashboard
from process_output import ModuleCtx as _ProcessOutputCtx, stream_output

# Zato
from zato.common.test.conftest_base_pubsub import Expected_Record_Marker, find_free_port as _find_free_port
from zato.common.test.process_util import kill_process_tree
from zato.common.test.reservation import reserve_port
from zato.common.test.zato_database import isolated_database_env

logger = logging.getLogger('zato.test.playwright')

_Zato_Base = os.environ['ZATO_TEST_BASE_DIR']
_Zato_Bin  = os.path.join(_Zato_Base, 'code', 'bin', 'zato')

_Password = 'test.dashboard.' + CryptoManager.generate_hex_string()

_Process_Kill_Timeout  = 5
_Server_Wait_Timeout   = 60
_Quickstart_Timeout    = 120
_Ping_Poll_Interval    = 0.5

# What the file pickup listener prints once its watch is actually in place - anything written
# to the pickup directory before that line appears produces no event at all, so tests that
# hot-deploy a service right after the environment comes up would never see it deployed
_Listener_Ready_Marker  = 'Watching for changes'
_Listener_Ready_Timeout = 30

# The other streamed processes have no readiness line to look for
_No_Ready_Marker = _ProcessOutputCtx.No_Ready_Marker

# The failure of a request that the browser aborted because a network interface of the host was added or removed,
# which happens whenever a container of the host joins or leaves a network, and how many times a test that failed
# after such a change is run again
_Network_Changed = 'net::ERR_NETWORK_CHANGED'
_Network_Changed_Reruns = 2

# How many times the current test has been run again so far
_rerun_count_key = pytest.StashKey[int]()

# The static assets that the browser receives through the HTTP client of Playwright, which a change of the network
# does not abort, and that are fetched once per session, because they do not change while the session runs.
_Static_Asset_URL_Pattern = re.compile(r'^https?://[^/]+/static/')

# The response headers that are not passed back to the browser, because the HTTP client of Playwright
# returns the body decoded and in full.
_Static_Asset_Skipped_Headers = {'content-encoding', 'content-length', 'transfer-encoding'}

# The responses to the static assets, by their URL.
_static_assets:'anydict' = {}

# ################################################################################################################################
# ################################################################################################################################

def _route_static_asset(route:'any_') -> 'None':
    """ Gives the browser a static asset from the responses already fetched, fetching it first if it is not among them.
    """
    url = route.request.url

    # An asset that was not requested yet is fetched by Playwright rather than by the browser ..
    if url not in _static_assets:
        response = route.fetch()

        headers:'anydict' = {}
        for name, value in response.headers.items():
            if name not in _Static_Asset_Skipped_Headers:
                headers[name] = value

        _static_assets[url] = (response.status, headers, response.body())

    # .. and the browser receives it as though it had fetched it itself.
    status, headers, body = _static_assets[url]
    route.fulfill(status=status, headers=headers, body=body)

# ################################################################################################################################
# ################################################################################################################################

def _kill_process(process:'subprocess.Popen | None') -> 'None':
    """ Kills a subprocess and all its descendants via its process group - the components
    are launched through wrapper scripts and shells, so terminating the direct child alone
    would leave the actual server or the Dashboard runner running.
    """
    kill_process_tree(process)

# ################################################################################################################################
# ################################################################################################################################

def _cleanup() -> 'None':
    """ Cleans up all test processes and the temporary directory.
    """
    for key in ('listener_process', 'server_process', 'dashboard_process', 'queue_bridge_redis_process'):
        _kill_process(_cleanup_refs[key])
        _cleanup_refs[key] = None

    tmp = _cleanup_refs['temporary_dir']
    if tmp and os.path.isdir(tmp) and not _cleanup_refs.get('has_failures'):
        shutil.rmtree(tmp, ignore_errors=True)
    _cleanup_refs['temporary_dir'] = None

_ = atexit.register(_cleanup)

@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item:'any_', call:'any_') -> 'any_':
    """ Track test failures so we can skip temp dir cleanup for debugging.
    """
    outcome = yield
    report = outcome.get_result()

    # Stash the per-phase report on the item so fixtures can check during teardown whether the test failed.
    setattr(item, 'report_' + report.when, report)

    if report.failed and Rerun_Pending_Key not in item.stash:
        _cleanup_refs['has_failures'] = True

# ################################################################################################################################
# ################################################################################################################################

@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item:'pytest.Item', nextitem:'pytest.Item | None') -> 'bool':
    """ Runs a test, and runs it again when it failed after the browser aborted its requests because the network
    of the host changed, which a test cannot prevent. Only the reports of the last attempt are logged.
    """
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    item.stash[_rerun_count_key] = 0

    while True:

        reports = runtestprotocol(item, log=False, nextitem=nextitem)
        is_failed = any(report.failed for report in reports)

        # A test that passed, or that failed without the network having changed, is done ..
        if Rerun_Pending_Key not in item.stash:
            break

        del item.stash[Rerun_Pending_Key]

        if not is_failed:
            break

        # .. while one that failed after the change runs again.
        item.stash[_rerun_count_key] += 1
        logger.info('[NETWORK-CHANGED] %s: running the test again (%d/%d)',
            item.nodeid, item.stash[_rerun_count_key], _Network_Changed_Reruns)

    for report in reports:
        item.ihook.pytest_runtest_logreport(report=report)

    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)

    return True

# ################################################################################################################################
# ################################################################################################################################

def pytest_internalerror(excrepr:'any_', excinfo:'any_') -> 'None':
    """ Pytest prints internal errors to stderr only, so when a run's output is captured from stdout,
    the traceback is lost. Duplicate it to stdout here - returning None keeps the default stderr printing too.
    """
    for line in str(excrepr).split('\n'):
        _ = sys.stdout.write(f'INTERNALERROR> {line}\n')

    _ = sys.stdout.flush()

# ################################################################################################################################
# ################################################################################################################################

def pytest_sessionfinish(session:'any_', exitstatus:'any_') -> 'None':
    """ On an internal error pytest skips the FAILURES, ERRORS and short summary sections even though
    all the per-test reports were already collected, which hides every failed test's traceback.
    This hook runs inside the terminal reporter's own sessionfinish wrapper, so render the sections here explicitly.
    """
    if exitstatus == pytest.ExitCode.INTERNAL_ERROR:
        reporter = session.config.pluginmanager.get_plugin('terminalreporter')
        reporter.summary_failures()
        reporter.summary_errors()
        reporter.short_test_summary()

# ################################################################################################################################
# ################################################################################################################################

def _wait_for_tcp_port(port:'int', timeout:'int' = _Server_Wait_Timeout) -> 'None':
    """ Polls a TCP port until it accepts connections, or raises after timeout.
    """

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=1):
                return
        except OSError:
            time.sleep(_Ping_Poll_Interval)

    raise Exception(f'Port {port} did not accept connections within {timeout}s')

# ################################################################################################################################
# ################################################################################################################################

def _wait_for_http(host:'str', port:'int', path:'str', timeout:'int' = _Server_Wait_Timeout) -> 'None':
    """ Polls an HTTP endpoint until it returns 200 or 302, or raises after timeout.
    """

    url = f'http://{host}:{port}{path}'
    time_start = time.monotonic()
    deadline = time_start + timeout
    attempt = 0

    while time.monotonic() < deadline:
        attempt += 1
        elapsed = time.monotonic() - time_start

        try:
            request = Request(url, method='GET')
            with urlopen(request, timeout=_Process_Kill_Timeout) as response:

                # Accept either OK or redirect as a sign of readiness ..
                if response.status in (OK, FOUND):
                    logger.info(f'[TIMING] {url} OK after {elapsed:.1f}s (attempt {attempt})')
                    return

        except Exception as exception:
            error_text = str(exception)[:80]
            logger.info(f'[TIMING] {url} attempt {attempt} at {elapsed:.1f}s: {error_text}')

        time.sleep(_Ping_Poll_Interval)

    raise RuntimeError(f'{url} did not respond within {timeout}s')

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def zato_dashboard() -> 'any_':
    """ Session-scoped fixture that creates a quickstart environment with server and dashboard.
    """
    # The Zato database of the environment is a new PostgreSQL database, which every process of the environment
    # selects through the Zato_Database_* variables of this process.
    with isolated_database_env():
        yield from run_zato_dashboard()

# ################################################################################################################################

def run_zato_dashboard() -> 'any_':
    """ Creates and starts the environment of zato_dashboard on the Zato database that the Zato_Database_* variables
    of this process select, yields its details and stops it afterwards.
    """
    time_start = time.monotonic()

    # Allocate dynamic ports ..
    server_port    = _find_free_port()
    dashboard_port = _find_free_port()
    broker_port    = _find_free_port()
    mllp_port      = _find_free_port()

    # The queue bridge needs its own Redis on its own port - servers left over from other
    # test sessions in the same run also connect to the default localhost:6379 and would
    # steal recv events from the shared consumer groups there.
    queue_bridge_redis_port = _find_free_port()

    # The HTTP query API of the queue bridge that a test starts, which the server reads connection state from
    queue_bridge_http_reservation = reserve_port('playwright-queue-bridge-http')
    queue_bridge_http_port = queue_bridge_http_reservation.port

    temporary_dir = tempfile.mkdtemp(prefix='zato_playwright_test_')
    _cleanup_refs['temporary_dir'] = temporary_dir

    # .. 0) start the dedicated Redis for the queue bridge and wait until it accepts connections ..

    queue_bridge_redis_process = subprocess.Popen(
        ['redis-server', '--port', str(queue_bridge_redis_port), '--save', '', '--appendonly', 'no'],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _cleanup_refs['queue_bridge_redis_process'] = queue_bridge_redis_process

    _wait_for_tcp_port(queue_bridge_redis_port)

    # .. 1) create a quickstart environment with both server and dashboard ..

    quickstart_env = os.environ.copy()
    _ = quickstart_env.pop('COVERAGE_PROCESS_START', None)

    quickstart_command = [
        _Zato_Bin, 'quickstart', 'create', temporary_dir,
        '--password', _Password,
        '--server-api-client-for-scheduler-password', _Password,
        '--no-scheduler',
    ]

    result = subprocess.run(quickstart_command, capture_output=True, text=True,
        timeout=_Quickstart_Timeout, env=quickstart_env)

    if result.returncode != 0:
        raise RuntimeError(f'quickstart create failed:\nstdout: {result.stdout}\nstderr: {result.stderr}')

    time_after_quickstart = time.monotonic()
    logger.info(f'[TIMING] quickstart create: {time_after_quickstart - time_start:.1f}s')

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

    time_after_config = time.monotonic()
    logger.info(f'[TIMING] config patch: {time_after_config - time_after_quickstart:.1f}s')

    # .. 3b) copy fixture services into the pickup directory so they deploy during
    # server boot, with no hot-deployment wait ..

    fixtures_services_dir = os.path.join(os.path.dirname(__file__), 'fixtures', 'services')
    pickup_services_dir = os.path.join(server_dir, 'pickup', 'incoming', 'services')

    if os.path.isdir(fixtures_services_dir):
        os.makedirs(pickup_services_dir, exist_ok=True)
        for file_name in os.listdir(fixtures_services_dir):
            if file_name.endswith('.py'):
                source_path = os.path.join(fixtures_services_dir, file_name)
                _ = shutil.copy(source_path, pickup_services_dir)
                logger.info('[FIXTURES] copied %s to %s', file_name, pickup_services_dir)

    # .. 4) start the server ..

    server_env = os.environ.copy()
    server_env['Zato_Config_Bind_Port'] = str(server_port)
    server_env['Zato_Broker_HTTP_Port'] = str(broker_port)
    server_env['Zato_Queue_Bridge_Redis_Port'] = str(queue_bridge_redis_port)
    server_env['Zato_Queue_Bridge_Port'] = str(queue_bridge_http_port)

    # The internal MLLP listener binds to this port, which is how the tests that
    # speak to MLLP channels over the wire know where to connect upfront.
    server_env['Zato_HL7_MLLP_Port'] = str(mllp_port)
    _ = server_env.pop('COVERAGE_PROCESS_START', None)

    # SFTP tests copy a private key to this path and point their connections at it
    sftp_key_path = os.path.join(temporary_dir, 'sftp-test-key')

    # Kerberos tests write this configuration file when their KDC starts - the path is fixed
    # and exported here because the server reads its environment once, at start.
    server_env['KRB5_CONFIG'] = _KerberosCtx.Krb5_Config_Path

    # Fragments of the output lines that tests provoke deliberately, which they declare as they run,
    # after the known noise, which the check of the log files does not report either
    expected_records:'list[str]' = list(_Log_Noise_Patterns)

    server_process = subprocess.Popen(
        [_Zato_Bin, 'start', server_dir, '--fg'],
        env=server_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _cleanup_refs['server_process'] = server_process

    time_after_server_start = time.monotonic()

    server_thread = threading.Thread(
        target=stream_output,
        args=(server_process, 'SERVER', time_after_server_start, _No_Ready_Marker, threading.Event(), expected_records),
        name=_ProcessOutputCtx.Server_Thread_Name,
        daemon=True)
    server_thread.start()

    # .. 5) start the dashboard ..

    dashboard_env = os.environ.copy()
    _ = dashboard_env.pop('COVERAGE_PROCESS_START', None)
    dashboard_env['Zato_Server_Address'] = f'http://127.0.0.1:{server_port}'

    # The OpenAPI import runs enmasse against this server directory ..
    dashboard_env['Zato_Server_Dir'] = server_dir

    # .. and it invokes the zato command, which must be resolvable from the dashboard's PATH.
    zato_bin_dir = os.path.dirname(_Zato_Bin)
    dashboard_env['PATH'] = zato_bin_dir + os.pathsep + dashboard_env['PATH']

    dashboard_process = subprocess.Popen(
        [_Zato_Bin, 'start', dashboard_dir, '--fg'],
        env=dashboard_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    _cleanup_refs['dashboard_process'] = dashboard_process

    dashboard_thread = threading.Thread(
        target=stream_output,
        args=(dashboard_process, 'DASHBOARD', time_after_server_start, _No_Ready_Marker, threading.Event(), expected_records),
        daemon=True)
    dashboard_thread.start()

    # .. 6) wait for both to be ready ..

    host = '127.0.0.1'

    try:
        _wait_for_http(host, server_port, '/zato/ping')
        time_server_ready = time.monotonic()
        logger.info(f'[TIMING] server ready: {time_server_ready - time_after_server_start:.1f}s')

        _wait_for_http(host, dashboard_port, '/accounts/login/')
        time_dashboard_ready = time.monotonic()
        logger.info(f'[TIMING] dashboard ready: {time_dashboard_ready - time_after_server_start:.1f}s')
        logger.info(f'[TIMING] total setup: {time_dashboard_ready - time_start:.1f}s')

    except Exception:
        logger.error('Components did not become ready, stdout was streamed above')
        _kill_process(server_process)
        _kill_process(dashboard_process)
        raise

    # .. 7) start the file pickup listener so hot-deploy works for enmasse imports ..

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
    _cleanup_refs['listener_process'] = listener_process

    listener_ready = threading.Event()

    listener_thread = threading.Thread(
        target=stream_output,
        args=(listener_process, 'LISTENER', time_after_server_start, _Listener_Ready_Marker, listener_ready, expected_records),
        daemon=True)
    listener_thread.start()

    logger.info('[TIMING] file pickup listener started, pid=%s', listener_process.pid)

    # Nothing may be written to the pickup directory until the watch is in place, otherwise
    # the event that would deploy it is never reported at all.
    if not listener_ready.wait(_Listener_Ready_Timeout):
        _kill_process(listener_process)
        _kill_process(server_process)
        _kill_process(dashboard_process)
        raise RuntimeError(f'File pickup listener was not watching within {_Listener_Ready_Timeout}s')

    logger.info('[TIMING] file pickup listener watching after %.1fs', time.monotonic() - time_after_server_start)

    details:'anydict' = {
        'host': host,
        'server_port': server_port,
        'mllp_port': mllp_port,
        'dashboard_port': dashboard_port,
        'dashboard_url': f'http://{host}:{dashboard_port}',
        'password': _Password,
        'server_dir': server_dir,
        'dashboard_dir': dashboard_dir,
        'temporary_dir': temporary_dir,
        'server_process': server_process,
        'server_output_thread': server_thread,
        'dashboard_process': dashboard_process,
        'listener_process': listener_process,
        'expected_records': expected_records,
        'queue_bridge_redis_port': queue_bridge_redis_port,
        'queue_bridge_http_port': queue_bridge_http_port,
        'sftp_key_path': sftp_key_path,
    }

    yield details

    # .. teardown: stop listener ..
    _kill_process(listener_process)
    _cleanup_refs['listener_process'] = None

    # .. stop the server, which is a new process if a test restarted it ..
    _kill_process(details['server_process'])
    _cleanup_refs['server_process'] = None

    # .. stop dashboard ..
    _kill_process(dashboard_process)
    _cleanup_refs['dashboard_process'] = None

    # .. stop the queue bridge Redis ..
    _kill_process(queue_bridge_redis_process)
    _cleanup_refs['queue_bridge_redis_process'] = None

    # .. release the port of the queue bridge's HTTP query API ..
    queue_bridge_http_reservation.release()

    # .. remove the temporary directory only if all tests passed.
    if _cleanup_refs.get('has_failures'):
        logger.info('[TEARDOWN] Keeping temporary directory for debugging: %s', temporary_dir)
    elif os.path.isdir(temporary_dir):
        shutil.rmtree(temporary_dir, ignore_errors=True)
    _cleanup_refs['temporary_dir'] = None

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def playwright_browser() -> 'any_':
    """ Launches a Playwright Chromium browser for the entire test session.
    """

    # The browser always runs headless so test runs never take over the screen.
    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(headless=True)

    yield browser

    # .. shut down browser and playwright. An interrupted session stops the Playwright driver together with
    # the test process, in which case the browser is gone already and there is nothing to close.
    try:
        browser.close()
    except TargetClosedError:
        pass
    else:
        playwright.stop()

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def playwright_context(playwright_browser:'any_') -> 'any_':
    """ A single browser context shared by the entire session, so only one browser window
    ever opens and focus is taken once at startup. Each test runs in its own tab of that
    window and tabs never raise the window, with cookies cleared between tests.
    """

    context = playwright_browser.new_context()
    context.route(_Static_Asset_URL_Pattern, _route_static_asset)

    yield context

    # An interrupted session stops the Playwright driver together with the test process,
    # in which case the context is gone already.
    try:
        context.close()
    except TargetClosedError:
        pass

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture()
def logged_in_page(
    zato_dashboard:'anydict', playwright_browser:'any_', playwright_context:'any_', request:'any_') -> 'any_':
    """ Provides a fresh, logged-in Playwright page for each test.
    """

    test_name = request.node.name

    # Capture process and browser state before doing anything ..
    dashboard_process = zato_dashboard['dashboard_process']
    server_process = zato_dashboard['server_process']

    dashboard_poll = dashboard_process.poll() if dashboard_process else 'no-process'
    server_poll = server_process.poll() if server_process else 'no-process'
    browser_connected = playwright_browser.is_connected()
    browser_contexts = len(playwright_browser.contexts)

    logger.info(
        f'[FIXTURE-SETUP] {test_name}: ' +
        f'dashboard_pid={getattr(dashboard_process, "pid", None)} poll={dashboard_poll}, ' +
        f'server_pid={getattr(server_process, "pid", None)} poll={server_poll}, ' +
        f'browser_connected={browser_connected} contexts={browser_contexts}'
    )

    # Probe dashboard HTTP before creating the page ..
    dashboard_url = zato_dashboard['dashboard_url']
    try:
        probe_request = Request(f'{dashboard_url}/accounts/login/', method='GET')
        with urlopen(probe_request, timeout=5) as probe_response:
            logger.info(f'[FIXTURE-SETUP] {test_name}: HTTP probe status={probe_response.status}')
    except Exception as probe_exc:
        logger.error(f'[FIXTURE-SETUP] {test_name}: HTTP probe FAILED: {probe_exc}')

    # Reuse the session-wide context so no new browser window opens for this test,
    # clearing cookies first so each test starts from a clean login.
    context = playwright_context
    context.clear_cookies()

    # .. open a page, which is a new tab in the already open window ..
    page = context.new_page()

    # .. listen for page crashes and unexpected closes, buffering the events so they
    # are only logged during teardown, and only for tests that failed ..
    _close_reasons:'anylist' = []
    _close_events:'anylist' = []

    def _on_page_crash() -> 'None':
        _close_reasons.append('PAGE_CRASH')
        _close_events.append(f'[PAGE-EVENT] {test_name}: page renderer stopped')

    def _on_page_close(_p:'any_') -> 'None':
        _close_reasons.append('PAGE_CLOSE')
        stack = ''.join(traceback.format_stack())
        _close_events.append(f'[PAGE-EVENT] {test_name}: PAGE CLOSED, stack:\n{stack}')

    def _on_context_close(_c:'any_') -> 'None':
        _close_reasons.append('CONTEXT_CLOSE')
        stack = ''.join(traceback.format_stack())
        _close_events.append(f'[PAGE-EVENT] {test_name}: CONTEXT CLOSED, stack:\n{stack}')

    page.on('crash', _on_page_crash)
    page.on('close', _on_page_close)
    context.on('close', _on_context_close)

    # .. capture all response errors from the dashboard, where a test that provokes server-side errors
    # through the expect_log_errors marker receives them as HTTP errors too, which makes them expected ..
    expect_log_errors = request.node.get_closest_marker('expect_log_errors')
    is_error_expected = expect_log_errors is not None

    def _on_response(response:'any_') -> 'None':
        if response.status >= 400:
            if is_error_expected:
                logger.warning(f'{Expected_Record_Marker} [HTTP] {test_name}: {response.status} {response.url}')
            else:
                logger.warning(f'[HTTP] {test_name}: {response.status} {response.url}')

    page.on('response', _on_response)

    # .. capture uncaught JavaScript exceptions of the page, which are otherwise not visible in the logs ..
    def _on_page_error(error:'any_') -> 'None':
        if is_error_expected:
            logger.error(f'{Expected_Record_Marker} [PAGE-ERROR] {test_name}: {error.name}: {error.message}\n{error.stack}')
        else:
            logger.error(f'[PAGE-ERROR] {test_name}: {error.name}: {error.message}\n{error.stack}')

    page.on('pageerror', _on_page_error)

    # .. and mark the test to be run again if it fails after the browser aborted a request because the network
    # of the host changed, as long as it has not been run again too many times already ..
    item = request.node

    def _on_request_failed(failed_request:'any_') -> 'None':
        if failed_request.failure == _Network_Changed:
            logger.info(f'[NETWORK-CHANGED] {test_name}: {failed_request.method} {failed_request.url}')
            if item.stash[_rerun_count_key] < _Network_Changed_Reruns:
                item.stash[Rerun_Pending_Key] = True

    page.on('requestfailed', _on_request_failed)

    # .. log into the dashboard ..
    password = zato_dashboard['password']

    try:
        login_to_dashboard(page, dashboard_url, password)
    except Exception as login_exc:
        # Dump full diagnostic state on login failure
        logger.error(
            f'[FIXTURE-SETUP] {test_name}: LOGIN FAILED: {login_exc}, ' +
            f'page.is_closed={page.is_closed()}, ' +
            f'close_reasons={_close_reasons}, ' +
            f'dashboard_poll={dashboard_process.poll() if dashboard_process else "no-process"}, ' +
            f'server_poll={server_process.poll() if server_process else "no-process"}, ' +
            f'browser_connected={playwright_browser.is_connected()}'
        )
        raise

    yield page

    # .. clean up, closing only the tab, the shared context stays open for the session,
    # which is also why its close listener must be detached here.
    page.close()
    context.remove_listener('close', _on_context_close)

    # .. the test failed if either its setup or its call phase failed, the reports
    # were stashed on the item by pytest_runtest_makereport, and the call report
    # is absent when setup itself failed ..
    test_failed = False

    for phase in ('setup', 'call'):
        report = getattr(request.node, 'report_' + phase, None)
        if report:
            if report.failed:
                test_failed = True

    # .. and log the buffered close events only for failed tests, so passing tests
    # produce no tracebacks in their teardown output.
    if test_failed:
        for event in _close_events:
            logger.debug(event)

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def soap_test_server() -> 'any_':
    """ A session-scoped live SOAP server over plain HTTP.
    """
    from soap_test_server import SOAPTestServer

    server = SOAPTestServer()
    server.start()

    yield server

    server.stop()

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def soap_test_server_mtls() -> 'any_':
    """ A session-scoped live SOAP server over HTTPS that requires client certificates.
    """
    from soap_test_server import SOAPTestServer

    server = SOAPTestServer(tls=True, require_client_cert=True)
    server.start()

    yield server

    server.stop()

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture()
def llm_test_server() -> 'any_':
    """ A live LLM provider simulator over plain HTTP, started for each test. Stopping it closes the connections
    that the server keeps alive to it and joins their request threads before the test ends.
    """
    from llm_test_server import LLMTestServer

    server = LLMTestServer()
    server.start()

    yield server

    server.stop()

# ################################################################################################################################
# ################################################################################################################################

# Module-scoped on purpose - a session-scoped client would be cached against whichever
# zato_dashboard override resolved it first (e.g. the declarative suite's own server),
# making later tests from other directories talk to the wrong server.
@pytest.fixture(scope='module')
def api_client(zato_dashboard:'anydict') -> 'ZatoClient':
    """ Provides a ZatoClient for server-side API calls.
    """

    host = zato_dashboard['host']
    server_port = zato_dashboard['server_port']
    password = zato_dashboard['password']

    out = ZatoClient(host, server_port, password)
    return out

# ################################################################################################################################
# ################################################################################################################################

# The first line of each log record, which the lines of its traceback follow
_Log_Record_Start = re.compile(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} - ')

# The records that Django writes for an error response of the Dashboard
_Django_Error_Response_Patterns = (
    ' - Internal Server Error: /',
    ' - Bad Request: /',
    ' - Unauthorized: /',
    ' - Forbidden: /',
    ' - Not Found: /',
)

# Patterns that are known noise and should not cause test failures.
_Log_Noise_Patterns = [
    'check_latest_version',
    'favicon.ico',
    'Could not determine version',
    'Invalid Basic Auth credentials (groups)',
    'URL not found',
    'is not active, raising NotFound',

    # The quickstart environment runs without a broker or scheduler,
    # so their connection listeners keep retrying in the background.
    'listener loop exception',
    'queue bridge recv listener',
    'scheduler request listener',

    # The tools card tests create an Odoo connection with no Odoo behind it,
    # and its wrapper keeps retrying the ping in the background.
    'Could not ping Odoo (test.mcp.tools.',
]

@pytest.fixture
def checked_log_dirs(zato_dashboard:'anydict') -> 'anylist':
    """ The directories of the logs whose new ERROR or WARNING lines fail a test, each with its label.
    """
    server_dir = zato_dashboard['server_dir']
    dashboard_dir = zato_dashboard['dashboard_dir']

    out = [
        ('server', os.path.join(server_dir, 'logs')),
        ('dashboard', os.path.join(dashboard_dir, 'logs')),
    ]

    return out

# ################################################################################################################################

def _get_expected_log_patterns(request:'any_') -> 'strlist':
    """ Returns the patterns of the expect_log_errors marker of a test, together with the records that Django writes
    for the error responses of the Dashboard, which such a test receives as HTTP errors.
    """
    out:'strlist' = []

    if expect_log_errors := request.node.get_closest_marker('expect_log_errors'):
        out.extend(expect_log_errors.args)
        out.extend(_Django_Error_Response_Patterns)

    return out

# ################################################################################################################################

@pytest.fixture(autouse=True)
def expected_log_records(request:'any_') -> 'any_':
    """ Marks the records of the output of the processes of the environment that match the patterns
    of the expect_log_errors marker of a test as expected, for the duration of that test only.
    """
    test_expected_records:'strlist' = []

    if 'zato_dashboard' in request.fixturenames:
        test_expected_records.extend(_get_expected_log_patterns(request))

    if test_expected_records:
        expected_records:'strlist' = request.getfixturevalue('zato_dashboard')['expected_records']
        expected_records.extend(test_expected_records)

        yield

        for record in test_expected_records:
            expected_records.remove(record)

    else:
        yield

# ################################################################################################################################

@pytest.fixture(autouse=True)
def check_no_log_errors(checked_log_dirs:'anylist', request:'any_') -> 'any_':
    """ Checks the server and the Dashboard log files for ERROR or WARNING lines after each test.
    """

    # Record the current size of each log file before the test runs ..
    offsets:'anydict' = {}

    for label, log_dir in checked_log_dirs:
        log_files = glob.glob(os.path.join(log_dir, '*.log'))
        for log_file in log_files:
            if os.path.isfile(log_file):
                offsets[(label, log_file)] = os.path.getsize(log_file)

    yield

    # .. after the test, scan for new ERROR or WARNING lines ..
    problems:'anylist' = []

    for (label, log_file), offset in offsets.items():

        current_size = os.path.getsize(log_file)

        # .. skip if no new content ..
        if current_size <= offset:
            continue

        with open(log_file, 'r', encoding='utf-8', errors='replace') as log_handle:
            _ = log_handle.seek(offset)
            new_content = log_handle.read()

        # .. a record is its first line and the lines of its traceback that follow ..
        records:'list[list[str]]' = []
        for line in new_content.splitlines():
            if _Log_Record_Start.match(line) or not records:
                records.append([line])
            else:
                records[-1].append(line)

        for record_lines in records:

            line = record_lines[0]

            # .. only care about ERROR and WARNING ..
            if ' - ERROR - ' not in line and ' - WARNING - ' not in line:
                continue

            # .. skip known noise ..
            is_expected = False
            for noise_pattern in _Log_Noise_Patterns:
                if noise_pattern in line:
                    is_expected = True
                    break

            # .. skip patterns declared by the test via the expect_log_errors marker, which may be in the traceback ..
            if not is_expected:
                expected_patterns = _get_expected_log_patterns(request)
                if expected_patterns:
                    record_text = '\n'.join(record_lines)
                    for pattern in expected_patterns:
                        if pattern in record_text:
                            is_expected = True
                            break

            if is_expected:
                continue

            problems.append(f'[{label}] {line.strip()}')

    if problems:
        joined = '\n'.join(problems)
        pytest.fail(f'Log errors/warnings during {request.node.name}:\n{joined}')

# ################################################################################################################################
# ################################################################################################################################
