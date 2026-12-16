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
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'lib')))

# pytest
import pytest

# Zato
from certificates import generate_certificates
from live_sql.containers import start_postgresql, stop_container
from zato.common.test.reservation import reserve_container_name, start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from certificates import CertificatePaths
    from live_sql.containers import DatabaseServer

    certificatesgen = Iterator[CertificatePaths]
    servergen = Iterator[DatabaseServer]

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # Purposes of the host ports the containers listen on
    PostgreSQL_Port_Purpose     = 'audit-log-postgresql'
    PostgreSQL_SSL_Port_Purpose = 'audit-log-postgresql-ssl'

    # Prefixes of the names of the containers so stale ones can be removed
    PostgreSQL_Container_Prefix     = 'zato-audit-log-test-postgresql'
    PostgreSQL_SSL_Container_Prefix = 'zato-audit-log-test-postgresql-ssl'

    # Database credentials shared by both containers
    Username = 'zato_audit_log'
    Password = 'test-audit-log-password'
    DB_Name  = 'zato_audit_log'

# ################################################################################################################################
# ################################################################################################################################

# The database users inside the containers must be able to traverse into the certificate directory
_certificate_dir_mode = 0o755

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def certificate_paths() -> 'certificatesgen':
    """ Generates the throwaway CA along with server and client certificates once per session.
    The directory lives directly under the system temporary directory because the certificates
    are mounted into containers whose database users cannot traverse pytest's own 0700 directories.
    """
    directory = mkdtemp(prefix='zato-audit-log-certificates-')
    os.chmod(directory, _certificate_dir_mode)

    out = generate_certificates(directory)
    yield out

    rmtree(directory, ignore_errors=True)

# ################################################################################################################################

@pytest.fixture(scope='session')
def postgresql_server() -> 'servergen':
    """ A plain PostgreSQL server started on demand in a container.
    """
    container = reserve_container_name(ModuleCtx.PostgreSQL_Container_Prefix)

    def start(port:'int') -> 'DatabaseServer':
        out = start_postgresql(
            container_name=container.name,
            port=port,
            username=ModuleCtx.Username,
            password=ModuleCtx.Password,
            db_name=ModuleCtx.DB_Name,
            needs_ssl=False,
        )
        return out

    reserved = start_on_reserved_port(ModuleCtx.PostgreSQL_Port_Purpose, start)

    server:'DatabaseServer' = reserved.result
    yield server

    stop_container(server.container_name)
    reserved.reservation.release()
    container.release()

# ################################################################################################################################

@pytest.fixture(scope='session')
def postgresql_ssl_server(certificate_paths:'CertificatePaths') -> 'servergen':
    """ A PostgreSQL server that requires TLS for all TCP connections.
    """
    container = reserve_container_name(ModuleCtx.PostgreSQL_SSL_Container_Prefix)

    def start(port:'int') -> 'DatabaseServer':
        out = start_postgresql(
            container_name=container.name,
            port=port,
            username=ModuleCtx.Username,
            password=ModuleCtx.Password,
            db_name=ModuleCtx.DB_Name,
            needs_ssl=True,
            certificates=certificate_paths,
        )
        return out

    reserved = start_on_reserved_port(ModuleCtx.PostgreSQL_SSL_Port_Purpose, start)

    server:'DatabaseServer' = reserved.result
    yield server

    stop_container(server.container_name)
    reserved.reservation.release()
    container.release()

# ################################################################################################################################
# ################################################################################################################################
