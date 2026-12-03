# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# A throwaway Redis that a live suite starts for its server, on a reserved port and without persistence.

# stdlib
import shutil
import socket
import subprocess
import time

# Zato
from live_environment.quickstart import Host
from zato.common.test.process_util import kill_process_tree
from zato.common.test.reservation import PortInUse, start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.test.reservation import PortReservation
    from zato.common.typing_ import strlist

# ################################################################################################################################
# ################################################################################################################################

popen_ = subprocess.Popen[bytes]

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # How long a freshly started Redis has to open its port
    Redis_Wait_Timeout  = 30
    Redis_Poll_Interval = 0.2
    Connect_Timeout     = 1

    # The purpose of the port reservation of Redis
    Redis_Port_Purpose = 'live-suite-redis'

# ################################################################################################################################
# ################################################################################################################################

class LocalRedis:
    """ A started Redis and the reservation of its port.
    """

    def __init__(self, reservation:'PortReservation', process:'popen_') -> 'None':
        self.reservation = reservation
        self.port = reservation.port
        self.process = process

    def stop(self) -> 'None':
        """ Ends Redis and releases its port.
        """
        kill_process_tree(self.process)
        self.reservation.release()

# ################################################################################################################################
# ################################################################################################################################

def _wait_for_tcp_port(port:'int', process:'popen_') -> 'None':
    """ Polls a TCP port until it accepts connections, or raises after the timeout. Raises PortInUse
    when the process listening on it exits first, which is what Redis does when it cannot bind the port.
    """
    deadline = time.monotonic() + ModuleCtx.Redis_Wait_Timeout
    address = (Host, port)

    while time.monotonic() < deadline:

        if process.poll() is not None:
            raise PortInUse(f'Process exited with code {process.returncode} before port {port} accepted connections')

        try:
            with socket.create_connection(address, timeout=ModuleCtx.Connect_Timeout):
                return
        except OSError:
            time.sleep(ModuleCtx.Redis_Poll_Interval)

    raise Exception(f'Port {port} did not accept connections within {ModuleCtx.Redis_Wait_Timeout}s')

# ################################################################################################################################

def start_redis(port:'int') -> 'popen_':
    """ Starts a throwaway Redis with no persistence in its own session.
    """
    command = ['redis-server', '--port', str(port), '--save', '', '--appendonly', 'no']
    out = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    _wait_for_tcp_port(port, out)

    return out

# ################################################################################################################################

def start_local_redis() -> 'LocalRedis':
    """ Starts Redis on a reserved port. Redis binds its port as it starts, so a port taken by a process
    that does not reserve ports is replaced with another one.
    """
    started = start_on_reserved_port(ModuleCtx.Redis_Port_Purpose, start_redis)

    out = LocalRedis(started.reservation, started.result)
    return out

# ################################################################################################################################

def local_requirements() -> 'strlist':
    """ What this machine lacks for a suite to start its Redis.
    """
    out:'strlist' = []

    if not shutil.which('redis-server'):
        out.append('redis-server is not installed')

    return out

# ################################################################################################################################
# ################################################################################################################################
