# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import sys

# oracledb
import oracledb

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

_service_url = 'oracle://user1:password1@host1:1521/?service_name=service1'
_sid_url     = 'oracle://user1:password1@host1:1521/testsid'

# The outgoing connection whose pool registers the driver
_pool_name = 'test.oracle.engine.setup'

_pool_config = {
    'engine':    'oracle',
    'username':  'user1',
    'password':  'password1',
    'host':      'host1',
    'port':      '1521',
    'db_name':   'service1',
    'name':      _pool_name,
    'extra':     '',
    'pool_size': 1,
}

# ################################################################################################################################
# ################################################################################################################################

def _refuse_thick_mode(*args:'any_', **kwargs:'any_') -> 'None':
    raise Exception('init_oracle_client must not be called')

# ################################################################################################################################
# ################################################################################################################################

# The driver has to stay in thin mode, so any call that would enable thick mode fails the check.
oracledb.init_oracle_client = _refuse_thick_mode

# Importing the ODB module alone leaves the driver unregistered ..
from zato.common.odb.api import SQLConnectionPool
assert 'cx_Oracle' not in sys.modules

# .. whereas the pool of an outgoing connection to Oracle makes python-oracledb available
# .. under the name SQLAlchemy 1.4 knows before it builds its engine.
_pool = SQLConnectionPool(_pool_name, _pool_config, _pool_config)
assert sys.modules['cx_Oracle'] is oracledb
assert oracledb.is_thin_mode() is True

# SQLAlchemy
from sqlalchemy import create_engine

# Zato
from zato.common.typing_ import cast_

# A URL with a service name loads and resolves to the mapped driver ..
engine = create_engine(_service_url)
dialect = cast_('any_', engine.dialect)
assert dialect.dbapi is oracledb

# .. and its DSN contains the service name.
_, connect_kwargs = engine.dialect.create_connect_args(engine.url)
service_dsn = connect_kwargs['dsn']
assert 'SERVICE_NAME=service1' in service_dsn, service_dsn

# A URL whose path is the database name yields a SID DSN instead.
sid_engine = create_engine(_sid_url)
_, sid_connect_kwargs = sid_engine.dialect.create_connect_args(sid_engine.url)
sid_dsn = sid_connect_kwargs['dsn']
assert 'SID=testsid' in sid_dsn, sid_dsn

print('OK', flush=True)

# ################################################################################################################################
# ################################################################################################################################
