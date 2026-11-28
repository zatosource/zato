# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from http.client import OK
from json import dumps, loads
from typing import Generator
from urllib.request import Request, urlopen

_this_directory = os.path.dirname(__file__)

sys.path.insert(0, os.path.join(_this_directory, '..', '..', 'zato-common', 'lib'))

# pytest
import pytest  # noqa: E402

# Zato
from zato.common.test.process_util import kill_process_tree  # noqa: E402
from zato.common.test.reservation import PortInUse, start_on_reserved_port  # noqa: E402

# Live environment
from live_environment.quickstart import Host, ZatoEnvironment  # noqa: E402

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, strstrdict

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # Where the environment of the suite is created
    Directory_Prefix = 'zato-dashboard-http-server-'
    Password_Prefix  = 'test.dashboard.http-server'

    # The purpose under which the port of the Dashboard is reserved
    Port_Purpose = 'zato-dashboard-http-server'

    # The command line tool of the installation under test
    Zato_Bin = os.path.join(os.environ['ZATO_TEST_BASE_DIR'], 'code', 'bin', 'zato')

    # The page that answers once the Dashboard serves requests
    Ready_Path      = '/accounts/login/'
    Ready_Timeout   = 90.0
    Ready_Interval  = 0.5
    Request_Timeout = 5.0

    # What the runner reports when another process listens on its port
    Port_In_Use_Marker = 'Address already in use'

    # The output of the Dashboard process, read when it does not start
    Output_File = 'dashboard-output.log'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class DashboardCtx:
    """ A Dashboard started with zato start --fg in a quickstart environment of its own.
    """
    port: 'int'
    dashboard_dir: 'str'
    pidfile_path: 'str'
    process: 'any_'

# ################################################################################################################################
# ################################################################################################################################

dashboard_gen = Generator[DashboardCtx, None, None]

# ################################################################################################################################
# ################################################################################################################################

def _set_dashboard_port(dashboard_dir:'str', port:'int') -> 'None':
    """ Points web-admin.conf of the Dashboard at the given port of the loopback interface.
    """
    conf_path = os.path.join(dashboard_dir, 'config', 'repo', 'web-admin.conf')

    with open(conf_path) as conf_file:
        conf_content = conf_file.read()

    config = loads(conf_content)
    config['host'] = Host
    config['port'] = port
    conf_content = dumps(config)

    with open(conf_path, 'w') as conf_file:
        _ = conf_file.write(conf_content)

# ################################################################################################################################

def _is_ready(port:'int') -> 'bool':
    """ Returns whether the sign-in page of the Dashboard answers.
    """
    url = f'http://{Host}:{port}{ModuleCtx.Ready_Path}'
    request = Request(url, method='GET')

    try:
        with urlopen(request, timeout=ModuleCtx.Request_Timeout) as response:
            out = response.status == OK

    # A Dashboard that is still starting refuses the connection
    except OSError:
        out = False

    return out

# ################################################################################################################################

def _wait_for_dashboard(process:'any_', port:'int', output_path:'str') -> 'None':
    """ Waits until the Dashboard answers, raising PortInUse if its runner found the port taken.
    """
    deadline = time.monotonic() + ModuleCtx.Ready_Timeout

    while time.monotonic() < deadline:

        if _is_ready(port):
            return

        # A process that ended will never answer ..
        if process.poll() is not None:

            with open(output_path) as output_file:
                output = output_file.read()

            # .. and it ended either because the port was taken ..
            if ModuleCtx.Port_In_Use_Marker in output:
                raise PortInUse(f'Port {port} is in use')

            # .. or for any other reason.
            else:
                raise Exception(f'Dashboard exited with code {process.returncode}, output:\n{output}')

        time.sleep(ModuleCtx.Ready_Interval)

    raise Exception(f'Dashboard did not answer on port {port} within {ModuleCtx.Ready_Timeout}s')

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='module')
def dashboard() -> 'dashboard_gen':
    """ A quickstart environment with its server running and its Dashboard started in the foreground.
    """
    directory = tempfile.mkdtemp(prefix=ModuleCtx.Directory_Prefix)
    environment = ZatoEnvironment(directory, password_prefix=ModuleCtx.Password_Prefix)

    dashboard_dir = os.path.join(environment.environment_directory, 'web-admin')
    output_path = os.path.join(directory, ModuleCtx.Output_File)

    reserved = None

    try:
        # The server is started first, because the Dashboard invokes it ..
        environment.create()
        environment.start({})

        # .. the Dashboard reads the database of the environment and the address of its server ..
        dashboard_env:'strstrdict' = dict(os.environ)
        _ = dashboard_env.pop('COVERAGE_PROCESS_START', None)
        dashboard_env.update(environment.database_env)
        dashboard_env['Zato_Server_Address'] = f'http://{Host}:{environment.server_port}'

        def start_dashboard(port:'int') -> 'any_':
            _set_dashboard_port(dashboard_dir, port)

            with open(output_path, 'w') as output_file:
                command = [ModuleCtx.Zato_Bin, 'start', dashboard_dir, '--fg']
                out = subprocess.Popen(
                    command, env=dashboard_env, stdout=output_file, stderr=subprocess.STDOUT, start_new_session=True)

            try:
                _wait_for_dashboard(out, port, output_path)
            except Exception:
                kill_process_tree(out)
                raise

            return out

        # .. and it is started on a port reserved for it.
        reserved = start_on_reserved_port(ModuleCtx.Port_Purpose, start_dashboard)

        out = DashboardCtx()
        out.port = reserved.reservation.port
        out.dashboard_dir = dashboard_dir
        out.pidfile_path = os.path.join(dashboard_dir, 'pidfile')
        out.process = reserved.result

        yield out

    finally:
        if reserved:
            kill_process_tree(reserved.result)
            reserved.reservation.release()

        environment.stop()

# ################################################################################################################################
# ################################################################################################################################
