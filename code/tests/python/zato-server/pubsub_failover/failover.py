# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The servers of the active-standby suites, each of which runs in a container of the test runtime image
# with the current tree mounted, on the network of the host, against one shared pub/sub database.

# stdlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.client import OK
from urllib.error import URLError
from urllib.request import Request, urlopen

# Zato
from scheduler_streams import ModuleCtx as SchedulerStreamsCtx
from zato.common.queue_bridge import Stream_Prefix_Variable as Queue_Bridge_Stream_Prefix_Variable
from zato.common.test.conftest_base_pubsub import Expected_Record_Marker, find_free_port
from zato.common.test.container_output import follow_container_output, has_exited_since
from zato.common.test.progress import report, WaitProgress
from zato.common.test.pubsub_database import connect, get_runtime_dir
from zato.common.typing_ import cast_
from zato_container import Image_Name
from zato_links.finder import get_link_directories

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from conftest import FailoverEnvironment
    from zato.common.test.conftest_base_pubsub import SessionState
    from zato.common.test.pubsub_database import PubSubDatabase
    from zato.common.typing_ import dictlist, strlist, strstrdict

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger('zato.test.pubsub_failover')

# ################################################################################################################################
# ################################################################################################################################

# The image the servers run in and the tree that is mounted into it under its own path.
_runtime_image = Image_Name
_repository_dir = os.environ['ZATO_TEST_BASE_DIR']

# The name of the server of a quickstart environment.
_server_name = 'server1'

# The home directory of the zato user of the image.
_container_home = '/opt/zato'

# The zato command, which the launcher of a container runs with the arguments of the start command of a server.
_zato_binary = os.path.join(_repository_dir, 'code', 'bin', 'zato')

# The program that a container runs, which passes the signal of docker stop to the server.
_launcher_path = os.path.join(os.path.dirname(__file__), 'launcher.sh')

# The variable with the port of the HTTP query API of the queue bridge, which each server reads on the network of the host.
_queue_bridge_port_variable = 'Zato_Queue_Bridge_Port'

# The variables with the prefixes of the queue bridge and scheduler streams of this test process, which the root conftest
# sets and which a container does not inherit, so that a quickstart of a step running at the same time,
# which deletes the keys in the zato: namespace, does not delete the streams that the servers read.
_stream_prefix_variables = (Queue_Bridge_Stream_Prefix_Variable, SchedulerStreamsCtx.Stream_Prefix_Variable)

# How long a server may take to answer its ping endpoint after its container started, in seconds.
_ready_timeout_seconds = 180

# How often the ping endpoint is checked, in seconds.
_ping_poll_seconds = 0.5

# How long a ping may take, in seconds.
_ping_timeout_seconds = 2

# How long a container may take to stop gracefully, in seconds.
_stop_timeout_seconds = 10

# How long a pulled message waits for its acknowledgement, in seconds, short enough for a test to see
# the messages of lost pull responses handed out again.
_pull_lease_seconds = '5'

# The controller script next to this module.
_controller_path = os.path.join(os.path.dirname(__file__), 'controller.py')

# How often the events of the controller are read while a test waits for a switch, in seconds.
_controller_poll_seconds = 0.5

# How long a link proxy may take to answer its control endpoint after its process started, in seconds.
_proxy_ready_timeout_seconds = 30

# The takeovers that the audit log of a server recorded, with the previous and the new generation of each.
_audit_takeover_query = """
select p.value, g.value
from event e
join event_attr p on p.event_id = e.id and p.name = 'previous_generation'
join event_attr g on g.event_id = e.id and g.name = 'generation'
where e.source = 'pubsub' and e.event_type = 'takeover'
order by e.id
"""

# The records of a server that the kills, takeovers and database outages of the suites provoke - an operation
# that a component retries until the database is available again, a delivery that a terminated session interrupts,
# and a pooled connection that could not be closed after its session or link was lost.
_provoked_records = (
    'could not complete a database operation, retrying until it completes',
    'PubSub delivery error for sub_key',
    'Exception terminating connection <pg8000',
    'Exception closing connection <pg8000',
)

# ################################################################################################################################
# ################################################################################################################################

class _ProvokedRecordFilter(logging.Filter):
    """ Puts the marker of expected records in front of each line of the output of a server
    that contains a record which the suites provoke.
    """
    def filter(self, record:'logging.LogRecord') -> 'bool':
        text = record.getMessage()

        for fragment in _provoked_records:
            if fragment in text:
                record.msg = f'{Expected_Record_Marker} {record.msg}'
                break

        return True

# The logger of the output of the containers of the servers.
_container_logger = logging.getLogger('zato.test.pubsub_failover.container')
_container_logger.addFilter(_ProvokedRecordFilter())

# ################################################################################################################################
# ################################################################################################################################

@dataclass
class ContainerServer:
    """ One Zato server of the pair, with the container it runs in.
    """
    name: 'str'
    container_name: 'str'
    server_directory: 'str'
    port: 'int'
    broker_port: 'int'
    env: 'strstrdict' = field(default_factory=dict)

    @property
    def base_url(self) -> 'str':
        out = f'http://127.0.0.1:{self.port}'
        return out

    @property
    def ping_url(self) -> 'str':
        out = f'{self.base_url}/zato/ping'
        return out

# ################################################################################################################################
# ################################################################################################################################

def docker(*args:'str', check:'bool'=True) -> 'subprocess.CompletedProcess[str]':
    out = subprocess.run(['docker', *args], capture_output=True, text=True, check=check)
    return out

# ################################################################################################################################

def _container_command(server:'ContainerServer', action:'str') -> 'strlist':
    """ Builds the docker run or docker create command of a server.
    """
    runtime_dir = get_runtime_dir()

    out:'strlist' = [
        'docker', action,
        '--name', server.container_name,
        '--network', 'host',
        '--user', f'{os.getuid()}:{os.getgid()}',
        '-e', f'HOME={_container_home}',
        '-e', f'Zato_Test_Zato_Binary={_zato_binary}',
        '-v', f'{_repository_dir}:{_repository_dir}',
        '-v', f'{runtime_dir}:{runtime_dir}',
    ]

    # Each linked repository is mounted at its own path, which the links of the repository point to
    link_directories = get_link_directories()

    for link_directory in link_directories:
        out.extend(['-v', f'{link_directory}:{link_directory}:ro'])

    for name, value in server.env.items():
        out.extend(['-e', f'{name}={value}'])

    # The managed modes resolve their host names through the resolver library, which the server preloads from the same path.
    if preload := os.environ.get('LD_PRELOAD', ''):
        preload_dir = os.path.dirname(preload)
        out.extend(['-e', f'LD_PRELOAD={preload}'])
        out.extend(['-v', f'{preload_dir}:{preload_dir}:ro'])

    out.extend([
        '--entrypoint', _launcher_path,
        _runtime_image,
        'start', server.server_directory, '--fg',
    ])

    return out

# ################################################################################################################################

def build_server_env(server:'ContainerServer', database:'PubSubDatabase') -> 'None':
    """ Fills in the environment of a server - its ports, the shared Zato database
    and the files of its own environment.
    """
    server.env['Zato_Config_Bind_Port'] = str(server.port)
    server.env['Zato_Broker_HTTP_Port'] = str(server.broker_port)
    server.env['Zato_Database_Generation_File'] = os.path.join(server.server_directory, 'database-generation')
    server.env['Zato_PubSub_Pull_Lease_Seconds'] = _pull_lease_seconds
    server.env[_queue_bridge_port_variable] = os.environ[_queue_bridge_port_variable]
    server.env.update(database.env)

    for variable in _stream_prefix_variables:
        server.env[variable] = os.environ[variable]

# ################################################################################################################################

def copy_server_environment(
    source:'SessionState',
    target:'SessionState',
    quickstart_prefix:'str',
    parent_dir:'str',
    ) -> 'str':
    """ Copies the quickstart environment of a server into a new directory for another server of the same configuration
    database, which has the secret key and the identity of the server that quickstart created in that database,
    and returns the server directory of the copy.
    """
    source_directory = cast_('str', source.quickstart_directory)

    target.quickstart_directory = tempfile.mkdtemp(prefix=quickstart_prefix, dir=parent_dir)
    _ = shutil.copytree(source_directory, target.quickstart_directory, symlinks=True, dirs_exist_ok=True)

    out = os.path.join(target.quickstart_directory, _server_name)

    # The logging configuration refers to the log directory of its server by an absolute path
    logging_conf_path = os.path.join(out, 'config', 'repo', 'logging.conf')

    with open(logging_conf_path) as logging_conf_file:
        logging_conf = logging_conf_file.read()

    logging_conf = logging_conf.replace(source_directory, target.quickstart_directory)

    with open(logging_conf_path, 'w') as logging_conf_file:
        _ = logging_conf_file.write(logging_conf)

    return out

# ################################################################################################################################

def run_container(server:'ContainerServer') -> 'None':
    """ Starts a server in a new container.
    """
    _ = docker('rm', '-f', '-v', server.container_name, check=False)

    command = _container_command(server, 'run')
    command.insert(2, '-d')

    report(f'Starting server {server.name} in container {server.container_name}')
    _ = subprocess.run(command, capture_output=True, text=True, check=True)
    follow_container_output(server.container_name, server.name, _container_logger)

# ################################################################################################################################

def create_container(server:'ContainerServer') -> 'None':
    """ Creates the stopped container of a standby server.
    """
    _ = docker('rm', '-f', '-v', server.container_name, check=False)
    command = _container_command(server, 'create')
    report(f'Creating the stopped container {server.container_name} of the standby server {server.name}')
    _ = subprocess.run(command, capture_output=True, text=True, check=True)
    follow_container_output(server.container_name, server.name, _container_logger)

# ################################################################################################################################

def remove_container(server:'ContainerServer') -> 'None':
    report(f'Removing container {server.container_name}')
    _ = docker('rm', '-f', '-v', server.container_name, check=False)

# ################################################################################################################################

def get_container_state(server:'ContainerServer') -> 'str':
    """ Returns the state of a container - created, running, paused or exited.
    """
    result = docker('inspect', '--format', '{{.State.Status}}', server.container_name)
    out = result.stdout.strip()
    return out

# ################################################################################################################################

def is_server_up(server:'ContainerServer') -> 'bool':
    request = Request(server.ping_url, method='GET')

    try:
        with urlopen(request, timeout=_ping_timeout_seconds) as response:
            out = response.status == OK
    except (OSError, URLError):
        out = False

    return out

# ################################################################################################################################

def wait_until_up(server:'ContainerServer', timeout_seconds:'float'=_ready_timeout_seconds) -> 'float':
    """ Waits until a server answers its ping endpoint and returns how long it took, in seconds.
    """
    start = time.monotonic()
    deadline = start + timeout_seconds
    started_at = datetime.now(timezone.utc)
    progress = WaitProgress(f'server {server.name} to respond to pings')

    while not is_server_up(server):

        # A container that stopped while the server was awaited does not start the server ..
        if has_exited_since(server.container_name, started_at):
            logs = docker('logs', '--tail', '50', server.container_name, check=False)
            raise Exception(f'Server {server.name} exited before it was ready:\n{logs.stdout}{logs.stderr}')

        # .. and neither does one that is not ready in time.
        if time.monotonic() > deadline:
            logs = docker('logs', '--tail', '50', server.container_name, check=False)
            raise Exception(f'Server {server.name} not ready after {timeout_seconds}s:\n{logs.stdout}{logs.stderr}')

        progress.update()
        time.sleep(_ping_poll_seconds)

    out = time.monotonic() - start
    logger.info('Server %s ready after %.1fs', server.name, out)
    progress.finish(f'Server {server.name} responds to pings')

    return out

# ################################################################################################################################

def save_container_logs(server:'ContainerServer', directory:'str') -> 'None':
    """ Copies the output of a container into a file, so that it outlives the container.
    """
    result = docker('logs', server.container_name, check=False)
    path = os.path.join(directory, f'{server.container_name}.log')

    with open(path, 'a') as log_file:
        _ = log_file.write(result.stdout)
        _ = log_file.write(result.stderr)

# ################################################################################################################################
# ################################################################################################################################

def read_generation(database:'PubSubDatabase') -> 'int':
    """ Returns the generation that the active server recorded in the shared database.
    """
    connection = connect(database)

    try:
        cursor = connection.cursor()
        cursor.execute('select generation from zato_active where id = 1')
        rows = cursor.fetchall()
        out = rows[0][0]
    finally:
        connection.close()

    return out

# ################################################################################################################################

def wait_for_generation(database:'PubSubDatabase', generation:'int', timeout_seconds:'float') -> 'float':
    """ Waits until the shared database records at least the given generation and returns how long it took.
    """
    start = time.monotonic()
    deadline = start + timeout_seconds
    progress = WaitProgress(f'the shared database to record generation {generation}')

    while read_generation(database) < generation:
        if time.monotonic() > deadline:
            raise Exception(f'Generation {generation} not reached after {timeout_seconds}s')
        progress.update()
        time.sleep(_ping_poll_seconds)

    progress.finish(f'The shared database records generation {generation}')

    out = time.monotonic() - start
    return out

# ################################################################################################################################

def read_audit_rows(database:'PubSubDatabase', query:'str') -> 'list':
    """ Returns the rows of a query against the audit log in the shared Zato database of the pair.
    """
    connection = connect(database)

    try:
        cursor = connection.cursor()
        _ = cursor.execute(query)
        out = list(cursor.fetchall())
    finally:
        connection.close()

    return out

# ################################################################################################################################

def read_audit_takeovers(database:'PubSubDatabase', after_generation:'int') -> 'list[tuple[int, int]]':
    """ Returns the previous and the new generation of each takeover that the audit log of a server recorded
    above the given generation, in the order of the takeovers.
    """
    out:'list[tuple[int, int]]' = []

    for previous_value, generation_value in read_audit_rows(database, _audit_takeover_query):
        generation = int(generation_value)
        if generation > after_generation:
            out.append((int(previous_value), generation))

    return out

# ################################################################################################################################

def reset_pair(env:'FailoverEnvironment') -> 'int':
    """ Makes server A the active server and server B a stopped standby, and returns the current generation.
    """
    _ = docker('rm', '-f', '-v', env.server_b.container_name, check=False)
    run_container(env.server_a)
    _ = wait_until_up(env.server_a)
    create_container(env.server_b)

    out = read_generation(env.database)
    return out

# ################################################################################################################################
# ################################################################################################################################

class Controller:
    """ The controller script, run as a process of its own for one active and one standby server.
    """

    def __init__(self, active:'ContainerServer', standby:'ContainerServer', events_path:'str') -> 'None':
        self.active = active
        self.standby = standby
        self.events_path = events_path
        self.process:'subprocess.Popen[bytes] | None' = None

    def start(self, interval_seconds:'float'=1.0, max_failures:'int'=3) -> 'None':
        if os.path.exists(self.events_path):
            os.remove(self.events_path)

        command = [
            sys.executable, _controller_path,
            '--active', self.active.container_name,
            '--active-ping-url', self.active.ping_url,
            '--standby', self.standby.container_name,
            '--standby-ping-url', self.standby.ping_url,
            '--interval', str(interval_seconds),
            '--failures', str(max_failures),
            '--events', self.events_path,
        ]

        report(f'Starting the controller, active server {self.active.name}, standby server {self.standby.name}')
        self.process = subprocess.Popen(command)

    def get_switch_count(self) -> 'int':
        """ Returns how many times the controller has exchanged the roles of the servers so far.
        """
        out = 0

        for event in self.read_events():
            if event['event'] == 'switched':
                out += 1

        return out

    def wait_for_switch(self, timeout_seconds:'float') -> 'None':
        """ Waits until the controller has exchanged the roles of the servers, while it continues to run.
        """
        deadline = time.monotonic() + timeout_seconds
        progress = WaitProgress('the controller to exchange the roles of the servers')

        while self.get_switch_count() == 0:
            assert time.monotonic() < deadline, self.read_events()
            progress.update()
            time.sleep(_controller_poll_seconds)

        progress.finish('The controller exchanged the roles of the servers')

    def stop(self) -> 'None':
        if self.process and self.process.poll() is None:
            self.process.kill()
            _ = self.process.wait()

    def read_events(self) -> 'dictlist':
        out:'dictlist' = []

        with open(self.events_path) as events_file:
            for line in events_file:
                out.append(json.loads(line))

        return out

# ################################################################################################################################
# ################################################################################################################################

class LinkProxy:
    """ A TCP proxy, run as a process of its own, in front of one port of a server - its link to the database
    or its HTTP endpoint - which a test cuts and restores through the control endpoint of the proxy.
    """

    def __init__(self, listen_port:'int', upstream_port:'int', log_path:'str') -> 'None':
        self.listen_port = listen_port
        self.upstream_port = upstream_port
        self.control_port = find_free_port()
        self.log_path = log_path
        self.process:'subprocess.Popen[bytes] | None' = None

    def start(self) -> 'None':
        command = [
            sys.executable, '-m', 'zato.common.test.tcp_proxy',
            '--listen-port', str(self.listen_port),
            '--control-port', str(self.control_port),
            '--upstream-port', str(self.upstream_port),
        ]

        with open(self.log_path, 'wb') as log_file:
            self.process = subprocess.Popen(command, stdout=log_file, stderr=subprocess.STDOUT)

        report(f'Starting the link proxy on port {self.listen_port}, pointed at port {self.upstream_port}')

        # The proxy is ready once its control endpoint answers.
        deadline = time.monotonic() + _proxy_ready_timeout_seconds
        progress = WaitProgress(f'the link proxy to accept commands on port {self.control_port}')

        while True:
            try:
                _ = self.command('release')
                progress.finish(f'The link proxy accepts commands on port {self.control_port}')
                return
            except OSError:
                if time.monotonic() > deadline:
                    raise
                progress.update()
                time.sleep(_ping_poll_seconds)

    def command(self, name:'str') -> 'int':
        """ Sends one command to the control endpoint of the proxy and returns its numeric result.
        """
        url = f'http://127.0.0.1:{self.control_port}/{name}'

        with urlopen(url, timeout=_ping_timeout_seconds) as response:
            out = int(response.read())

        return out

    def stop(self) -> 'None':
        if self.process and self.process.poll() is None:
            self.process.kill()
            _ = self.process.wait()

# ################################################################################################################################
# ################################################################################################################################

def get_failover_dir() -> 'str':
    """ Returns the directory of the runtime data of the active-standby suites.
    """
    out = os.path.join(get_runtime_dir(), 'failover')
    os.makedirs(out, exist_ok=True)

    return out

# ################################################################################################################################
# ################################################################################################################################
