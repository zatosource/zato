# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys

# The scenario helpers live next to the tests and are imported flat, and the container
# helpers are shared with the zato-common suites.
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'zato-common', 'lib')))

# pytest
import pytest

# Zato
from live_sql.containers import start_mssql, start_mysql, start_oracle, start_postgresql, stop_container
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

    # Purposes of the host ports the containers listen on
    MSSQL_Port_Purpose      = 'sql-audit-mssql'
    MySQL_Port_Purpose      = 'sql-audit-mysql'
    Oracle_Port_Purpose     = 'sql-audit-oracle'
    PostgreSQL_Port_Purpose = 'sql-audit-postgresql'

    # Prefixes of the names of the containers so stale ones can be removed
    MSSQL_Container_Prefix      = 'zato-sql-audit-test-mssql'
    MySQL_Container_Prefix      = 'zato-sql-audit-test-mysql'
    Oracle_Container_Prefix     = 'zato-sql-audit-test-oracle'
    PostgreSQL_Container_Prefix = 'zato-sql-audit-test-postgresql'

    # Database credentials shared by the MySQL and PostgreSQL containers
    Username = 'zato_sql_audit'
    Password = 'test-sql-audit-password'
    DB_Name  = 'zato_sql_audit'

    # MS SQL has a password complexity policy of its own to satisfy
    MSSQL_Password = 'Test-sql-audit-password-1'

    # The Oracle application user's password, in the shape the Oracle suite uses too
    Oracle_Password = 'test.sql.audit.password'

    # Oracle DB connection pools are enabled by the license key variable -
    # this is the value the suite supplies when the variable is not already set.
    License_Key_Name  = 'Zato_License_Key'
    License_Key_Value = 'test.license.key'

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def mysql_server() -> 'servergen':
    """ A MySQL server started on demand in a container.
    """
    container = reserve_container_name(ModuleCtx.MySQL_Container_Prefix)

    def start(port:'int') -> 'DatabaseServer':
        out = start_mysql(
            container_name=container.name,
            port=port,
            username=ModuleCtx.Username,
            password=ModuleCtx.Password,
            db_name=ModuleCtx.DB_Name,
            needs_ssl=False,
        )
        return out

    reserved = start_on_reserved_port(ModuleCtx.MySQL_Port_Purpose, start)

    server:'DatabaseServer' = reserved.result
    yield server

    stop_container(server.container_name)
    reserved.reservation.release()
    container.release()

# ################################################################################################################################

@pytest.fixture(scope='session')
def postgresql_server() -> 'servergen':
    """ A PostgreSQL server started on demand in a container.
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
def mssql_server() -> 'servergen':
    """ An MS SQL server started on demand in a container.
    """
    container = reserve_container_name(ModuleCtx.MSSQL_Container_Prefix)

    def start(port:'int') -> 'DatabaseServer':
        out = start_mssql(
            container_name=container.name,
            port=port,
            password=ModuleCtx.MSSQL_Password,
            db_name=ModuleCtx.DB_Name,
        )
        return out

    reserved = start_on_reserved_port(ModuleCtx.MSSQL_Port_Purpose, start)

    server:'DatabaseServer' = reserved.result
    yield server

    stop_container(server.container_name)
    reserved.reservation.release()
    container.release()

# ################################################################################################################################

@pytest.fixture(scope='session')
def oracle_server() -> 'servergen':
    """ An Oracle Database server started on demand in a container. The pool store builds
    Oracle connections only with the license key variable present, so it is set here.
    """
    if not os.environ.get(ModuleCtx.License_Key_Name):
        os.environ[ModuleCtx.License_Key_Name] = ModuleCtx.License_Key_Value

    container = reserve_container_name(ModuleCtx.Oracle_Container_Prefix)

    def start(port:'int') -> 'DatabaseServer':
        out = start_oracle(
            container_name=container.name,
            port=port,
            username=ModuleCtx.Username,
            password=ModuleCtx.Oracle_Password,
        )
        return out

    reserved = start_on_reserved_port(ModuleCtx.Oracle_Port_Purpose, start)

    server:'DatabaseServer' = reserved.result
    yield server

    stop_container(server.container_name)
    reserved.reservation.release()
    container.release()

# ################################################################################################################################
# ################################################################################################################################
