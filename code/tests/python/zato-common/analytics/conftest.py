# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'lib')))

# pytest
import pytest

# Zato
from live_sql.containers import start_postgresql, stop_container
from zato.common.test.reservation import reserve_container_name, start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from live_sql.containers import DatabaseServer

    servergen = Iterator[DatabaseServer]

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The purpose of the host port the container listens on
    PostgreSQL_Port_Purpose = 'analytics-postgresql'

    # The prefix of the name of the container so a stale one can be removed
    PostgreSQL_Container_Prefix = 'zato-analytics-test-postgresql'

    # The database credentials of the container
    Username = 'zato_analytics'
    Password = 'test-analytics-password'
    DB_Name  = 'zato_analytics'

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def postgresql_server() -> 'servergen':
    """ A plain PostgreSQL server started on demand in a container, holding the Zato database.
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
# ################################################################################################################################
