# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The ping of the connections that the pool of SQLAlchemy checks out. The ping of SQLAlchemy runs its query on a cursor
# of pg8000, which begins a transaction that SQLAlchemy never ends, and the pg8000 dialect switches a connection
# to autocommit by setting a flag only, so a connection switched to autocommit after its ping remains in that transaction,
# and PostgreSQL refuses each statement that runs outside of a transaction only, such as VACUUM.

# SQLAlchemy
from sqlalchemy.dialects.postgresql.pg8000 import PGDialect_pg8000

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

_ping_query = 'select 1'

# ################################################################################################################################
# ################################################################################################################################

def _do_ping(self:'any_', dbapi_connection:'any_') -> 'bool':
    """ Pings a connection of pg8000 in autocommit, which begins no transaction, and restores its mode afterwards.
    """
    is_autocommit = dbapi_connection.autocommit
    dbapi_connection.autocommit = True

    try:
        cursor = dbapi_connection.cursor()
        try:
            _ = cursor.execute(_ping_query)
        finally:
            cursor.close()
    finally:
        dbapi_connection.autocommit = is_autocommit

    return True

# ################################################################################################################################

def install() -> 'None':
    """ Makes the pg8000 dialect ping the connections that the pool checks out without beginning a transaction.
    """
    dialect_class:'any_' = PGDialect_pg8000
    dialect_class.do_ping = _do_ping

# ################################################################################################################################
# ################################################################################################################################
