# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys
from shutil import rmtree
from subprocess import DEVNULL, Popen
from tempfile import mkdtemp
from time import sleep, time
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'lib')))

# pytest
import pytest

# Redis
from redis import Redis
from redis.exceptions import RedisError

# Zato
from certificates import generate_certificates
from zato.common.test.reservation import is_port_free, PortInUse, start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from certificates import CertificatePaths
    from zato.common.typing_ import stranydict

    certificatesgen = Iterator[CertificatePaths]
    servergen = Iterator[stranydict]

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The purpose under which the port of the TLS-only server is reserved, which is never the port
    # of the plain localhost server that the plain tests use nor the default port of a Sentinel
    TLS_Port_Purpose = 'redis-tls'

    # How long to wait for the TLS server to become ready, in seconds
    Ready_Timeout = 30

    # How long to sleep between readiness checks, in seconds
    Ready_Sleep = 0.1

    # How long each readiness check may take before it is abandoned, in seconds -
    # without it, a handshake against a port held by an unrelated process would hang forever
    Ready_Socket_Timeout = 2

# ################################################################################################################################
# ################################################################################################################################

class TLSServer(NamedTuple):
    """ A running TLS-only server and the connection details that the tests point the environment at.
    """
    process: 'Popen[bytes]'
    details: 'stranydict'

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def certificate_paths() -> 'certificatesgen':
    """ Generates the throwaway CA along with server and client certificates once per session.
    """
    directory = mkdtemp(prefix='zato-redis-certificates-')

    out = generate_certificates(directory)
    yield out

    rmtree(directory, ignore_errors=True)

# ################################################################################################################################

def _wait_until_ready(details:'stranydict', process:'Popen') -> 'None':
    """ Polls the TLS server until it accepts encrypted connections, up to a timeout.
    """
    deadline = time() + ModuleCtx.Ready_Timeout

    while time() < deadline:

        # There is no point in waiting further if the server already exited,
        # e.g. because its port is taken or the certificates are unreadable.
        if process.poll() is not None:
            raise Exception(f'Redis TLS server exited with code {process.returncode}')

        conn = Redis(
            host=details['host'],
            port=details['port'],
            ssl=True,
            ssl_ca_certs=details['ssl_ca_file'],
            socket_connect_timeout=ModuleCtx.Ready_Socket_Timeout,
            socket_timeout=ModuleCtx.Ready_Socket_Timeout,
        )
        try:
            # A successful ping means the server is up and TLS works ..
            _ = conn.ping()
            conn.close()
            return
        except RedisError:
            # .. otherwise, the server is still starting up.
            conn.close()
            sleep(ModuleCtx.Ready_Sleep)

    raise Exception(f'Redis TLS server did not become ready within {ModuleCtx.Ready_Timeout}s')

# ################################################################################################################################

@pytest.fixture(scope='session')
def redis_tls_server(certificate_paths:'CertificatePaths') -> 'servergen':
    """ A local redis-server process on a reserved port that accepts TLS connections only -
    started directly as the current user, not in a container.
    """
    def start(port:'int') -> 'TLSServer':

        command = [
            'redis-server',
            '--port', '0',
            '--tls-port', str(port),
            '--tls-cert-file', certificate_paths.server_cert,
            '--tls-key-file', certificate_paths.server_key,
            '--tls-ca-cert-file', certificate_paths.ca_cert,
            '--tls-auth-clients', 'no',
            '--save', '',
            '--appendonly', 'no',
        ]

        process = Popen(command, stdout=DEVNULL, stderr=DEVNULL)

        # The connection details the tests point the environment at ..
        details:'stranydict' = {
            'host': 'localhost',
            'port': port,
            'db': 0,
            'ssl': True,
            'ssl_ca_file': certificate_paths.ca_cert,
            'ssl_verify': True,
        }

        try:
            _wait_until_ready(details, process)

        # .. a server that exited while another process holds its port is started again on another port.
        except Exception:
            if process.poll() is not None:
                if not is_port_free(port):
                    raise PortInUse(f'Redis TLS server could not bind port {port}') from None
            raise

        out = TLSServer(process, details)
        return out

    started = start_on_reserved_port(ModuleCtx.TLS_Port_Purpose, start)
    server = started.result

    yield server.details

    server.process.terminate()
    _ = server.process.wait()

    started.reservation.release()

# ################################################################################################################################
# ################################################################################################################################
