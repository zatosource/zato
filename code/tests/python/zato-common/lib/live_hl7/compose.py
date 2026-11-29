# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import subprocess
from functools import cache

# Zato
from zato.common.test.reservation import hold_run_name, is_run_name_live

# Live containers
from live_containers.docker import has_docker

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from zato.common.typing_ import bytesnone, strlist, strstrdict

# ################################################################################################################################
# ################################################################################################################################

# Each stack has a network of its own, so that its db is the only db its services see - the network of this prefix
# is joined on top of it, by the few services one system reaches in another by name. Every process of one run of make
# shares one such network.
Network_Prefix = 'zato-hl7-live'

# The placeholder that the compose files interpolate with the name of that network
Network_Variable = 'HL7_LIVE_NETWORK'

# The entry containers use to reach services on the host
Host_Gateway = 'host.docker.internal'

# What a suite checks before it decides whether to skip, named here as well since it is this module every suite imports it from
has_docker = has_docker

# ################################################################################################################################
# ################################################################################################################################

@cache
def get_network_name() -> 'str':
    """ Returns the name of the shared network of the run of make that this process belongs to.
    """
    out = hold_run_name(Network_Prefix)
    return out

# ################################################################################################################################

def remove_network(name:'str') -> 'None':
    """ Removes a shared network, which Docker does only when no container is attached to it.
    """
    _ = subprocess.run(['docker', 'network', 'rm', name], capture_output=True, check=False)

# ################################################################################################################################

def _remove_stale_networks(name:'str') -> 'None':
    """ Removes the shared networks of the runs that no process holds any longer, other than the network of the name.
    """
    name_filter = f'name=^{Network_Prefix}-'
    command = ['docker', 'network', 'ls', '--format', '{{.Name}}', '--filter', name_filter]

    output = subprocess.check_output(command, text=True)

    for network_name in output.split():

        if network_name == name:
            continue

        if is_run_name_live(network_name):
            continue

        remove_network(network_name)

# ################################################################################################################################

def ensure_network(name:'str') -> 'None':
    """ Creates the shared network unless it exists.
    """
    _remove_stale_networks(name)

    inspect = subprocess.run(['docker', 'network', 'inspect', name], capture_output=True, check=False)

    if inspect.returncode != 0:
        _ = subprocess.run(['docker', 'network', 'create', name], capture_output=True, check=True)

# ################################################################################################################################

def ensure_volume(name:'str') -> 'None':
    """ Creates a volume unless it exists - one a compose file declares external, so that the stack's stop leaves it be.
    """
    inspect = subprocess.run(['docker', 'volume', 'inspect', name], capture_output=True, check=False)

    if inspect.returncode != 0:
        _ = subprocess.run(['docker', 'volume', 'create', name], capture_output=True, check=True)

# ################################################################################################################################

def remove_volume(name:'str') -> 'None':
    """ Removes a volume, if there is one.
    """
    _ = subprocess.run(['docker', 'volume', 'rm', name], capture_output=True, check=False)

# ################################################################################################################################

def _decode(data:'bytes') -> 'str':
    out = data.decode('utf8', 'replace')
    return out

# ################################################################################################################################
# ################################################################################################################################

class ComposeStack:
    """ One docker compose project - a system's containers, started and stopped together.
    """

    def __init__(self, project_name:'str', compose_path:'str', environment:'strstrdict', network_name:'str') -> 'None':
        self.project_name = project_name
        self.compose_path = compose_path
        self.environment = environment
        self.network_name = network_name

# ################################################################################################################################

    def _command(self, *arguments:'str') -> 'strlist':
        out = ['docker', 'compose', '-p', self.project_name, '-f', self.compose_path]
        out.extend(arguments)

        return out

# ################################################################################################################################

    def _environment(self) -> 'strstrdict':
        """ The process environment plus the placeholders the compose file interpolates.
        """
        out = dict(os.environ)
        out.update(self.environment)
        out[Network_Variable] = self.network_name

        return out

# ################################################################################################################################

    def _run(self, arguments:'strlist', *, check:'bool', input_data:'bytesnone'=None) -> 'subprocess.CompletedProcess[bytes]':
        environment = self._environment()

        out = subprocess.run(arguments, env=environment, input=input_data, capture_output=True, check=False)

        if check:
            if out.returncode != 0:
                command = ' '.join(arguments)
                stderr = _decode(out.stderr)
                raise Exception(f'Command failed ({out.returncode}): {command}\n{stderr}')

        return out

# ################################################################################################################################

    def start(self) -> 'None':
        """ Pulls what is missing and starts every service, waiting for none of them.
        """
        ensure_network(self.network_name)

        command = self._command('up', '-d')
        _ = self._run(command, check=True)

# ################################################################################################################################

    def stop(self) -> 'None':
        """ Removes the containers, their volumes and anything left over from an earlier run, and the shared network
        once no other stack of the run is attached to it.
        """
        command = self._command('down', '-v', '--remove-orphans')
        _ = self._run(command, check=False)

        remove_network(self.network_name)

# ################################################################################################################################

    def logs(self, service:'str'='') -> 'str':
        """ The output of one service, or of all of them.
        """
        if service:
            command = self._command('logs', '--no-color', service)
        else:
            command = self._command('logs', '--no-color')

        result = self._run(command, check=False)

        out = _decode(result.stdout) + _decode(result.stderr)
        return out

# ################################################################################################################################

    def follow_logs(self) -> 'None':
        """ Streams the output of every service to this process's own stdout until interrupted - the services
        keep running when the stream ends.
        """
        command = self._command('logs', '--follow', '--no-color')
        self._run_attached(command)

# ################################################################################################################################

    def follow_exec(self, service:'str', arguments:'strlist') -> 'Iterator[str]':
        """ Runs a command inside a running service and yields its output line by line until interrupted - for a
        system that logs to a file of its own rather than to its container's output.
        """
        command = self._command('exec', '-T', service)
        command.extend(arguments)

        process = subprocess.Popen(command, env=self._environment(), stdout=subprocess.PIPE, text=True)
        stdout = process.stdout

        if stdout is None:
            raise Exception(f'No stdout from {command}')

        try:
            for line in stdout:
                yield line.rstrip('\n')
        except KeyboardInterrupt:
            pass
        finally:
            process.terminate()

# ################################################################################################################################

    def _run_attached(self, command:'strlist') -> 'None':
        try:
            _ = subprocess.run(command, env=self._environment(), check=False)
        except KeyboardInterrupt:
            pass

# ################################################################################################################################

    def exec_raw(self, service:'str', arguments:'strlist', *, input_data:'bytesnone'=None) -> 'bytes':
        """ Runs a command inside a running service and returns its output as bytes, failing on a non-zero exit.
        """
        command = self._command('exec', '-T', service)
        command.extend(arguments)

        result = self._run(command, check=True, input_data=input_data)

        out = result.stdout
        return out

# ################################################################################################################################

    def exec_status(self, service:'str', arguments:'strlist') -> 'int':
        """ Runs a command inside a running service and returns its exit code, for a command whose exit code is the answer.
        """
        command = self._command('exec', '-T', service)
        command.extend(arguments)

        result = self._run(command, check=False)

        out = result.returncode
        return out

# ################################################################################################################################

    def exec(self, service:'str', arguments:'strlist', *, input_data:'bytesnone'=None) -> 'str':
        """ Runs a command inside a running service and returns its output as text, failing on a non-zero exit.
        """
        output = self.exec_raw(service, arguments, input_data=input_data)

        out = _decode(output)
        return out

# ################################################################################################################################

    def run_raw(self, service:'str', arguments:'strlist', *, input_data:'bytesnone'=None) -> 'bytes':
        """ Runs a one-off container of a service alone, without its dependencies, and returns its output as bytes.
        """
        command = self._command('run', '--rm', '-T', '--no-deps', service)
        command.extend(arguments)

        result = self._run(command, check=True, input_data=input_data)

        out = result.stdout
        return out

# ################################################################################################################################

    def run(self, service:'str', arguments:'strlist', *, input_data:'bytesnone'=None) -> 'str':
        """ Runs a one-off container of a service and returns its output as text, failing on a non-zero exit.
        """
        output = self.run_raw(service, arguments, input_data=input_data)

        out = _decode(output)
        return out

# ################################################################################################################################

    def restart(self, service:'str') -> 'None':
        """ Restarts one service's container, keeping the container and everything written inside it.
        """
        command = self._command('restart', service)
        _ = self._run(command, check=True)

# ################################################################################################################################

    def is_running(self, service:'str') -> 'bool':
        """ True when the service has a running container.
        """
        command = self._command('ps', '--status', 'running', '-q', service)
        result = self._run(command, check=False)

        container_ids = _decode(result.stdout).strip()

        out = container_ids != ''
        return out

# ################################################################################################################################

    def exited_services(self) -> 'strlist':
        """ The services whose container has stopped - what a wait for readiness has to know about, since
        a system whose container is gone is not going to answer.
        """
        command = self._command('ps', '--status', 'exited', '--format', '{{.Service}}')
        result = self._run(command, check=False)

        out:'strlist' = []

        for line in _decode(result.stdout).splitlines():
            if line.strip():
                out.append(line.strip())

        return out

# ################################################################################################################################
# ################################################################################################################################
