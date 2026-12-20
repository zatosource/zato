# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from datetime import datetime, timezone

# SQLAlchemy
from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Index, Integer, \
    LargeBinary, Sequence, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import backref, Mapped, mapped_column, relationship

# Zato
from zato.common.api import AMQP, MISC, ODOO, PubSub, SCHEDULER, PARAMS_PRIORITY, URL_PARAMS_PRIORITY
from zato.common.json_internal import json_dumps
from zato.common.odb.model.base import Base, _JSON

# The Mapped annotations of the columns are evaluated when each model class is created,
# so the type aliases that they use are imported at runtime.
from zato.common.typing_ import any_, boolnone, bytesnone, intnone, strnone

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import floatnone
    floatnone = floatnone

# ################################################################################################################################
# ################################################################################################################################

def _to_str(item):
    if isinstance(item, bytes):
        return item.decode('utf8')
    else:
        return str(item)

# ################################################################################################################################
# ################################################################################################################################

def _to_json(model:'any_', return_as_dict:'bool'=False) -> 'any_':
    """ Returns a JSON representation of an SQLAlchemy-backed object.
    """
    out = {}
    out['fields'] = {}
    out['pk'] = getattr(model, 'id', None)

    for col in model._sa_class_manager.mapper.persist_selectable.columns:
        out['fields'][col.name] = getattr(model, col.name)

    if return_as_dict:
        return out
    else:
        return json_dumps([out], default=_to_str)

# ################################################################################################################################
# ################################################################################################################################

def to_json(data:'any_', return_as_dict:'bool'=False) -> 'any_':

    # Zato
    from zato.common.util.search import SearchResults

    if isinstance(data, tuple):
        data = data[0]

    if isinstance(data, SearchResults):

        out = []

        data = data.to_dict()
        data = data['result']

        for item in data:
            as_dict_func = getattr(item, '_asdict', None) or getattr(item, 'asdict', None)
            _item = as_dict_func() # type: ignore

            out.append(_item)
        return out

    else:

        # SQLAlchemy
        from sqlalchemy.orm.query import Query

        if isinstance(data, Query):
            data = data.all()
            return to_json(data, return_as_dict)

        if isinstance(data, list):
            out = []
            for item in data:
                _item = _to_json(item, return_as_dict)
                out.append(_item)
            return out

        return _to_json(data, return_as_dict)

# ################################################################################################################################
# ################################################################################################################################

def _utcnow(_utc_zone=timezone.utc):
    return datetime.now(_utc_zone)

# ################################################################################################################################
# ################################################################################################################################

class AlembicRevision(Base):
    """ A table for Alembic to store its revision IDs for SQL migrations.
    Note that Alembic as of version 0.6.0 which is the latest one right now (Sun, Jun 8 2014)
    doesn't declare 'version_num' to be a primary key but we need to because SQLAlchemy always needs one.
    """
    __tablename__ = 'alembic_version'
    version_num: 'Mapped[str]' = mapped_column(String(32), primary_key=True)

    def __init__(self, version_num=None):
        self.version_num = version_num

# ################################################################################################################################
# ################################################################################################################################

class ZatoInstallState(Base):
    """ Contains a row for each Zato installation belonging to that particular
    ODB. For instance, installing Zato 1.0 will add a new row, installing 1.1
    """
    __tablename__ = 'install_state'

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('install_state_seq'), primary_key=True)
    version: 'Mapped[int]' = mapped_column(Integer, unique=True, nullable=False)
    install_time: 'Mapped[datetime]' = mapped_column(DateTime(), nullable=False)
    source_host: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    source_user: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    def __init__(self, id=None, version=None, install_time=None, source_host=None, source_user=None):
        self.id = id
        self.version = version
        self.install_time = install_time
        self.source_host = source_host
        self.source_user = source_user

# ################################################################################################################################
# ################################################################################################################################

class Server(Base):
    """ Represents a Zato server.
    """
    __tablename__ = 'server'
    __table_args__ = (UniqueConstraint('name'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('server_id_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    token: 'Mapped[str]' = mapped_column(String(32), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    def __init__(self, id=None, name=None, token=None):
        self.id = id
        self.name = name
        self.token = token

# ################################################################################################################################
# ################################################################################################################################

class SecurityBase(Base):
    """ A base class for all the security definitions.
    """
    __tablename__ = 'sec_base'
    __table_args__ = (UniqueConstraint('name'),
        UniqueConstraint('username', 'sec_type'), {})
    __mapper_args__ = {'polymorphic_on': 'sec_type'}

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('sec_base_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    # It's nullable because some children classes do not use usernames
    username: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)

    password: 'Mapped[strnone]' = mapped_column(String(1000), nullable=True)
    password_type: 'Mapped[strnone]' = mapped_column(String(45), nullable=True)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    sec_type: 'Mapped[str]' = mapped_column(String(45), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

# ################################################################################################################################
# ################################################################################################################################

class MultiSecurity(Base):
    """ An N:N mapping between security definitions and objects making use of them.
    """
    __tablename__ = 'sec_multi'
    __table_args__ = (UniqueConstraint('conn_id', 'conn_type', 'security_id', 'is_channel', 'is_outconn'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('sec_multi_seq'), primary_key=True)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_internal: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    priority: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    conn_id: 'Mapped[str]' = mapped_column(String(100), nullable=False)
    conn_type: 'Mapped[str]' = mapped_column(String(100), nullable=False)

    is_channel: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_outconn: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    security_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), nullable=False)
    security = relationship(SecurityBase, backref=backref('sec_multi_list', order_by=id, cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################

class HTTPBasicAuth(SecurityBase):
    """ An HTTP Basic Auth definition.
    """
    __tablename__ = 'sec_basic_auth'
    __mapper_args__ = {'polymorphic_identity': 'basic_auth'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)
    realm: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    def __init__(self, id=None, name=None, is_active=None, username=None, realm=None, password=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username
        self.realm = realm
        self.password = password

# ################################################################################################################################
# ################################################################################################################################

class OAuth(SecurityBase):
    """ Stores OAuth credentials.
    """
    __tablename__ = 'sec_oauth'
    __mapper_args__ = {'polymorphic_identity':'oauth'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)
    proto_version: 'Mapped[str]' = mapped_column(String(32), nullable=False)
    sig_method: 'Mapped[str]' = mapped_column(String(32), nullable=False) # HMAC-SHA1 or PLAINTEXT
    max_nonce_log: 'Mapped[int]' = mapped_column(Integer(), nullable=False)

    def __init__(self, id=None, name=None, is_active=None, username=None, password=None, proto_version=None, sig_method=None,
            max_nonce_log=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username
        self.password = password
        self.proto_version = proto_version
        self.sig_method = sig_method
        self.max_nonce_log = max_nonce_log

    def to_json(self):
        return to_json(self)

# ################################################################################################################################
# ################################################################################################################################

class NTLM(SecurityBase):
    """ Stores NTLM definitions.
    """
    __tablename__ = 'sec_ntlm'
    __mapper_args__ = {'polymorphic_identity': 'ntlm'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)

    def __init__(self, id=None, name=None, is_active=None, username=None, password=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username

    def to_json(self):
        return to_json(self)

# ################################################################################################################################
# ################################################################################################################################

class MTLSSecurity(SecurityBase):
    """ An mTLS definition - client certificate paths for outgoing connections and expected client certificate
    details for channels are kept in opaque attributes.
    """
    __tablename__ = 'sec_mtls'
    __mapper_args__ = {'polymorphic_identity': 'mtls'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)

    def __init__(self, id=None, name=None, is_active=None, username=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username

    def to_json(self):
        return to_json(self)

# ################################################################################################################################
# ################################################################################################################################

class SPNEGOSecurity(SecurityBase):
    """ A Kerberos (SPNEGO) definition - the client principal, the path to its keytab and optional
    negotiation details are kept in opaque attributes.
    """
    __tablename__ = 'sec_spnego'
    __mapper_args__ = {'polymorphic_identity': 'spnego'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)

    def __init__(self, id=None, name=None, is_active=None, username=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username

    def to_json(self):
        return to_json(self)

# ################################################################################################################################
# ################################################################################################################################

class APIKeySecurity(SecurityBase):
    """ Stores API keys.
    """
    __tablename__ = 'sec_apikey'
    __mapper_args__ = {'polymorphic_identity': 'apikey'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)

    def __init__(self, id=None, name=None, is_active=None, username=None, password=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username
        self.password = password
        self.header = None # Not used by the DB

    def to_json(self):
        return to_json(self)

# ################################################################################################################################
# ################################################################################################################################

class WSSecurity(SecurityBase):
    """ A WS-Security definition - its mode and all the mode-specific details are kept in opaque attributes.
    """
    __tablename__ = 'sec_wss'
    __mapper_args__ = {'polymorphic_identity': 'wss'}

    id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), primary_key=True)

    def __init__(self, id=None, name=None, is_active=None, username=None, password=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.username = username
        self.password = password

    def to_json(self):
        return to_json(self)

# ################################################################################################################################
# ################################################################################################################################

# A channel is handled by exactly one of a service and a workflow, and an outgoing connection by neither
_http_soap_handler_check = ' OR '.join((
    "(connection = 'channel' AND service_id IS NOT NULL AND workflow_name IS NULL)",
    "(connection = 'channel' AND service_id IS NULL AND workflow_name IS NOT NULL)",
    "(connection <> 'channel' AND service_id IS NULL AND workflow_name IS NULL)",
))

class HTTPSOAP(Base):
    """ An incoming or outgoing HTTP/SOAP connection.
    """
    __tablename__ = 'http_soap'
    __table_args__ = (
        UniqueConstraint('name', 'connection', 'transport'),
        Index('path_host_conn_act_idx', 'url_path', 'host', 'connection', 'soap_action', unique=False),
        CheckConstraint(_http_soap_handler_check, name='http_soap_handler_check'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('http_soap_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_internal: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    connection: 'Mapped[str]' = mapped_column(String(20), nullable=False)
    transport: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    host: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    url_path: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    method: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)

    soap_action: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    soap_version: 'Mapped[strnone]' = mapped_column(String(20), nullable=True)

    data_format: 'Mapped[strnone]' = mapped_column(String(20), nullable=True)
    content_type: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)

    ping_method: 'Mapped[strnone]' = mapped_column(String(60), nullable=True)
    pool_size: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    timeout: 'Mapped[int]' = mapped_column(Integer(), nullable=False, default=MISC.DEFAULT_HTTP_TIMEOUT)

    merge_url_params_req: 'Mapped[boolnone]' = mapped_column(Boolean, nullable=True, default=True)
    url_params_pri: 'Mapped[strnone]' = mapped_column(String(200), nullable=True, default=URL_PARAMS_PRIORITY.DEFAULT)
    params_pri: 'Mapped[strnone]' = mapped_column(String(200), nullable=True, default=PARAMS_PRIORITY.DEFAULT)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    security_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), nullable=True)
    security = relationship(SecurityBase, backref=backref('http_soap_list', order_by=name, cascade='all, delete, delete-orphan'))

    service_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('service.id', ondelete='CASCADE'), nullable=True)
    service = relationship('Service', backref=backref('http_soap', order_by=name, cascade='all, delete, delete-orphan'))

    # The workflow that handles a channel in place of a service, always started in its latest version
    workflow_name: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)

    def __init__(self, id=None, name=None, is_active=None, is_internal=None, connection=None, transport=None, host=None,
            url_path=None, method=None, soap_action=None, soap_version=None, data_format=None, ping_method=None,
            pool_size=None, merge_url_params_req=None, url_params_pri=None, params_pri=None,
            timeout=None, service_id=None, service=None, security=None,
            service_name=None, security_id=None, security_name=None, content_type=None,
            match_slash=None,
            http_accept=None, validate_tls=None, opaque=None, workflow_name=None, **kwargs):
        super(HTTPSOAP, self).__init__(**kwargs)
        self.id = id
        self.name = name
        self.is_active = is_active
        self.is_internal = is_internal
        self.connection = connection
        self.transport = transport
        self.host = host
        self.url_path = url_path
        self.method = method
        self.soap_action = soap_action
        self.soap_version = soap_version
        self.data_format = data_format
        self.ping_method = ping_method
        self.pool_size = pool_size
        self.merge_url_params_req = merge_url_params_req
        self.url_params_pri = url_params_pri
        self.params_pri = params_pri
        self.timeout = timeout
        self.service_id = service_id
        self.service = service
        self.workflow_name = workflow_name
        self.security = security
        self.service_name = service_name # Not used by the DB
        self.security_id = security_id
        self.security_name = security_name
        self.content_type = content_type
        self.match_slash = match_slash # Not used by the DB
        self.http_accept = http_accept # Not used by the DB
        self.validate_tls = validate_tls # Not used by the DB
        self.opaque1 = opaque
        self.is_wrapper = None
        self.wrapper_type = None
        self.password = None
        self.security_groups_count = None
        self.security_groups_member_count = None

# ################################################################################################################################
# ################################################################################################################################

class SQLConnectionPool(Base):
    """ An SQL connection pool.
    """
    __tablename__ = 'sql_pool'
    __table_args__ = (UniqueConstraint('name'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('sql_pool_id_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    username: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    password: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    db_name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    engine: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    extra: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    host: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    port: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    pool_size: 'Mapped[int]' = mapped_column(Integer(), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    engine_display_name = None # For auto-completion, not used by DB

    def __init__(self, id=None, name=None, is_active=None, db_name=None, username=None, engine=None, extra=None, host=None,
            port=None, pool_size=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.db_name = db_name
        self.username = username
        self.engine = engine
        self.extra = extra
        self.host = host
        self.port = port
        self.pool_size = pool_size

# ################################################################################################################################
# ################################################################################################################################

class Service(Base):
    """ A set of basic informations about a service.
    """
    __tablename__ = 'service'
    __table_args__ = (UniqueConstraint('name'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('service_id_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    impl_name: 'Mapped[str]' = mapped_column(String(2000), nullable=False)
    is_internal: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    slow_threshold: 'Mapped[int]' = mapped_column(Integer, nullable=False, default=99999)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    def __init__(self, id=None, name=None, is_active=None, impl_name=None, is_internal=None, wsdl=None,
            wsdl_name=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.impl_name = impl_name
        self.is_internal = is_internal
        self.wsdl = wsdl
        self.wsdl_name = wsdl_name
        self.plain_http_channels = [] # Not used by the database
        self.soap_channels = [] # Not used by the database
        self.amqp_channels = [] # Not used by the database
        self.scheduler_jobs = [] # Not used by the database
        self.deployment_info = [] # Not used by the database
        self.source_info = None # Not used by the database
        self.may_be_deleted = False # Not used by the database

# ################################################################################################################################
# ################################################################################################################################

class DeployedService(Base):
    """ A service living on a given server.
    """
    __tablename__ = 'deployed_service'
    __table_args__ = (UniqueConstraint('server_id', 'service_id'), {})

    deployment_time: 'Mapped[datetime]' = mapped_column(DateTime(), nullable=False)
    details: 'Mapped[str]' = mapped_column(String(2000), nullable=False)
    source: 'Mapped[bytesnone]' = mapped_column(LargeBinary(500000), nullable=True)
    source_path: 'Mapped[strnone]' = mapped_column(String(2000), nullable=True)
    source_hash: 'Mapped[strnone]' = mapped_column(String(512), nullable=True)
    source_hash_method: 'Mapped[strnone]' = mapped_column(String(20), nullable=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    server_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('server.id', ondelete='CASCADE'), nullable=False, primary_key=True)
    server = relationship(Server, backref=backref('deployed_services', order_by=deployment_time, cascade='all, delete, delete-orphan'))

    service_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('service.id', ondelete='CASCADE'), nullable=False, primary_key=True)
    service = relationship(Service, backref=backref('deployment_data', order_by=deployment_time, cascade='all, delete, delete-orphan'))

    def __init__(self, deployment_time, details, server_id, service_id, source, source_path, source_hash, source_hash_method):
        self.deployment_time = deployment_time
        self.details = details
        self.server_id = server_id
        self.service_id = service_id
        self.source = source
        self.source_path = source_path
        self.source_hash = source_hash
        self.source_hash_method = source_hash_method

# ################################################################################################################################
# ################################################################################################################################

class Job(Base):
    """ A scheduler's job. Stores all the information needed to execute a job
    if it's a one-time job, otherwise the information is kept in related tables.
    """
    __tablename__ = 'job'
    __table_args__ = (
        UniqueConstraint('name'),

        # A job is handled by exactly one of a service and a workflow
        CheckConstraint(
            '(service_id IS NOT NULL AND workflow_name IS NULL) OR (service_id IS NULL AND workflow_name IS NOT NULL)',
            name='job_handler_check'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('job_id_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    job_type: 'Mapped[str]' = mapped_column(Enum(SCHEDULER.JOB_TYPE.ONE_TIME, SCHEDULER.JOB_TYPE.INTERVAL_BASED, name='job_type'), nullable=False)
    start_date: 'Mapped[datetime]' = mapped_column(DateTime(), nullable=False)
    extra: 'Mapped[strnone]' = mapped_column(Text(), nullable=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    service_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('service.id', ondelete='CASCADE'), nullable=True)
    service = relationship(Service, backref=backref('jobs', order_by=name, cascade='all, delete, delete-orphan'))

    # The workflow that handles a job in place of a service, always started in its latest version
    workflow_name: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)

    def __init__(self, id=None, name=None, is_active=None, job_type=None, start_date=None, extra=None,
            service=None, service_id=None, service_name=None, interval_based=None,
            definition_text=None, job_type_friendly=None, workflow_name=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.job_type = job_type
        self.start_date = start_date
        self.extra = extra
        self.service = service
        self.service_id = service_id
        self.service_name = service_name # Not used by the database
        self.workflow_name = workflow_name
        self.interval_based = interval_based
        self.definition_text = definition_text # Not used by the database
        self.job_type_friendly = job_type_friendly # Not used by the database

# ################################################################################################################################
# ################################################################################################################################

class IntervalBasedJob(Base):
    """ An interval-based scheduler's job.
    """
    __tablename__ = 'job_interval_based'
    __table_args__ = (UniqueConstraint('job_id'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('job_intrvl_seq'), primary_key=True)
    job_id: 'Mapped[int]' = mapped_column(Integer, nullable=False)

    weeks: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    days: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    hours: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    minutes: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    seconds: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    repeats: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    job_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('job.id', ondelete='CASCADE'), nullable=False)
    job = relationship(Job, backref=backref('interval_based', uselist=False, cascade='all, delete, delete-orphan', single_parent=True))

    def __init__(self, id=None, job=None, weeks=None, days=None, hours=None, minutes=None, seconds=None, repeats=None,
            definition_text=None):
        self.id = id
        self.job = job
        self.weeks = weeks
        self.days = days
        self.hours = hours
        self.minutes = minutes
        self.seconds = seconds
        self.repeats = repeats
        self.definition_text = definition_text # Not used by the database

# ################################################################################################################################
# ################################################################################################################################

class OutgoingAMQP(Base):
    """ An outgoing AMQP connection.
    """
    __tablename__ = 'out_amqp'
    __table_args__ = (UniqueConstraint('name',), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('out_amqp_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    address: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    username: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    password: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    delivery_mode: 'Mapped[int]' = mapped_column(SmallInteger(), nullable=False)
    priority: 'Mapped[int]' = mapped_column(SmallInteger(), server_default=str(AMQP.DEFAULT.PRIORITY), nullable=False)

    content_type: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    content_encoding: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    expiration: 'Mapped[intnone]' = mapped_column(Integer(), nullable=True)
    user_id: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    app_id: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    pool_size: 'Mapped[int]' = mapped_column(SmallInteger(), nullable=False)

    frame_max: 'Mapped[intnone]' = mapped_column(Integer(), nullable=True, server_default='131072')
    heartbeat: 'Mapped[intnone]' = mapped_column(Integer(), nullable=True, server_default='30')

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    def __init__(self, id=None, name=None, is_active=None, delivery_mode=None, priority=None, content_type=None,
            content_encoding=None, expiration=None, user_id=None, app_id=None, delivery_mode_text=None,
            def_name=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.delivery_mode = delivery_mode
        self.priority = priority
        self.content_type = content_type
        self.content_encoding = content_encoding
        self.expiration = expiration
        self.user_id = user_id
        self.app_id = app_id
        self.delivery_mode_text = delivery_mode_text # Not used by the DB
        self.def_name = def_name # Not used by the DB

# ################################################################################################################################
# ################################################################################################################################

class OutgoingOdoo(Base):
    """ An outgoing Odoo connection.
    """
    __tablename__ = 'out_odoo'
    __table_args__ = (UniqueConstraint('name'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('out_odoo_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    host: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    port: 'Mapped[int]' = mapped_column(Integer(), nullable=False, server_default=str(ODOO.DEFAULT.PORT))
    user: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    database: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    protocol: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    pool_size: 'Mapped[int]' = mapped_column(Integer(), nullable=False, server_default=str(ODOO.DEFAULT.POOL_SIZE))
    password: 'Mapped[str]' = mapped_column(String(400), nullable=False)
    client_type: 'Mapped[str]' = mapped_column(String(40), nullable=False, server_default=str(ODOO.CLIENT_TYPE.OPENERP_CLIENT_LIB))

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    def __init__(self):
        self.protocol_name = None # Not used by the DB

# ################################################################################################################################
# ################################################################################################################################

class ChannelAMQP(Base):
    """ An incoming AMQP connection.
    """
    __tablename__ = 'channel_amqp'
    __table_args__ = (UniqueConstraint('name',), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('channel_amqp_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    address: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    username: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    password: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    queue: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    consumer_tag_prefix: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    pool_size: 'Mapped[int]' = mapped_column(Integer, nullable=False)
    ack_mode: 'Mapped[str]' = mapped_column(String(20), nullable=False)
    prefetch_count: 'Mapped[int]' = mapped_column(Integer, nullable=False)
    data_format: 'Mapped[strnone]' = mapped_column(String(20), nullable=True)

    frame_max: 'Mapped[intnone]' = mapped_column(Integer(), nullable=True, server_default='131072')
    heartbeat: 'Mapped[intnone]' = mapped_column(Integer(), nullable=True, server_default='30')

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    service_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('service.id', ondelete='CASCADE'), nullable=False)
    service = relationship(Service, backref=backref('channels_amqp', order_by=name, cascade='all, delete, delete-orphan'))

    def __init__(self, id=None, name=None, is_active=None, queue=None, consumer_tag_prefix=None,
            service_name=None, data_format=None):
        self.id = id
        self.name = name
        self.is_active = is_active
        self.queue = queue
        self.consumer_tag_prefix = consumer_tag_prefix
        self.service_name = service_name # Not used by the DB
        self.data_format = data_format

# ################################################################################################################################
# ################################################################################################################################

class DeploymentPackage(Base):
    """ A package to be deployed onto a server, either a plain .py/.pyw or
    a Distutils2 archive.
    """
    __tablename__ = 'deployment_package'

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('depl_package_seq'), primary_key=True)
    deployment_time: 'Mapped[datetime]' = mapped_column(DateTime(), nullable=False)
    details: 'Mapped[str]' = mapped_column(String(2000), nullable=False)

    payload_name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    payload: 'Mapped[bytes]' = mapped_column(LargeBinary(5000000), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    server_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('server.id', ondelete='CASCADE'), nullable=False, primary_key=False)
    server = relationship(
        Server, backref=backref('originating_deployment_packages',
            order_by=deployment_time, cascade='all, delete, delete-orphan'))

    def __init__(self, id=None, deployment_time=None, details=None, payload_name=None, payload=None):
        self.id = id
        self.deployment_time = deployment_time
        self.details = details
        self.payload_name = payload_name
        self.payload = payload

# ################################################################################################################################
# ################################################################################################################################

class SMTP(Base):
    __tablename__ = 'email_smtp'
    __table_args__ = (UniqueConstraint('name'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('email_smtp_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    host: 'Mapped[str]' = mapped_column(String(400), nullable=False)
    port: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    timeout: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    is_debug: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    username: 'Mapped[strnone]' = mapped_column(String(400), nullable=True)
    password: 'Mapped[strnone]' = mapped_column(String(400), nullable=True)
    mode: 'Mapped[str]' = mapped_column(String(20), nullable=False)
    ping_address: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

# ################################################################################################################################
# ################################################################################################################################

class IMAP(Base):
    __tablename__ = 'email_imap'
    __table_args__ = (UniqueConstraint('name'), {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('email_imap_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    host: 'Mapped[str]' = mapped_column(String(400), nullable=False)
    port: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    timeout: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    debug_level: 'Mapped[int]' = mapped_column(Integer(), nullable=False)
    username: 'Mapped[strnone]' = mapped_column(String(400), nullable=True)
    password: 'Mapped[strnone]' = mapped_column(String(400), nullable=True)
    mode: 'Mapped[str]' = mapped_column(String(20), nullable=False)
    get_criteria: 'Mapped[str]' = mapped_column(String(2000), nullable=False)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

# ################################################################################################################################
# ################################################################################################################################

class GenericObject(Base):
    """ A generic data object.
    """
    __tablename__ = 'generic_object'
    __table_args__ = (
        Index('gen_obj_uq_name_type', 'name', 'type_', unique=True),
        Index('gen_obj_par_id', 'parent_id', 'parent_type', unique=False),
        Index('gen_obj_cat_id', 'category_id', unique=False),
        Index('gen_obj_cat_subcat_id', 'category_id', 'subcategory_id', unique=False),
        Index('gen_obj_cat_name', 'category_name', unique=False),
        Index('gen_obj_cat_subc_name', 'category_name', 'subcategory_name', unique=False),
        Index('gen_obj_par_obj_id', 'parent_object_id', unique=False),
    {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('generic_object_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(191), nullable=False)

    type_: 'Mapped[str]' = mapped_column(String(191), nullable=False)
    subtype: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)

    category_id: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)
    subcategory_id: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)

    creation_time: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    last_modified: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    category_name: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)
    subcategory_name: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)

    # This references back to generic objects
    parent_object_id: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)

    # This may reference objects other than the current model
    parent_id: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)
    parent_type: 'Mapped[strnone]' = mapped_column(String(191), nullable=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    generic_conn_def_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('generic_conn_def.id', ondelete='CASCADE'), nullable=True)
    generic_conn_def_sec_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('generic_conn_def_sec.id', ondelete='CASCADE'), nullable=True)
    generic_conn_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('generic_conn.id', ondelete='CASCADE'), nullable=True)
    generic_conn_sec_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('generic_conn_sec.id', ondelete='CASCADE'), nullable=True)
    generic_conn_client_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('generic_conn_client.id', ondelete='CASCADE'), nullable=True)

# ################################################################################################################################
# ################################################################################################################################

class GenericConnDef(Base):
    """ Generic connection definitions - with details kept in JSON.
    """
    __tablename__ = 'generic_conn_def'
    __table_args__ = (
        UniqueConstraint('name', 'type_'),
    {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('generic_conn_def_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    type_: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_internal: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False, default=False)
    cache_expiry: 'Mapped[intnone]' = mapped_column(Integer, nullable=True, default=0)
    address: 'Mapped[strnone]' = mapped_column(Text(), nullable=True)
    port: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    timeout: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    data_format: 'Mapped[strnone]' = mapped_column(String(60), nullable=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    # Both are needed because some connections can be duplex
    is_channel: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_outconn: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    version: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    extra: 'Mapped[strnone]' = mapped_column(Text(), nullable=True)
    pool_size: 'Mapped[int]' = mapped_column(Integer(), nullable=False)

    # This can be used if only one security definition should be assigned to the object
    username: 'Mapped[strnone]' = mapped_column(String(1000), nullable=True)
    username_type: 'Mapped[strnone]' = mapped_column(String(45), nullable=True)
    secret: 'Mapped[strnone]' = mapped_column(String(1000), nullable=True)
    secret_type: 'Mapped[strnone]' = mapped_column(String(45), nullable=True)

# ################################################################################################################################
# ################################################################################################################################

class GenericConnDefSec(Base):
    """ N:N security mappings for generic connection definitions.
    """
    __tablename__ = 'generic_conn_def_sec'
    __table_args__ = (
        UniqueConstraint('conn_def_id', 'sec_base_id'),
    {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('generic_conn_def_sec_seq'), primary_key=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    conn_def_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('generic_conn_def.id', ondelete='CASCADE'), nullable=False)
    conn_def = relationship(GenericConnDef, backref=backref('generic_conn_def_sec_list', order_by=id,
        cascade='all, delete, delete-orphan'))

    sec_base_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), nullable=False)
    sec_base = relationship(SecurityBase, backref=backref('generic_conn_def_sec_list', order_by=id,
        cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################

class GenericConn(Base):
    """ Generic connections - with details kept in JSON.
    """
    __tablename__ = 'generic_conn'
    __table_args__ = (
        UniqueConstraint('name', 'type_'),
    {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('generic_conn_def_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    type_: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    is_active: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_internal: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False, default=False)
    cache_expiry: 'Mapped[intnone]' = mapped_column(Integer, nullable=True, default=0)
    address: 'Mapped[strnone]' = mapped_column(Text(), nullable=True)
    port: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    timeout: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    data_format: 'Mapped[strnone]' = mapped_column(String(60), nullable=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    # Both are needed because some connections can be duplex
    is_channel: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)
    is_outconn: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    version: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)
    extra: 'Mapped[strnone]' = mapped_column(Text(), nullable=True)
    pool_size: 'Mapped[intnone]' = mapped_column(Integer(), nullable=True)

    # This can be used if only one security definition should be assigned to the object
    username: 'Mapped[strnone]' = mapped_column(String(1000), nullable=True)
    username_type: 'Mapped[strnone]' = mapped_column(String(45), nullable=True)
    secret: 'Mapped[strnone]' = mapped_column(String(1000), nullable=True)
    secret_type: 'Mapped[strnone]' = mapped_column(String(45), nullable=True)

    # Some connections will have a connection definition assigned
    conn_def_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('generic_conn_def.id', ondelete='CASCADE'), nullable=True)
    conn_def = relationship(GenericConnDef, backref=backref('generic_conn_def_list',
        order_by=id, cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################

class GenericConnSec(Base):
    """ N:N security mappings for generic connections.
    """
    __tablename__ = 'generic_conn_sec'
    __table_args__ = (
        UniqueConstraint('conn_id', 'sec_base_id'),
    {})

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('generic_conn_sec_seq'), primary_key=True)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

    conn_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('generic_conn.id', ondelete='CASCADE'), nullable=False)
    conn = relationship(GenericConn, backref=backref('generic_conn_list', order_by=id,
        cascade='all, delete, delete-orphan'))

    sec_base_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), nullable=False)
    sec_base = relationship(SecurityBase, backref=backref('generic_conn_sec_list', order_by=id,
        cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################

class GenericConnClient(Base):
    """ A live client connection.
    """
    __tablename__ = 'generic_conn_client'
    __table_args__ = (
        Index('gen_conn_cli_idx', 'pub_client_id', unique=False),
        Index('gen_conn_cli_ext_n_idx', 'ext_client_name', unique=False),
        Index('gen_conn_cli_ext_i_idx', 'ext_client_id', unique=False),
        Index('gen_conn_cli_pr_addr_idx', 'peer_address', unique=False),
        Index('gen_conn_cli_pr_fqdn_idx', 'peer_fqdn', unique=False),
    {})

    # This ID is for SQL
    id: 'Mapped[int]' = mapped_column(Integer, Sequence('generic_conn_client_seq'), primary_key=True)

    is_internal: 'Mapped[bool]' = mapped_column(Boolean(), nullable=False)

    # This one is assigned by Zato
    pub_client_id: 'Mapped[str]' = mapped_column(String(200), nullable=False)

    # These are assigned by clients themselves
    ext_client_id: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    ext_client_name: 'Mapped[strnone]' = mapped_column(String(200), nullable=True)

    local_address: 'Mapped[str]' = mapped_column(String(400), nullable=False)
    peer_address: 'Mapped[str]' = mapped_column(String(400), nullable=False)
    peer_fqdn: 'Mapped[str]' = mapped_column(String(400), nullable=False)

    connection_time: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False)
    last_seen: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False)

    server_proc_pid: 'Mapped[intnone]' = mapped_column(Integer, nullable=True)
    server_name: 'Mapped[strnone]' = mapped_column(String(200), nullable=True) # References server.name

    conn_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('generic_conn.id', ondelete='CASCADE'), nullable=False)
    conn = relationship(
        GenericConn, backref=backref('clients', order_by=local_address, cascade='all, delete, delete-orphan'))

    server_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('server.id', ondelete='CASCADE'), nullable=True)
    server = relationship(
        Server, backref=backref('gen_conn_clients', order_by=local_address, cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################

class PubSubTopic(Base):
    """ Represents a Pub/Sub topic that messages can be published to.
    """
    __tablename__ = 'pubsub_topic'
    __table_args__ = (
        UniqueConstraint('name'),
        {}
    )

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('pubsub_topic_id_seq'), primary_key=True)
    name: 'Mapped[str]' = mapped_column(String(400), nullable=False)
    description: 'Mapped[strnone]' = mapped_column(Text, nullable=True)
    is_active: 'Mapped[bool]' = mapped_column(Boolean, nullable=False, default=True)
    created: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=_utcnow)
    last_updated: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)

    # JSON data is here
    opaque1: 'Mapped[any_]' = mapped_column(_JSON(), nullable=True)

# ################################################################################################################################
# ################################################################################################################################

class PubSubPermission(Base):
    """ Defines publication/subscription permissions for a security definition.
    """
    __tablename__ = 'pubsub_permission'
    __table_args__ = (
        UniqueConstraint('sec_base_id', 'pattern', 'access_type'),
        {}
    )

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('pubsub_permission_id_seq'), primary_key=True)
    pattern: 'Mapped[str]' = mapped_column(Text, nullable=False)
    access_type: 'Mapped[str]' = mapped_column(String(20), nullable=False) # publisher, subscriber or publisher-subscriber
    is_active: 'Mapped[bool]' = mapped_column(Boolean, nullable=False, default=True)
    created: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=_utcnow)
    last_updated: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)

    sec_base_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), nullable=False)
    sec_base = relationship('SecurityBase', backref=backref('pubsub_permissions', order_by=id, cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################

class PubSubSubscription(Base):
    """ Represents a subscription of an API client or of a service to a topic.
    """
    __tablename__ = 'pubsub_subscription'
    __table_args__ = (
        Index('pubsub_sub_key_idx', 'sub_key', unique=False),
    )

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('pubsub_subscription_id_seq'), primary_key=True)
    sub_key: 'Mapped[str]' = mapped_column(String(200), nullable=False)
    created: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=_utcnow)
    last_updated: 'Mapped[datetime]' = mapped_column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)

    is_pub_active: 'Mapped[bool]' = mapped_column(Boolean, nullable=False, default=True)
    is_delivery_active: 'Mapped[bool]' = mapped_column(Boolean, nullable=False, default=True)

    delivery_type: 'Mapped[str]' = mapped_column(String(20), nullable=False)
    push_type: 'Mapped[strnone]' = mapped_column(String(20), nullable=True) # Either 'rest' or 'service'

    # A subscriber that is a service, with a push type of 'service', has no security definition
    sec_base_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('sec_base.id', ondelete='CASCADE'), nullable=True)
    sec_base = relationship('SecurityBase', backref=backref('pubsub_subscriptions', order_by=id, cascade='all, delete, delete-orphan'))

    rest_push_endpoint_id: 'Mapped[intnone]' = mapped_column(Integer, ForeignKey('http_soap.id', ondelete='CASCADE'), nullable=True)
    rest_push_endpoint = relationship('HTTPSOAP', backref=backref('pubsub_rest_push_endpoints', order_by=id, cascade='all, delete, delete-orphan'))

    # This is equivalent to service.name but cannot be turned into a foreing key
    push_service_name: 'Mapped[strnone]' = mapped_column(String(400), nullable=True)

    # How many messages one push request to a REST endpoint contains
    push_batch_size: 'Mapped[int]' = mapped_column(Integer(), nullable=False, server_default=str(PubSub.Delivery.Push_Batch_Size_Default))

    # Not used by the DB
    topic_name_list = None
    topic_link_list = None

# ################################################################################################################################
# ################################################################################################################################

class PubSubSubscriptionTopic(Base):
    """ Represents a list of topics assigned to a subscription.
    """
    __tablename__ = 'pubsub_subscription_topic'
    __table_args__ = (
        UniqueConstraint('subscription_id', 'topic_id'),
    )

    id: 'Mapped[int]' = mapped_column(Integer, Sequence('pubsub_subscription_topic_id_seq'), primary_key=True)
    pattern_matched: 'Mapped[str]' = mapped_column(String(400), nullable=False)

    is_pub_enabled: 'Mapped[bool]' = mapped_column(Boolean, nullable=False, default=True)
    is_delivery_enabled: 'Mapped[bool]' = mapped_column(Boolean, nullable=False, default=True)

    subscription_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('pubsub_subscription.id', ondelete='CASCADE'), nullable=False)
    subscription = relationship('PubSubSubscription', backref=backref('topics', order_by=id, cascade='all, delete, delete-orphan'))

    topic_id: 'Mapped[int]' = mapped_column(Integer, ForeignKey('pubsub_topic.id', ondelete='CASCADE'), nullable=False)
    topic = relationship('PubSubTopic', backref=backref('subscription_topics', order_by=id, cascade='all, delete, delete-orphan'))

# ################################################################################################################################
# ################################################################################################################################
