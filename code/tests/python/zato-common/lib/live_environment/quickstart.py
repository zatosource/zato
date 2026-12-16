# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import atexit
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from http.client import OK
from typing import Generator
from urllib.request import Request, urlopen

# Zato
from zato.common.crypto.api import CryptoManager
from zato.common.test.client import AdminClient
from zato.common.test.conftest_base_pubsub import Expected_Record_Marker
from zato.common.test.enmasse_.env_helper import get_worker_reload_counts, wait_for_worker_reload
from zato.common.test.process_util import kill_process_tree, print_relayed_line
from zato.common.test.progress import report, WaitProgress
from zato.common.test.reservation import reserve_port
from zato.common.test.zato_database import create_test_database, drop_test_database
from zato.common.typing_ import cast_
from zato.common.util.config import get_config_object, update_config_file

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.test.reservation import PortReservation
    from zato.common.typing_ import any_, floatnone, intnone, strstrdict

# ################################################################################################################################
# ################################################################################################################################

environment_list = list['ZatoEnvironment']
nonegen = Generator[None, None, None]
reservation_list = list['PortReservation']

# ################################################################################################################################
# ################################################################################################################################

_zato_base_dir = os.environ['ZATO_TEST_BASE_DIR']
_zato_bin      = os.path.join(_zato_base_dir, 'code', 'bin', 'zato')
_zato_python   = os.path.join(_zato_base_dir, 'code', 'bin', 'python')

# The file-transfer listener that watches the pickup directory, which is what deploys a service
# written after the server has already started
_listener_path = os.path.join(
    _zato_base_dir, 'code', 'zato-common', 'src', 'zato', 'common', 'file_transfer', 'listener.py')

# Every environment binds its server here
Host = '127.0.0.1'

_server_ready_timeout    = 60
_hot_deploy_timeout      = 30
_listener_settle_seconds = 2
_quickstart_timeout      = 120
_import_timeout          = 120

# How long enmasse waits for an object a definition refers to but has not seen yet
_missing_wait_time = '15'

# What the listener prints when the server refuses a file, as "Deploy failed (<status>) -> <path>: <response>",
# or when it cannot reach the server, as "Could not deploy file: <error> -> <path>"
_deploy_failed_marker = 'Deploy failed ('
_deploy_failed_separator = ') -> '
_deploy_failed_reason_separator = ': '
_deploy_error_marker = 'Could not deploy file: '

# The purposes under which the ports of an environment are reserved
_purpose_server = 'zato-environment-server'
_purpose_mllp   = 'zato-environment-mllp'
_purpose_broker = 'zato-environment-broker'

# Every environment this process started, so the atexit handler can end what a killed run left behind
_environments:'environment_list' = []

# ################################################################################################################################
# ################################################################################################################################

def find_free_port() -> 'int':
    """ Asks the operating system for a port nothing is listening on.
    """
    temporary_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    temporary_socket.bind((Host, 0))

    _, port = temporary_socket.getsockname()
    temporary_socket.close()

    out = port
    return out

# ################################################################################################################################

def _wait_for_server(port:'int') -> 'None':
    """ Polls the server's ping endpoint until it answers.
    """
    url = f'http://{Host}:{port}/zato/ping'
    deadline = time.monotonic() + _server_ready_timeout
    progress = WaitProgress(f'the server at {Host}:{port} to respond to pings')

    while time.monotonic() < deadline:

        try:
            request = Request(url, method='GET')
            with urlopen(request, timeout=5) as response:
                if response.status == OK:
                    progress.finish(f'The server at {Host}:{port} responds to pings')
                    return
        except Exception:

            # A server that is still starting refuses the connection, which is not yet a failure
            pass

        progress.update()
        time.sleep(0.5)

    raise Exception(f'The server at {Host}:{port} did not answer within {_server_ready_timeout}s')

# ################################################################################################################################

def _subprocess_environment() -> 'strstrdict':
    """ The environment a process of ours starts with - coverage tracking of a subprocess would write
    into the run's own data file, which nothing here reads.
    """
    out = dict(os.environ)
    _ = out.pop('COVERAGE_PROCESS_START', None)

    return out

# ################################################################################################################################

def _stop_all() -> 'None':
    """ Ends every environment one process started, whether the run ended well or not.
    """
    for environment in list(_environments):
        environment.stop()

_ = atexit.register(_stop_all)

# ################################################################################################################################
# ################################################################################################################################

class ZatoEnvironment:
    """ A throwaway quickstart environment - one server on ports nothing else uses, the listener that
    hot-deploys services written after the start, and enmasse for everything a test creates.
    """

    def __init__(self, directory:'str', *, password_prefix:'str') -> 'None':

        # Where everything of this environment goes, removed on stop
        self.directory = directory

        self.environment_directory = os.path.join(directory, 'env')
        self.server_directory = os.path.join(self.environment_directory, 'server1')
        self.pickup_directory = os.path.join(self.server_directory, 'pickup', 'incoming', 'services')

        # The Zato_Database_* variables of the environment's own database, which contains its configuration
        # and the audit trail that a test reads back what was received and delivered from
        self.database_env:'strstrdict' = {}

        self.password = password_prefix + '.' + CryptoManager.generate_hex_string()

        # The ports of the environment remain reserved until it stops, so that no other run on this machine
        # takes them, including across a restart of the server
        server_reservation = reserve_port(_purpose_server)
        mllp_reservation = reserve_port(_purpose_mllp)
        broker_reservation = reserve_port(_purpose_broker)

        self._reservations:'reservation_list' = [server_reservation, mllp_reservation, broker_reservation]

        self.server_port = server_reservation.port
        self.broker_port = broker_reservation.port

        # Where the server's own MLLP listener sits - settled on here so that whatever fronts it
        # can name the port before the server has started
        self.mllp_internal_port = mllp_reservation.port

        self._server_process:'any_' = None
        self._listener_process:'any_' = None

        # Every path the listener reported as deployed, filled by the thread draining its output
        self._deployed_paths:'set[str]' = set()
        self._deployed_condition = threading.Condition()

        # Each outcome that the listener reported for each path, in order, True for a deployment and False for a refusal
        self._deploy_outcomes:'dict[str, list[bool]]' = {}

        # The fragments of the output lines that a test provokes deliberately, which the output is marked with
        # so that the log counter of the run does not count them as errors or warnings
        self._expected_records:'list[str]' = []

        # Set while a test provokes errors deliberately, every output line is then marked as provoked
        self._is_expected = threading.Event()

        _environments.append(self)

# ################################################################################################################################

    def create(self, *, needs_scheduler:'bool'=False, redis_port:'intnone'=None) -> 'None':
        """ Lays the environment down with quickstart - into a directory of its own, because quickstart
        refuses to write into one that already contains anything. Without needs_scheduler the scheduler component is left out.
        With redis_port the server is pointed at a Redis on that port instead of the default one.
        """
        os.makedirs(self.environment_directory)

        # The environment receives a database of its own ..
        self.database_env = create_test_database()

        # .. and the environments are ended before the PostgreSQL server that stores their databases is removed at exit ..
        atexit.unregister(_stop_all)
        _ = atexit.register(_stop_all)

        command = [
            _zato_bin, 'quickstart', 'create', self.environment_directory,
            '--password', self.password,
            '--server-api-client-for-scheduler-password', self.password,
        ]

        if not needs_scheduler:
            command.append('--no-scheduler')

        if redis_port:
            command.extend(['--redis-host', Host, '--redis-port', str(redis_port)])

        # .. which quickstart creates the configuration in.
        environment = _subprocess_environment()
        environment.update(self.database_env)

        report(f'Creating a quickstart environment in {self.environment_directory}')
        result = subprocess.run(command, capture_output=True, text=True, timeout=_quickstart_timeout, env=environment)

        if result.returncode != 0:
            raise Exception(f'quickstart create failed:\nstdout: {result.stdout}\nstderr: {result.stderr}')

        self._set_server_port()

# ################################################################################################################################

    def _set_server_port(self) -> 'None':
        """ Points the server at its port. The bind address is set along with it because the check
        that runs before the server starts reads that one.
        """
        repository_location = os.path.join(self.server_directory, 'config', 'repo')

        config = get_config_object(repository_location, 'server.conf')
        config = cast_('any_', config)

        main_config = config['main']
        main_config['port'] = str(self.server_port)
        main_config['bind'] = f'{Host}:{self.server_port}'

        update_config_file(config, repository_location, 'server.conf')

# ################################################################################################################################

    def _stream_output(self, process:'any_', label:'str') -> 'None':
        """ Drains what a process writes so a full pipe never blocks it, and puts every line where a
        failing run can be read back from.
        """
        for line in iter(process.stdout.readline, b''):
            text = line.decode('utf8', errors='replace').rstrip()

            if self._is_expected.is_set() or any(record in text for record in self._expected_records):
                print_relayed_line(f'[{label}] {Expected_Record_Marker} {text}')
            else:
                print_relayed_line(f'[{label}] {text}')

            # The listener prints this once the server confirmed a file, which is what a deploy waits on ..
            if 'Deployed -> ' in text:
                deployed_path = text.split('Deployed -> ')[1]
                with self._deployed_condition:
                    self._deployed_paths.add(deployed_path)
                    self._deploy_outcomes.setdefault(deployed_path, []).append(True)
                    self._deployed_condition.notify_all()

            # .. and this once the server refused a file or could not be reached.
            elif _deploy_failed_marker in text or _deploy_error_marker in text:

                if _deploy_failed_marker in text:
                    remainder = text.split(_deploy_failed_separator, 1)[1]
                    failed_path = remainder.split(_deploy_failed_reason_separator, 1)[0]
                else:
                    failed_path = text.rsplit(' -> ', 1)[1]

                with self._deployed_condition:
                    self._deploy_outcomes.setdefault(failed_path, []).append(False)
                    self._deployed_condition.notify_all()

# ################################################################################################################################

    def _start_process(self, command:'list[str]', environment:'strstrdict', label:'str') -> 'any_':
        """ Starts one of our processes in a session of its own, so the teardown can end the whole
        group - a shell wrapper and whatever it launched included - and drains its output.
        """
        process = subprocess.Popen(
            command,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        # The name stays the same across a restart, which is how the thread of a restarted process
        # is told apart from one that a test left behind
        output_thread = threading.Thread(
            target=self._stream_output, args=(process, label), name=f'zato-environment-output-{label}', daemon=True)
        output_thread.start()

        out = process
        return out

# ################################################################################################################################

    def start(self, extra_environment:'strstrdict') -> 'None':
        """ Starts the server in the foreground with the MLLP listener on the internal port, waits for it and starts
        the pickup listener. The extra environment is what the hot-deployed services read at import time.
        """
        environment = _subprocess_environment()
        environment['Zato_Config_Bind_Port'] = str(self.server_port)
        environment['Zato_Broker_HTTP_Port'] = str(self.broker_port)
        environment['Zato_HL7_MLLP_Port'] = str(self.mllp_internal_port)
        environment.update(self.database_env)
        environment.update(extra_environment)

        self._server_process = self._start_process(
            [_zato_bin, 'start', self.server_directory, '--fg'], environment, 'SERVER')

        # A detached watchdog ends the group once this process is gone - a pytest run killed outright
        # never reaches the cleanup, and a server left behind would go on running and logging
        watchdog_script = (
            f'while kill -0 {os.getpid()} 2>/dev/null; do sleep 5; done; '
            f'kill -- -{self._server_process.pid} 2>/dev/null'
        )
        _ = subprocess.Popen(['/bin/sh', '-c', watchdog_script], start_new_session=True)

        _wait_for_server(self.server_port)

        self._start_listener()

# ################################################################################################################################

    def _start_listener(self) -> 'None':
        """ Starts the file-transfer listener on the pickup directory. The server's own scan only covers
        what was there when it started, so a service written now needs it.
        """
        os.makedirs(self.pickup_directory, exist_ok=True)

        environment = _subprocess_environment()
        environment['Zato_Config_Bind_Port'] = str(self.server_port)
        environment['Zato_Web_Admin_Repo_Dir'] = os.path.join(self.environment_directory, 'web-admin', 'config', 'repo')

        self._listener_process = self._start_process(
            [_zato_python, _listener_path, self.pickup_directory], environment, 'LISTENER')

        # The listener needs a moment to set its directory watch up before a file written lands in it
        time.sleep(_listener_settle_seconds)

# ################################################################################################################################

    def expect_records(self, *fragments:'str') -> 'None':
        """ Marks each output line that contains any of the fragments as provoked deliberately, from now until
        the environment stops. The marking does not depend on when the line is read, which can be after the test
        that provoked it has already completed.
        """
        self._expected_records.extend(fragments)

# ################################################################################################################################

    @contextmanager
    def expected_errors(self) -> 'nonegen':
        """ Marks each output line as provoked deliberately while the block runs, for a test that makes
        the server report errors on purpose, e.g. by stopping Kafka.
        """
        self._is_expected.set()

        try:
            yield
        finally:
            self._is_expected.clear()

# ################################################################################################################################

    def deploy(self, file_name:'str', source:'str') -> 'None':
        """ Writes one module of services into the pickup directory and waits for the server to confirm it.
        """
        file_path = os.path.join(self.pickup_directory, file_name)

        with open(file_path, 'w') as file_handle:
            _ = file_handle.write(source)

        def _is_deployed() -> 'bool':
            out = file_path in self._deployed_paths
            return out

        with self._deployed_condition:
            is_deployed = self._deployed_condition.wait_for(_is_deployed, timeout=_hot_deploy_timeout)

        if not is_deployed:
            raise Exception(f'The listener did not deploy {file_path} within {_hot_deploy_timeout}s')

        print(f'[DEPLOY] Deployed {file_path}')

# ################################################################################################################################

    def deploy_attempt(self, file_name:'str', source:'str') -> 'bool':
        """ Writes one module of services into the pickup directory, waits for the listener to report the outcome
        of this write and returns whether the server deployed the module.
        """
        file_path = os.path.join(self.pickup_directory, file_name)

        with self._deployed_condition:
            outcomes = self._deploy_outcomes.setdefault(file_path, [])
            outcome_count = len(outcomes)

        with open(file_path, 'w') as file_handle:
            _ = file_handle.write(source)

        def _has_outcome() -> 'bool':
            out = len(outcomes) > outcome_count
            return out

        with self._deployed_condition:
            has_outcome = self._deployed_condition.wait_for(_has_outcome, timeout=_hot_deploy_timeout)

        if not has_outcome:
            raise Exception(f'The listener reported no outcome for {file_path} within {_hot_deploy_timeout}s')

        out = outcomes[-1]

        print(f'[DEPLOY] Outcome of {file_path} -> {out}')

        return out

# ################################################################################################################################

    def import_yaml(self, file_name:'str', definitions:'str') -> 'str':
        """ Creates what a YAML file describes by importing it the way a user does. Returns the path of
        the file imported, which a failing run is read from.
        """
        input_path = os.path.join(self.directory, file_name)

        with open(input_path, 'w') as input_file:
            _ = input_file.write(definitions)

        command = [
            _zato_bin, 'enmasse', self.server_directory,
            '--verbose',
            '--import',
            '--input', input_path,
            '--missing-wait-time', _missing_wait_time,
        ]

        environment = _subprocess_environment()
        environment.update(self.database_env)

        reload_counts = get_worker_reload_counts(self.server_directory)

        result = subprocess.run(command, capture_output=True, text=True, timeout=_import_timeout, env=environment)

        if result.returncode != 0:
            raise Exception(f'enmasse import failed:\nstdout: {result.stdout}\nstderr: {result.stderr}')

        # The import returns once the config process has reloaded, and the workers, which serve the channels
        # that it created, reload after it
        wait_for_worker_reload(self.server_directory, reload_counts)

        print(f'[ENMASSE] Imported {input_path}')

        out = input_path
        return out

# ################################################################################################################################

    def client(self, timeout:'floatnone'=None) -> 'AdminClient':
        """ A client invoking services on the server with the environment's own password, with each call bounded
        by the timeout, in seconds, if one is given.
        """
        out = AdminClient(f'http://{Host}:{self.server_port}', self.password, timeout)
        return out

# ################################################################################################################################

    def restart(self, extra_environment:'strstrdict') -> 'None':
        """ Stops the server and starts it again on the same port with everything it had on disk.
        """
        self._stop_processes()
        self.start(extra_environment)

# ################################################################################################################################

    def _stop_processes(self) -> 'None':
        """ Ends the processes in the reverse of the order they started in.
        """

        # The listener goes before the server so that it does not race the server's shutdown
        kill_process_tree(self._listener_process)
        self._listener_process = None

        kill_process_tree(self._server_process)
        self._server_process = None

# ################################################################################################################################

    def stop(self) -> 'None':
        """ Ends the processes and removes the directory and the database.
        """
        if self in _environments:
            _environments.remove(self)

        self._stop_processes()

        # An environment that was never created has no database
        if self.database_env:
            drop_test_database(self.database_env)
            self.database_env = {}

        if os.path.isdir(self.directory):
            shutil.rmtree(self.directory, ignore_errors=True)

        # The processes no longer listen on the ports, so other runs may reserve them
        for reservation in self._reservations:
            reservation.release()

# ################################################################################################################################
# ################################################################################################################################
