# -*- coding: utf-8 -*-

"""
Copyright (C) 2023, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import closing
from operator import itemgetter
from traceback import format_exc
from uuid import uuid4

# Zato
from zato.common.api import query_parameters, ZATO_ODB_POOL_NAME
from zato.common.audit_log.sql import all_levels as all_sql_audit_levels, Level_Off as SQL_Audit_Off
from zato.common.exception import ZatoException
from zato.common.broker_message import OUTGOING
from zato.common.odb.model import SQLConnectionPool
from zato.common.odb.query import out_sql_list
from zato.common.util.api import get_sql_engine_display_name, parse_extra_into_dict
from zato.common.util.sql import elems_with_opaque, set_instance_opaque_attrs
from zato.server.service import AsIs, Integer
from zato.server.service.internal import AdminService, ChangePasswordBase

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.config_dispatcher import ConfigDispatcher
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

# The connection attributes that live in the opaque column rather than in columns of their own
_opaque_attrs = ['audit_log']

# What the extra column stores when a connection carries no extra options
_empty_extra = ''

class _SQLService:
    """ A common class for various SQL-related services.
    """
    config_dispatcher: 'ConfigDispatcher'

    def notify_server(self, params:'any_', action:'str'=OUTGOING.SQL_CREATE_EDIT.value) -> 'None':
        """ Notify the server of new or updated parameters.
        """
        params['action'] = action
        self.config_dispatcher.publish(params)

    def validate_extra(self, cid:'str', extra:'str') -> 'None':
        """ Rejects extra options that the connection pool does not accept, before they are stored in the ODB.
        """
        try:
            _ = parse_extra_into_dict(extra)
        except ValueError as e:
            raise ZatoException(cid, f'Invalid extra options, {e}')

    def validate_audit_log(self, cid:'str', audit_log:'str') -> 'None':
        if audit_log not in all_sql_audit_levels:
            level_names = sorted(all_sql_audit_levels)
            raise ZatoException(cid, 'audit_log must be one of `{}` instead of `{}`'.format(level_names, audit_log))

class GetList(AdminService):
    """ Returns a list of outgoing SQL connections.
    """
    _filter_by = SQLConnectionPool.name,

    input = query_parameters
    output = 'id', 'name', 'is_active', 'engine', 'host', Integer('port'), 'db_name', 'username', \
        Integer('pool_size'), '-extra', '-engine_display_name', '-audit_log'

    def get_data(self, session:'any_') -> 'any_':
        # The audit level lives in the opaque column, which is what elems_with_opaque surfaces
        return elems_with_opaque(self._search(out_sql_list, session, False))

    def handle(self):
        with closing(self.odb.session()) as session:
            data = self.strip_listing_secrets(self.get_data(session))
            for item in data:
                item.engine_display_name = get_sql_engine_display_name(item.engine, self.server.fs_sql_config)

                # A connection created before the audit level existed has none in its opaque column, which means off
                if 'audit_log' not in item:
                    item.audit_log = SQL_Audit_Off

            self.response.payload[:] = data

class Create(AdminService, _SQLService):
    """ Creates a new outgoing SQL connection.
    """
    changes_config = True
    input = 'name', 'is_active', 'engine', 'host', Integer('port'), 'db_name', 'username', \
        Integer('pool_size'), '-extra', '-audit_log'
    output = 'id', 'name', 'display_name'

    def handle(self):
        input = self.request.input
        input.password = uuid4().hex
        if not input.extra:
            input.extra = _empty_extra

        # A connection that does not say otherwise is not audited
        input.audit_log = input.audit_log or SQL_Audit_Off

        self.validate_extra(self.cid, input.extra)
        self.validate_audit_log(self.cid, input.audit_log)

        with closing(self.odb.session()) as session:
            existing_one = session.query(SQLConnectionPool.id).\
                filter(SQLConnectionPool.name==input.name).\
                first()

            if existing_one:
                raise Exception('An outgoing SQL connection [{0}] already exists'.format(input.name))

            try:
                item:'any_' = SQLConnectionPool()
                item.name = input.name
                item.is_active = input.is_active
                item.engine = input.engine
                item.host = input.host
                item.port = input.port
                item.db_name = input.db_name
                item.username = input.username
                item.password = input.password
                item.pool_size = input.pool_size
                item.extra = input.extra

                # The audit level lives in the opaque column rather than in a column of its own
                set_instance_opaque_attrs(item, input, only=_opaque_attrs)

                session.add(item)
                session.commit()

                self.notify_server(input)

                self.response.payload.id = item.id
                self.response.payload.name = item.name
                self.response.payload.display_name = get_sql_engine_display_name(input.engine, self.server.fs_sql_config)

            except Exception:
                self.logger.error('SQL connection could not be created, e:`{}`', format_exc())
                session.rollback()

                raise

class Edit(AdminService, _SQLService):
    """ Updates an outgoing SQL connection.
    """
    changes_config = True
    input = Integer('id'), 'name', 'is_active', 'engine', 'host', Integer('port'), 'db_name', 'username', \
        Integer('pool_size'), '-extra', '-audit_log'
    output = 'id', 'name', 'display_name'

    def handle(self):
        input = self.request.input
        if not input.extra:
            input.extra = _empty_extra

        # A connection that does not say otherwise is not audited
        input.audit_log = input.audit_log or SQL_Audit_Off

        self.validate_extra(self.cid, input.extra)
        self.validate_audit_log(self.cid, input.audit_log)

        with closing(self.odb.session()) as session:
            existing_one = session.query(SQLConnectionPool.id).\
                filter(SQLConnectionPool.name==input.name).\
                filter(SQLConnectionPool.id!=input.id).\
                first()

            if existing_one:
                raise Exception('An outgoing SQL connection [{0}] already exists'.format(input.name))

            try:
                item = session.query(SQLConnectionPool).filter_by(id=input.id).one()
                old_name = item.name
                item.name = input.name
                item.is_active = input.is_active
                item.engine = input.engine
                item.host = input.host
                item.port = input.port
                item.db_name = input.db_name
                item.username = input.username
                item.pool_size = input.pool_size
                item.extra = input.extra

                # The audit level lives in the opaque column rather than in a column of its own
                set_instance_opaque_attrs(item, input, only=_opaque_attrs)

                session.add(item)
                session.commit()

                input.password = item.password
                input.old_name = old_name

                self.notify_server(input)

                self.response.payload.id = item.id
                self.response.payload.name = item.name
                self.response.payload.display_name = get_sql_engine_display_name(input.engine, self.server.fs_sql_config)

            except Exception:
                self.logger.error('SQL connection could not be updated, e:`{}`', format_exc())
                session.rollback()

                raise

class Delete(AdminService, _SQLService):
    """ Deletes an outgoing SQL connection.
    """
    changes_config = True
    input = Integer('id'),

    def handle(self):
        with closing(self.odb.session()) as session:
            try:
                item = session.query(SQLConnectionPool).\
                    filter(SQLConnectionPool.id==self.request.input.id).\
                    one()
                old_name = item.name

                session.delete(item)
                session.commit()

                self.notify_server({'name':old_name}, OUTGOING.SQL_DELETE.value)

            except Exception:
                session.rollback()
                self.logger.error('SQL connection could not be deleted, e:`{}`', format_exc())

                raise

class ChangePassword(ChangePasswordBase):
    """ Changes the password of an outgoing SQL connection.
    """
    def handle(self):
        def _auth(instance:'any_', password:'str') -> 'None':
            instance.password = password

        self._handle(SQLConnectionPool, _auth, OUTGOING.SQL_CHANGE_PASSWORD.value)

class Ping(AdminService):
    """ Pings an SQL database
    """
    input = Integer('id'), 'should_raise_on_error'
    output = '-id', '-response_time'

    def handle(self):

        with closing(self.odb.session()) as session:
            try:
                item = session.query(SQLConnectionPool).\
                    filter(SQLConnectionPool.id==self.request.input.id).\
                    one()

                # The wrapper's ping puts the ping on record when the connection is audited
                ping = self.outgoing.sql.get(item.name, False).ping

                self.response.payload.id = self.request.input.id
                response_time = ping(self.server.fs_sql_config)
                if response_time:
                    self.response.payload.response_time = str(response_time)

            except Exception as e:

                # Always roll back ..
                session.rollback()

                # .. and log or raise, depending on what we are instructed to do.
                log_msg = 'SQL connection with ID `{}` could not be pinged, e:`{}`'

                if self.request.input.should_raise_on_error:
                    self.logger.warning(log_msg.format(self.request.input.id, format_exc()))
                    raise e
                else:
                    self.logger.warning(log_msg.format(self.request.input.id, e.args[0]))

class AutoPing(AdminService):
    """ Invoked periodically from the scheduler - pings all the existing SQL connections.
    """
    def handle(self):
        try:
            self.server.sql_pool_store[ZATO_ODB_POOL_NAME].pool.ping(self.server.fs_sql_config)
        except Exception:
            self.logger.warning('Could not ping ODB, e:`%s`', format_exc())

        response = self.invoke(GetList.get_name(), {})

        for item in response:
            if not item.get('is_active'):
                continue
            try:
                self.invoke(Ping.get_name(), {
                    'id': item['id'],
                    'should_raise_on_error': False,
                })
            except Exception:
                self.logger.warning('Could not auto-ping SQL pool `%s`, config:`%s`, e:`%s`', item['name'], item, format_exc())

class GetEngineList(AdminService):
    """ Returns a list of all engines defined in sql.conf.
    """
    output = AsIs('id'), 'name'

    def get_data(self):
        out = []
        for id, value in self.server.fs_sql_config.items():
            out.append({
                'id': id,
                'name': value['display_name']
            })

        return sorted(out, key=itemgetter('name'))

    def handle(self):
        self.response.payload[:] = self.get_data()
