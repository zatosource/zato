# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The two nodes of an active-standby pair, each in a container of the published Zato image, which is used as it is.
# The current tree, the node binary, the start script and the home directory of each node are mounted into its container,
# and the node starts the Zato server of the container whenever it is active.

# stdlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from http.client import OK
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Zato
from topology import docker, ModuleCtx as TopologyCtx, remove_container, save_container_logs
from zato.common.test.container_output import follow_container_output
from zato.common.test.reservation import reserve_container_name
from zato_links.finder import get_link_directories

# ################################################################################################################################
# ################################################################################################################################

if 0:
    import subprocess
    from topology import Lease
    from zato.common.test.reservation import NameReservation
    from zato.common.typing_ import anydict, strlist, strstrdict

    # Dummy assignments to satisfy type checkers
    Lease = Lease

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger('zato.test.ha_postgresql.nodes')

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The published image that every node runs
    Zato_Image = 'zatosource/zato-4.1:latest'

    # The prefix of the reserved name of the container of each node, followed by the short name of the node
    Container_Prefix = 'zato-ha-test'

    # The repository with the current tree, mounted at its own path
    Repository_Dir = os.environ['ZATO_TEST_BASE_DIR']

    # The node binary, the scheduler binary and the zato command of the current tree
    Node_Binary      = os.path.join(Repository_Dir, 'code', 'bin', '_zato_ha_node')
    Scheduler_Binary = os.path.join(Repository_Dir, 'code', 'bin', '_zato_scheduler')
    Zato_Binary      = os.path.join(Repository_Dir, 'code', 'bin', 'zato')
    Python_Binary    = os.path.join(Repository_Dir, 'code', 'bin', 'py')

    # The module of the retention sweep, which cron runs in a production container
    Retention_Sweep_Module = 'zato.common.pubsub.sql.cleanup'

    # The script that the container runs in place of the entrypoint of the image,
    # and the script that the node runs while it is active
    Start_Script    = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ha-start.sh')
    Server_Launcher = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ha-server.sh')

    # The Redis server that the start script runs in each container, and the HTTP port of the scheduler
    Redis_Port          = 6379
    Scheduler_HTTP_Port = 35202

    # The HTTP port of the queue bridge, which the server requires in its environment - the published image
    # defines it only from the build that added the variable to the image
    Queue_Bridge_Port = 35111

    # The ports of each node, the same on both, as each node has an address of its own
    Server_Port = 17010
    Role_Port   = 35201

    # The addresses of the nodes, by their short names
    Node_IPs = {
        'a': '10.231.77.21',
        'b': '10.231.77.22',
    }

    # How long a request to the role endpoint or to the server may take, in seconds
    Request_Timeout = 2

    # How often the role of a node is read while a test waits for it, in seconds
    Poll_Interval = 0.2

    # How long a container may take to stop gracefully, in seconds
    Stop_Timeout = 20

    # How long a pulled message waits for its acknowledgement, in seconds, short enough for a test to see
    # the messages of lost pull responses handed out again
    Pull_Lease_Seconds = '5'

    # The role in which a node serves requests
    Role_Active = 'Active'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class Timers:
    """ The timers of both nodes, in seconds, which are the defaults of the nodes.
    """
    heartbeat: 'float' = 0.5
    takeover:  'float' = 6.0

    # Whether the nodes run with the settings of a production installation - their own timers, the default pull lease
    # and the default retention limits, none of which the nodes are then given
    is_production: 'bool' = False

    # How many requests to the API server or probes of the database fit in the takeover time,
    # the same as REQUESTS_PER_TAKEOVER of zato_ha_core/src/config.rs
    Requests_Per_Takeover = 2

    @property
    def request_timeout(self) -> 'float':
        """ How long one request of a node to the API server or one probe of the database may take, in seconds.
        """
        out = self.takeover / self.Requests_Per_Takeover
        return out

# ################################################################################################################################
# ################################################################################################################################

class NodeHook:
    """ What a suite prepares for each node before its container starts and removes once the container is removed.
    """

    def before_start(self, node:'Node') -> 'None':
        raise NotImplementedError()

    def after_remove(self, node:'Node') -> 'None':
        raise NotImplementedError()

# ################################################################################################################################
# ################################################################################################################################

@dataclass
class Node:
    """ One node of the pair and the container it runs in.
    """
    short_name: 'str'
    run_dir: 'str'
    network_name: 'str'
    env: 'strstrdict' = field(default_factory=dict)

    # The variables that a fault adds to the environment of the next start, e.g. a preloaded library
    fault_env: 'strstrdict' = field(default_factory=dict)

    # The host directories that a fault mounts into the container at the next start, at the same path
    fault_mounts: 'strlist' = field(default_factory=list)

    # The options of the mount of the run directory, which a mount made later under it by a tool container
    # reaches the container through
    run_dir_options: 'str' = ''

    # The server directory, which the quickstart environment of the node creates
    server_directory: 'str' = ''

    # The service account credentials through which the node reaches the API server of the referee
    service_account_dir: 'str' = ''

    # The reservation of the name of the container, held from the first start of the node until its removal,
    # and that name
    container: 'NameReservation | None' = None
    container_name: 'str' = ''

# ################################################################################################################################

    @property
    def node_name(self) -> 'str':
        out = f'zato-ha-{self.short_name}'
        return out

    @property
    def ip(self) -> 'str':
        out = ModuleCtx.Node_IPs[self.short_name]
        return out

    @property
    def directory(self) -> 'str':
        out = os.path.join(self.run_dir, f'node-{self.short_name}')
        return out

    @property
    def home_dir(self) -> 'str':
        out = os.path.join(self.directory, 'home')
        return out

    @property
    def data_dir(self) -> 'str':
        out = os.path.join(self.home_dir, 'env', 'qs-1')
        return out

    @property
    def scheduler_log_path(self) -> 'str':
        out = os.path.join(self.directory, 'scheduler.log')
        return out

    @property
    def run_log_path(self) -> 'str':
        out = os.path.join(self.directory, 'run-log.jsonl')
        return out

    @property
    def server_url(self) -> 'str':
        out = f'http://{self.ip}:{ModuleCtx.Server_Port}'
        return out

    @property
    def role_url(self) -> 'str':
        out = f'http://{self.ip}:{ModuleCtx.Role_Port}/zato/ha/role'
        return out

    def db_path(self, file_name:'str') -> 'str':
        out = os.path.join(self.data_dir, file_name)
        return out

# ################################################################################################################################

    def prepare(self, lease:'Lease', timers:'Timers') -> 'None':
        """ Creates the directories of the node and fills in its environment with the lease as the referee.
        """
        os.makedirs(self.data_dir, exist_ok=True)

        self.service_account_dir = lease.service_account_dir
        self.env.update(lease.node_env())

        self.env.update({
            'HOME': self.home_dir,
            'Zato_HA_Mode': 'active-standby',
            'Zato_HA_Node_Name': self.node_name,
            'Zato_HA_Role_Port': str(ModuleCtx.Role_Port),
            'Zato_HA_Data_Dir': self.data_dir,
            'Zato_HA_Log_Level': 'info',
            'Zato_Config_Bind_Port': str(ModuleCtx.Server_Port),
            'Zato_Scheduler_Redis_Host': '127.0.0.1',
            'Zato_Scheduler_Redis_Port': str(ModuleCtx.Redis_Port),
            'Zato_Scheduler_HTTP_Port': str(ModuleCtx.Scheduler_HTTP_Port),
            'Zato_Scheduler_Log_Level': 'info',
            'Zato_Queue_Bridge_Port': str(ModuleCtx.Queue_Bridge_Port),
            'Zato_Test_HA_Node_Binary': ModuleCtx.Node_Binary,
            'Zato_Test_Server_Launcher': ModuleCtx.Server_Launcher,
            'Zato_Test_Scheduler_Binary': ModuleCtx.Scheduler_Binary,
            'Zato_Test_Scheduler_Log': self.scheduler_log_path,
            'Zato_Test_Scheduler_Run_Log': self.run_log_path,
            'Zato_Test_Scheduler_Server_Label': self.node_name,
            'Zato_Test_Zato_Binary': ModuleCtx.Zato_Binary,
        })

        # The timers and the pull lease of the tests apply to every pair other than one with production settings.
        if not timers.is_production:
            self.env.update({
                'Zato_HA_Heartbeat_Time': str(timers.heartbeat),
                'Zato_HA_Takeover_Time': str(timers.takeover),
                'Zato_PubSub_Pull_Lease_Seconds': ModuleCtx.Pull_Lease_Seconds,
            })

# ################################################################################################################################

    def _run_command(self) -> 'strlist':
        """ Builds the docker run command of the node.
        """
        out:'strlist' = [
            'run', '-d',
            '--name', self.container_name,
            '--hostname', self.node_name,
            '--network', self.network_name,
            '--ip', self.ip,
            '--user', f'{os.getuid()}:{os.getgid()}',
            '-v', f'{ModuleCtx.Repository_Dir}:{ModuleCtx.Repository_Dir}',
            '-v', f'{self.run_dir}:{self.run_dir}{self.run_dir_options}',
            '-v', f'{ModuleCtx.Start_Script}:/ha-start.sh:ro',
            '-v', f'{self.service_account_dir}:{TopologyCtx.Service_Account_Mount}:ro',
        ]

        for path in self.fault_mounts:
            out.extend(['-v', f'{path}:{path}'])

        # Each linked repository is mounted at its own path, which the links of the repository point to
        link_directories = get_link_directories()

        for link_directory in link_directories:
            out.extend(['-v', f'{link_directory}:{link_directory}:ro'])

        environment = dict(self.env)
        environment['Zato_Test_Server_Directory'] = self.server_directory
        environment.update(self.fault_env)

        for name, value in environment.items():
            out.extend(['-e', f'{name}={value}'])

        out.extend(['--entrypoint', '/bin/bash', ModuleCtx.Zato_Image, '/ha-start.sh'])

        return out

# ################################################################################################################################

    def start(self) -> 'None':
        """ Starts the node in a new container, with the data that its home directory contains.
        """
        # The name of the container is reserved at the first start and each later start reuses it.
        if not self.container:
            prefix = f'{ModuleCtx.Container_Prefix}-{self.short_name}'
            self.container = reserve_container_name(prefix)
            self.container_name = self.container.name

        remove_container(self.container_name)
        command = self._run_command()
        _ = docker(*command)
        follow_container_output(self.container_name, self.node_name, logger)

        logger.info('Node %s started at %s', self.node_name, self.ip)

# ################################################################################################################################

    def stop(self) -> 'None':
        """ Stops the node gracefully, which stops its Zato server first.
        """
        _ = docker('stop', '-t', str(ModuleCtx.Stop_Timeout), self.container_name, check=False)

# ################################################################################################################################

    def kill(self) -> 'None':
        _ = docker('kill', '--signal', 'KILL', self.container_name, check=False)

# ################################################################################################################################

    def pause(self) -> 'None':
        _ = docker('pause', self.container_name)

# ################################################################################################################################

    def unpause(self) -> 'None':
        _ = docker('unpause', self.container_name)

# ################################################################################################################################

    def resume(self) -> 'None':
        """ Starts the stopped container of the node again.
        """
        _ = docker('start', self.container_name)

# ################################################################################################################################

    def remove(self) -> 'None':
        remove_container(self.container_name)

        if self.container:
            self.container.release()
            self.container = None

# ################################################################################################################################

    def save_logs(self, directory:'str') -> 'None':
        save_container_logs(self.container_name, directory)

# ################################################################################################################################

    def run_retention_sweep(self, environment:'strstrdict') -> 'subprocess.CompletedProcess[str]':
        """ Runs one retention sweep of pub/sub inside the container of the node, as cron does, with the given
        environment variables in addition to those of the container.
        """
        args:'strlist' = ['exec']

        for name, value in environment.items():
            args.append('-e')
            args.append(f'{name}={value}')

        args.extend([self.container_name, ModuleCtx.Python_Binary, '-m', ModuleCtx.Retention_Sweep_Module, '--once'])

        out = docker(*args, check=False)
        return out

# ################################################################################################################################

    def read_logs(self) -> 'str':
        """ Returns the output of the container of the node, which contains the log of the node and of its server.
        """
        result = docker('logs', self.container_name, check=False)

        out = result.stdout + result.stderr
        return out

# ################################################################################################################################

    def is_running(self) -> 'bool':
        result = docker('inspect', '--format', '{{.State.Running}}', self.container_name, check=False)

        out = result.stdout.strip() == 'true'
        return out

# ################################################################################################################################

    def read_role(self) -> 'anydict | None':
        """ Returns the role report of the node, or None if its role endpoint does not answer.
        """
        request = Request(self.role_url, method='GET')

        try:
            with urlopen(request, timeout=ModuleCtx.Request_Timeout) as response:
                body = response.read()

        # The node that does not serve requests answers 503 with the same report ..
        except HTTPError as e:
            body = e.read()

        # .. and a node that is down does not answer at all.
        except (URLError, OSError):
            return None

        out = json.loads(body)
        return out

# ################################################################################################################################

    def is_serving(self) -> 'bool':
        """ Returns whether the role endpoint of the node answers 200, by which HAProxy sends clients to its server.
        """
        try:
            with urlopen(self.role_url, timeout=ModuleCtx.Request_Timeout) as response:
                out = response.status == OK
        except (OSError, URLError):
            out = False

        return out

# ################################################################################################################################

    def is_active(self) -> 'bool':
        report = self.read_role()

        if report is None:
            out = False
        elif report['isolated']:
            out = False
        else:
            out = report['role'] == ModuleCtx.Role_Active

        return out

# ################################################################################################################################

    def wait_for_role(self, roles:'strlist', timeout:'float') -> 'anydict':
        """ Waits until the node reports one of the given roles and returns its report.
        """
        deadline = time.monotonic() + timeout
        report = None

        while time.monotonic() < deadline:
            report = self.read_role()

            if report is not None:
                if report['role'] in roles:
                    return report

            time.sleep(ModuleCtx.Poll_Interval)

        raise Exception(f'Node {self.node_name} not in any of {roles} after {timeout}s, last report -> {report}')

# ################################################################################################################################

    def is_server_up(self) -> 'bool':
        """ Returns whether the Zato server of the node answers its ping endpoint.
        """
        request = Request(f'{self.server_url}/zato/ping', method='GET')

        try:
            with urlopen(request, timeout=ModuleCtx.Request_Timeout) as response:
                out = response.status == OK
        except (OSError, URLError):
            out = False

        return out

# ################################################################################################################################

    def wait_until_server_up(self, timeout:'float') -> 'float':
        """ Waits until the Zato server of the node answers and returns how long it took, in seconds.
        """
        start = time.monotonic()
        deadline = start + timeout

        while not self.is_server_up():
            if time.monotonic() > deadline:
                logs = docker('logs', '--tail', '80', self.container_name, check=False)
                raise Exception(f'Server of {self.node_name} not up after {timeout}s:\n{logs.stdout}{logs.stderr}')
            time.sleep(ModuleCtx.Poll_Interval)

        out = time.monotonic() - start
        return out

# ################################################################################################################################

    def read_generation_file(self) -> 'int':
        """ Returns the highest generation the node has persisted, or 0 if it has persisted none.
        """
        path = self.db_path('ha-generation')

        if not os.path.exists(path):
            return 0

        with open(path) as generation_file:
            value = generation_file.read()

        out = int(value.strip())
        return out

# ################################################################################################################################
# ################################################################################################################################

def is_named_by_record(node:'Node', record:'anydict | None') -> 'bool':
    """ Whether a referee record names the node as the active one at the generation that the node reports.
    """
    if record is None:
        return False

    report = node.read_role()

    if report is None:
        return False

    out = record['active_node'] == node.node_name and record['generation'] == report['generation']
    return out

# ################################################################################################################################
# ################################################################################################################################
