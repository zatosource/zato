# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# gevent - the writers run under gevent as in the server, so the patching runs before anything else is imported.
from gevent import monkey
_ = monkey.patch_all()

# stdlib
import atexit
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'lib')))

# pytest
import pytest

# Zato
from gevent_monitor import pytest_pyfunc_call as pytest_pyfunc_call
from live_sql.containers import start_postgresql, stop_container
from live_sql.env import database_env
from logging_teardown import silence_logging_teardown
from support import Backend_PostgreSQL, delete_all_rows
from zato.common.db_env.database import dispose_database_engine
from zato.common.test.reservation import reserve_container_name, start_on_reserved_port

_ = atexit.register(silence_logging_teardown)

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from live_sql.containers import DatabaseServer

    servergen = Iterator[DatabaseServer]
    strgen    = Iterator[str]

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The purpose of the host port the container listens on and the prefix of the name of the container,
    # so a stale one can be removed.
    PostgreSQL_Port_Purpose     = 'audit-log-write-postgresql'
    PostgreSQL_Container_Prefix = 'zato-audit-log-write-postgresql'

    # The container uses at most this many CPUs
    CPUs = '2'

    # Database credentials
    Username = 'zato_audit_log_write'
    Password = 'test-audit-log-write-password'
    DB_Name  = 'zato_audit_log_write'

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def postgresql_server() -> 'servergen':
    """ A PostgreSQL server, started for the session and removed after it.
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
            cpus=ModuleCtx.CPUs,
        )
        return out

    reserved = start_on_reserved_port(ModuleCtx.PostgreSQL_Port_Purpose, start)

    server:'DatabaseServer' = reserved.result
    yield server

    stop_container(server.container_name)
    reserved.reservation.release()
    container.release()

# ################################################################################################################################

@pytest.fixture
def audit_backend(postgresql_server:'DatabaseServer') -> 'strgen':
    """ Points the audit log at the emptied database of the PostgreSQL server and yields the name of the backend.
    """
    with database_env(postgresql_server.details):
        delete_all_rows()
        yield Backend_PostgreSQL
        dispose_database_engine()

# ################################################################################################################################
# ################################################################################################################################
