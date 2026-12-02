# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.engine import Engine
    from sqlalchemy.engine.interfaces import DBAPIConnection

    DBAPIConnection = DBAPIConnection
    Engine = Engine

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The isolation level that switches a connection of pg8000 to autocommit
    Autocommit = 'AUTOCOMMIT'

    # A statement that PostgreSQL refuses inside of a transaction and that changes no rows
    Outside_Transaction_Statement = 'discard all'

# ################################################################################################################################
# ################################################################################################################################

def test_ping_begins_no_transaction(engine:'Engine') -> 'None':
    """ A connection that the pool pinged on its checkout and that is switched to autocommit afterwards
    runs the statements that PostgreSQL refuses inside of a transaction.
    """
    with engine.connect() as connection:
        dbapi_connection = connection.connection.dbapi_connection
        dbapi_connection = cast_('DBAPIConnection', dbapi_connection)

        # The ping of the pool runs before the connection is handed out ..
        assert engine.dialect.do_ping(dbapi_connection)

        # .. it keeps the mode of the connection ..
        assert dbapi_connection.autocommit is False

        # .. and it leaves no transaction behind, which autocommit would otherwise remain in.
        connection = connection.execution_options(isolation_level=ModuleCtx.Autocommit)
        _ = connection.exec_driver_sql(ModuleCtx.Outside_Transaction_Statement)

# ################################################################################################################################
# ################################################################################################################################
