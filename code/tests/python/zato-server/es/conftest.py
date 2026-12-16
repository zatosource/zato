# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys
from shutil import rmtree
from tempfile import mkdtemp

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'zato-common', 'lib')))

# pytest
import pytest

# Zato
from certificates import generate_certificates
from es_server import start_es, stop_es
from zato.common.test.reservation import start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from certificates import CertificatePaths
    from es_server import ESServer

    certificatesgen = Iterator[CertificatePaths]
    servergen = Iterator[ESServer]

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The purposes under which the HTTP ports of the instances are reserved
    ES_Port_Purpose     = 'es-plain'
    ES_TLS_Port_Purpose = 'es-tls'

    # The password of the built-in superuser in the TLS instance
    Password = 'test-es-password'

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def certificate_paths() -> 'certificatesgen':
    """ Generates the throwaway CA along with server and client certificates once per session,
    plus a combined client pem for mutual TLS tests.
    """
    directory = mkdtemp(prefix='zato-es-certificates-')

    out = generate_certificates(directory)

    # The Elasticsearch client expects the client certificate and its key combined in one pem file
    client_pem = os.path.join(directory, 'client.pem')

    with open(out.client_key, 'rb') as key_file:
        key_data = key_file.read()

    with open(out.client_cert, 'rb') as cert_file:
        cert_data = cert_file.read()

    with open(client_pem, 'wb') as pem_file:
        _ = pem_file.write(key_data + cert_data)

    yield out

    rmtree(directory, ignore_errors=True)

# ################################################################################################################################

@pytest.fixture(scope='session')
def es_server() -> 'servergen':
    """ A plain Elasticsearch instance with security disabled, started on demand on a reserved port.
    """
    def start(port:'int') -> 'ESServer':
        out = start_es(
            port=port,
            needs_tls=False,
        )
        return out

    started = start_on_reserved_port(ModuleCtx.ES_Port_Purpose, start)
    server = started.result

    yield server

    stop_es(server)
    started.reservation.release()

# ################################################################################################################################

@pytest.fixture(scope='session')
def es_tls_server(certificate_paths:'CertificatePaths') -> 'servergen':
    """ An Elasticsearch instance on a reserved port that requires TLS and authentication for all connections.
    """
    def start(port:'int') -> 'ESServer':
        out = start_es(
            port=port,
            needs_tls=True,
            certificates=certificate_paths,
            password=ModuleCtx.Password,
        )
        return out

    started = start_on_reserved_port(ModuleCtx.ES_TLS_Port_Purpose, start)
    server = started.result

    yield server

    stop_es(server)
    started.reservation.release()

# ################################################################################################################################
# ################################################################################################################################
