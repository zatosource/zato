# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from functools import wraps

# Bunch
from zato.common.ext.bunch import bunchify

# SQLAlchemy
from sqlalchemy import and_, cast as sa_cast, func, not_, or_, Text
from sqlalchemy.sql.expression import case

# Zato
from zato.common.api import AMQP_Subtype_Plain, GENERIC, MISC, \
     PARAMS_PRIORITY, PubSub, URL_PARAMS_PRIORITY
from zato.common.json_internal import dumps, loads
from zato.common.odb.model import APIKeySecurity, ChannelAMQP, \
    DeployedService, HTTPBasicAuth, HTTPSOAP, IMAP, IntervalBasedJob, Job, \
    MTLSSecurity, NTLM, OAuth, OutgoingOdoo, OutgoingAMQP, PubSubPermission, PubSubSubscription, \
    PubSubSubscriptionTopic, PubSubTopic, SecurityBase, Server, Service, SMTP, SPNEGOSecurity, SQLConnectionPool, WSSecurity
from zato.common.util.search import SearchResults as _SearchResults

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.common.typing_ import any_, list_, strlist, strnone

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

pubsub_publisher = PubSub.API_Client.Publisher
pubsub_subscriber = PubSub.API_Client.Subscriber
pubsub_publisher_subscriber = PubSub.API_Client.Publisher_Subscriber

# ################################################################################################################################
# ################################################################################################################################

_not_given = object()
_no_page_limit = 2 ** 24 # ~16.7 million results, tops
_gen_attr = GENERIC.ATTR_NAME

# ################################################################################################################################

def count(session, q):
    _q = q.statement.with_only_columns(func.count(), maintain_column_froms=True).order_by(None)
    return session.execute(_q).scalar()

# ################################################################################################################################

class _QueryConfig:

    @staticmethod
    def supports_kwargs(query_func):
        """ Returns True if the given query func supports kwargs, False otherwise.
        """
        return query_func.__name__ in {
            'http_soap_list',
            'pubsub_permission_list',
        }

# ################################################################################################################################

class _SearchWrapper:
    """ Wraps results in pagination and/or filters out objects by their name or other attributes.
    """
    def __init__(self, q, default_page_size=_no_page_limit, **config):

        # Apply WHERE conditions
        where = config.get('where') or _not_given
        if where is not _not_given:
            q = q.filter(where)
        else:

            filters = []

            if query := config.get('query', []):
                query = query if isinstance(query, (list, tuple)) else [query]

            if filter_by := config.get('filter_by', []):
                filter_by = filter_by if isinstance(filter_by, (list, tuple)) else [filter_by]
                len_filter_by = len(filter_by)
                for column in filter_by:
                    for criterion in query:
                        expression = column.contains(criterion)
                        if criterion.startswith('-'):
                            expression = not_(expression)
                        and_filter = and_(*[expression]) # type: ignore
                        filters.append(and_filter)

                # We need to use "or" if we filter by more then one column
                # to let the filters match all of them independently.
                if filters:
                    if len_filter_by > 1:
                        combine_criteria_using = or_
                    else:
                        combine_criteria_using = and_

                    q = q.filter(combine_criteria_using(*filters))

        # Total number of results
        total_q = q.statement.with_only_columns(func.count(), maintain_column_froms=True).order_by(None)
        self.total = q.session.execute(total_q).scalar()

        # Pagination
        page_size = config.get('page_size', default_page_size)
        cur_page = config.get('cur_page', 0)

        slice_from = cur_page * page_size
        slice_to = slice_from + page_size

        self.q = q.slice(slice_from, slice_to)

# ################################################################################################################################

def query_wrapper(func):
    """ A decorator for queries which works out whether a given query function should return the result only
    or a column list retrieved in addition to the result. This is useful because some callers prefer the former
    and some need the latter. Also, paginates the results if requested to by the caller.
    """
    @wraps(func)
    def inner(*args, **kwargs):

        # Each query function will have the last argument either False or True
        # depending on whether columns are needed or not.
        needs_columns = args[-1]

        if _QueryConfig.supports_kwargs(func):
            result = func(*args, **kwargs)
        else:
            result = func(*args)

        tool = _SearchWrapper(result, **kwargs)
        result = _SearchResults(tool.q, tool.q.all(), tool.q.subquery().columns, tool.total)

        if needs_columns:
            return result, result.columns

        return result

    return inner

# ################################################################################################################################

def bunch_maker(func):
    """ Turns SQLAlchemy rows into bunch instances, taking opaque elements into account.
    """
    @wraps(func)
    def inner(*args, **kwargs):

        result = func(*args, **kwargs)
        out = bunchify(result._asdict())

        opaque = out.pop(_gen_attr, None)
        if opaque:
            opaque = loads(opaque)
            out.update(opaque)

        return out

    return inner

# ################################################################################################################################

def internal_channel_list(session):
    """ All the HTTP/SOAP channels that point to internal services.
    """
    return session.query(
        HTTPSOAP.soap_action, Service.name).\
        filter(HTTPSOAP.service_id==Service.id).\
        filter(Service.is_internal==True) # noqa: E712

# ################################################################################################################################

def _job(session):
    return session.query(
        Job.id,
        Job.name,
        Job.is_active,
        Job.job_type,
        Job.start_date,
        Job.extra,
        Job.opaque1,
        Job.workflow_name,
        Service.name.label('service_name'),
        Service.impl_name.label('service_impl_name'),
        Service.id.label('service_id'),
        IntervalBasedJob.weeks,
        IntervalBasedJob.days,
        IntervalBasedJob.hours,
        IntervalBasedJob.minutes,
        IntervalBasedJob.seconds,
        IntervalBasedJob.repeats,
        ).\
        outerjoin(IntervalBasedJob, Job.id==IntervalBasedJob.job_id).\
        outerjoin(Service, Job.service_id==Service.id)

@query_wrapper
def job_list(session, service_name=None, needs_columns=False):
    """ All the scheduler's jobs defined in the ODB.
    """
    q = _job(session)

    if service_name:
        q = q.filter(Service.name==service_name)

    return q.\
        order_by(Job.name)

def job_by_id(session, job_id):
    """ A scheduler's job fetched by its ID.
    """
    return _job(session).\
        filter(Job.id==job_id).\
        one()

def job_by_name(session, name):
    """ A scheduler's job fetched by its name.
    """
    return _job(session).\
        filter(Job.name==name).\
        first()

# ################################################################################################################################

def _sec_base(session):
    return session.query(
        SecurityBase.id,
        SecurityBase.is_active,
        SecurityBase.sec_type,
        SecurityBase.name,
        SecurityBase.username)

def sec_base(session, sec_base_id, use_one=True):
    q = _sec_base(session).\
        filter(SecurityBase.id==sec_base_id)

    if use_one:
        result = q.one()
    else:
        result = q.first()

    return result

@query_wrapper
def apikey_security_list(session, needs_columns=False):
    """ All the API keys.
    """
    return session.query(
        APIKeySecurity.id,
        APIKeySecurity.name,
        APIKeySecurity.is_active,
        APIKeySecurity.username,
        APIKeySecurity.password,
        APIKeySecurity.sec_type,
        APIKeySecurity.opaque1,
        ).\
        filter(SecurityBase.id==APIKeySecurity.id).\
        order_by(SecurityBase.name)

@query_wrapper
def basic_auth_list(session, needs_columns=False):
    """ All the HTTP Basic Auth definitions.
    """
    q = session.query(
        HTTPBasicAuth.id,
        HTTPBasicAuth.name,
        HTTPBasicAuth.is_active,
        HTTPBasicAuth.username,
        HTTPBasicAuth.realm,
        HTTPBasicAuth.password,
        HTTPBasicAuth.sec_type,
        HTTPBasicAuth.password_type,
        HTTPBasicAuth.opaque1)

    q = q.filter(SecurityBase.id==HTTPBasicAuth.id).\
        order_by(SecurityBase.name)

    return q

@query_wrapper
def ntlm_list(session, needs_columns=False):
    """ All the NTLM definitions.
    """
    return session.query(
        NTLM.id, NTLM.name,
        NTLM.is_active,
        NTLM.username,
        NTLM.password, NTLM.sec_type,
        NTLM.password_type).\
        filter(SecurityBase.id==NTLM.id).\
        order_by(SecurityBase.name)

@query_wrapper
def mtls_list(session, needs_columns=False):
    """ All the mTLS definitions.
    """
    return session.query(
        MTLSSecurity.id, MTLSSecurity.name,
        MTLSSecurity.is_active,
        MTLSSecurity.sec_type,
        MTLSSecurity.opaque1).\
        filter(SecurityBase.id==MTLSSecurity.id).\
        order_by(SecurityBase.name)

@query_wrapper
def spnego_list(session, needs_columns=False):
    """ All the Kerberos (SPNEGO) definitions.
    """
    return session.query(
        SPNEGOSecurity.id, SPNEGOSecurity.name,
        SPNEGOSecurity.is_active,
        SPNEGOSecurity.sec_type,
        SPNEGOSecurity.opaque1).\
        filter(SecurityBase.id==SPNEGOSecurity.id).\
        order_by(SecurityBase.name)

@query_wrapper
def wss_list(session, needs_columns=False):
    """ All the WS-Security definitions.
    """
    return session.query(
        WSSecurity.id, WSSecurity.name,
        WSSecurity.is_active,
        WSSecurity.username,
        WSSecurity.password, WSSecurity.sec_type,
        WSSecurity.password_type,
        WSSecurity.opaque1).\
        filter(SecurityBase.id==WSSecurity.id).\
        order_by(SecurityBase.name)

@query_wrapper
def oauth_list(session, needs_columns=False):
    """ All the OAuth definitions.
    """
    out = session.query(
        OAuth.id,
        OAuth.name,
        OAuth.is_active,
        OAuth.username,
        OAuth.password,
        OAuth.proto_version,
        OAuth.sig_method,
        OAuth.max_nonce_log,
        OAuth.sec_type,
        OAuth.opaque1,
        ).\
    filter(SecurityBase.id==OAuth.id).\
    order_by(SecurityBase.name)

    return out

# ################################################################################################################################

def _amqp_stored_fragment(value:'any_') -> 'str':
    """ Returns the text under which a value appears inside a stored opaque JSON document.
    The application assigns an already-serialized document to the column and the JSON column type
    serializes it once more on the way to the database, hence the double dumps.
    """
    document = dumps(value)
    stored = dumps(document)

    # Strip the outer string quotes added by the second serialization
    out = stored[1:-1]
    return out

# ################################################################################################################################

def _amqp_subtype_filter(query:'any_', column:'any_', subtype:'str') -> 'any_':
    """ Narrows an AMQP query down to connections of the given subtype, e.g. plain AMQP or Azure Service Bus.
    The subtype is kept in the connection's opaque attributes, serialized to JSON.
    """

    # The subtype key/value pair as it appears in the stored document, without the object braces,
    # so the marker can match inside a larger opaque document.
    marker = _amqp_stored_fragment({'subtype': subtype})
    marker = marker[1:-1]

    # The key alone, for telling apart rows that have no subtype at all
    key_marker = _amqp_stored_fragment('subtype')

    # The column is compared as text - the cast keeps the JSON column type
    # from serializing the comparison values themselves. Autoescape gives the LIKE pattern
    # an explicit escape character, which keeps the backslashes of the stored document
    # from being treated as a default escape character.
    column_as_text = sa_cast(column, Text)

    # Plain AMQP also covers connections that predate subtypes - their opaque attributes
    # are either NULL or do not have any subtype marker at all ..
    if subtype == AMQP_Subtype_Plain:
        no_opaque_attrs = column.is_(None)
        no_subtype_marker = not_(column_as_text.contains(key_marker, autoescape=True))
        out = query.filter(or_(no_opaque_attrs, no_subtype_marker, column_as_text.contains(marker, autoescape=True)))

    # .. any other subtype must be marked explicitly.
    else:
        out = query.filter(column_as_text.contains(marker, autoescape=True))

    return out

# ################################################################################################################################

def _out_amqp(session):
    return session.query(
        OutgoingAMQP.id,
        OutgoingAMQP.name,
        OutgoingAMQP.is_active,
        OutgoingAMQP.address,
        OutgoingAMQP.username,
        OutgoingAMQP.password,
        OutgoingAMQP.delivery_mode,
        OutgoingAMQP.priority,
        OutgoingAMQP.content_type,
        OutgoingAMQP.content_encoding,
        OutgoingAMQP.expiration,
        OutgoingAMQP.pool_size,
        OutgoingAMQP.user_id,
        OutgoingAMQP.app_id
        ).\
        order_by(OutgoingAMQP.name)

def out_amqp(session, id):
    """ An outgoing AMQP connection.
    """
    return _out_amqp(session).\
        filter(OutgoingAMQP.id==id).\
        one()

@query_wrapper
def out_amqp_list(session, subtype:'strnone'=None, needs_columns=False):
    """ Outgoing AMQP connections, optionally of a single subtype only.
    """
    query = _out_amqp(session)

    # Without a subtype on input, all the connections are returned, e.g. for the server to start all the connectors
    if subtype:
        query = _amqp_subtype_filter(query, OutgoingAMQP.opaque1, subtype)

    return query

# ################################################################################################################################

def _channel_amqp(session):
    return session.query(
        ChannelAMQP.id,
        ChannelAMQP.name,
        ChannelAMQP.is_active,
        ChannelAMQP.address,
        ChannelAMQP.username,
        ChannelAMQP.password,
        ChannelAMQP.queue,
        ChannelAMQP.consumer_tag_prefix,
        ChannelAMQP.pool_size,
        ChannelAMQP.ack_mode,
        ChannelAMQP.prefetch_count,
        ChannelAMQP.data_format,
        Service.name.label('service_name'),
        Service.impl_name.label('service_impl_name')).\
        filter(ChannelAMQP.service_id==Service.id).\
        order_by(ChannelAMQP.name)

def channel_amqp(session, id):
    """ A particular AMQP channel.
    """
    return _channel_amqp(session).\
        filter(ChannelAMQP.id==id).\
        one()

@query_wrapper
def channel_amqp_list(session, subtype:'strnone'=None, needs_columns=False):
    """ AMQP channels, optionally of a single subtype only.
    """
    query = _channel_amqp(session)

    # Without a subtype on input, all the channels are returned, e.g. for the server to start all the connectors
    if subtype:
        query = _amqp_subtype_filter(query, ChannelAMQP.opaque1, subtype)

    return query

# ################################################################################################################################

def _http_soap(session):
    return session.query(
        HTTPSOAP.id,
        HTTPSOAP.name,
        HTTPSOAP.is_active,
        HTTPSOAP.is_internal,
        HTTPSOAP.transport,
        HTTPSOAP.host,
        HTTPSOAP.url_path,
        HTTPSOAP.method,
        HTTPSOAP.soap_action,
        HTTPSOAP.soap_version,
        HTTPSOAP.data_format,
        HTTPSOAP.security_id,
        HTTPSOAP.connection,
        HTTPSOAP.content_type,
        case((HTTPSOAP.ping_method != None, HTTPSOAP.ping_method), else_=MISC.DEFAULT_HTTP_PING_METHOD).label('ping_method'), # noqa
        case((HTTPSOAP.pool_size != None, HTTPSOAP.pool_size), else_=MISC.DEFAULT_HTTP_POOL_SIZE).label('pool_size'), # noqa: E711
        case((HTTPSOAP.merge_url_params_req != None, HTTPSOAP.merge_url_params_req), else_=True).label('merge_url_params_req'), # noqa: E711
        case((HTTPSOAP.url_params_pri != None, HTTPSOAP.url_params_pri), else_=URL_PARAMS_PRIORITY.DEFAULT).label('url_params_pri'), # noqa: E711
        case((HTTPSOAP.params_pri != None, HTTPSOAP.params_pri), else_=PARAMS_PRIORITY.DEFAULT).label('params_pri'), # noqa: E711
        HTTPSOAP.timeout,
        HTTPSOAP.opaque1,
        SecurityBase.sec_type,
        HTTPSOAP.workflow_name,
        Service.name.label('service_name'),
        Service.id.label('service_id'),
        Service.impl_name.label('service_impl_name'),
        SecurityBase.name.label('security_name'),
        SecurityBase.username.label('username'),
        SecurityBase.password.label('password'),
        SecurityBase.password_type.label('password_type'),).\
        outerjoin(Service, Service.id==HTTPSOAP.service_id).\
        outerjoin(SecurityBase, HTTPSOAP.security_id==SecurityBase.id).\
        order_by(HTTPSOAP.name)

def http_soap_security_list(session, connection=None):
    """ HTTP/SOAP security definitions.
    """
    q = _http_soap(session)

    if connection:
        q = q.filter(HTTPSOAP.connection==connection)

    return q

def http_soap(session, item_id=None, name=None):
    """ An HTTP/SOAP connection.
    """
    q = _http_soap(session)

    if item_id:
        q = q.filter(HTTPSOAP.id==item_id)
    elif name:
        q = q.filter(HTTPSOAP.name==name)
    else:
        raise Exception('Exactly one of \'id\' or \'name\' is required')

    return q.one()

@query_wrapper
def http_soap_list(session, connection=None, transport=None, return_internal=True, data_format=None,
    needs_columns=False, *args, **kwargs):
    """ HTTP/SOAP connections, both channels and outgoing ones.
    """
    q = _http_soap(session)

    if connection:
        q = q.filter(HTTPSOAP.connection==connection)

    if transport:
        q = q.filter(HTTPSOAP.transport==transport)

    if not return_internal:
        q = q.filter(
            not_(
                HTTPSOAP.name.startswith('zato') |
                HTTPSOAP.name.startswith('pub.zato') |
                HTTPSOAP.name.startswith('admin.invoke')
            )
        )

    if data_format:
        q = q.filter(HTTPSOAP.data_format.startswith(data_format))

    return q

# ################################################################################################################################

def _out_sql(session):
    return session.query(SQLConnectionPool).\
        order_by(SQLConnectionPool.name)

def out_sql(session, id):
    """ An outgoing SQL connection.
    """
    return _out_sql(session).\
        filter(SQLConnectionPool.id==id).\
        one()

@query_wrapper
def out_sql_list(session, needs_columns=False):
    """ Outgoing SQL connections.
    """
    return _out_sql(session)

# ################################################################################################################################

def _service(session):
    return session.query(
        Service.id,
        Service.name,
        Service.is_active,
        Service.impl_name,
        Service.is_internal,
        Service.slow_threshold,
        Service.opaque1,
        ).\
        order_by(Service.name)

def service(session, id=None, name=None):
    """ A service.
    """
    q = _service(session)

    if name:
        q = q.filter(Service.name==name)
    elif id:
        q = q.filter(Service.id==id)

    return q.one()

@query_wrapper
def service_list(session, return_internal=True, include_list=None, needs_columns=False):
    """ All services.
    """
    q = _service(session)

    if include_list:
        q = q.filter(or_(Service.name.in_(include_list)))
    else:
        if not return_internal:
            q = q.filter(or_(
                Service.name == 'helpers.service-gateway',
                not_(or_(
                    Service.name.startswith('zato'),
                    Service.name.startswith('helpers'),
                    Service.name.startswith('pub.zato'),
                ))
            ))

    return q

@query_wrapper
def service_list_with_include(session, include_list, needs_columns=False):
    q = _service(session)
    return q.filter(Service.name.in_(include_list))

def service_id_list(session, name_list=None):
    return session.query(
        Service.id,
        Service.impl_name).\
        filter(Service.name.in_(name_list))

# ################################################################################################################################

def service_deployment_list(session, service_id=None, include_internal=None):

    query = session.query(
        DeployedService.details,
        Server.name.label('server_name'),
        Server.id.label('server_id'),
        Service.id.label('service_id'),
        Service.name.label('service_name'),
        ).\
        filter(DeployedService.service_id==Service.id).\
        filter(DeployedService.server_id==Server.id)

    if service_id:
        query = query.\
        filter(DeployedService.service_id==service_id)

    if not include_internal:
        query = query.\
            filter(Service.is_internal==False) # type: ignore # noqa: E712

        query = query.filter(
            not_(
                Service.name.startswith('zato') |
                Service.name.startswith('pub.zato') |
                Service.name.startswith('pub.helpers') |
                Service.name.startswith('helpers')
            )
        )

    return query.all()

# ################################################################################################################################

def _email_smtp(session):
    return session.query(SMTP).\
        order_by(SMTP.name)

def email_smtp(session, id):
    """ An SMTP connection.
    """
    return _email_smtp(session).\
        filter(SMTP.id==id).\
        one()

@query_wrapper
def email_smtp_list(session, needs_columns=False):
    """ A list of SMTP connections.
    """
    return _email_smtp(session)

# ################################################################################################################################

def _email_imap(session):
    return session.query(IMAP).\
        order_by(IMAP.name)

def email_imap(session, id):
    """ An IMAP connection.
    """
    return _email_imap(session).\
        filter(IMAP.id==id).\
        one()

@query_wrapper
def email_imap_list(session, needs_columns=False):
    """ A list of IMAP connections.
    """
    return _email_imap(session)

# ################################################################################################################################

def _out_odoo(session):
    return session.query(OutgoingOdoo).\
        order_by(OutgoingOdoo.name)

def out_odoo(session, id):
    """ An individual Odoo connection.
    """
    return _out_odoo(session).\
        filter(OutgoingOdoo.id==id).\
        one()

@query_wrapper
def out_odoo_list(session, needs_columns=False):
    """ A list of Odoo connections.
    """
    return _out_odoo(session)

# ################################################################################################################################

def _pubsub_topic(session):
    return session.query(PubSubTopic).\
        order_by(PubSubTopic.name)

def pubsub_topic(session, id):
    """ An individual Pub/Sub topic.
    """
    return _pubsub_topic(session).\
        filter(PubSubTopic.id==id).\
        one()

@query_wrapper
def pubsub_topic_list(session, filter_by=None, needs_columns=False):
    """ A list of Pub/Sub topics with publisher and subscriber counts.
    """
    # Subquery to count publishers
    publisher_count = session.query(
        PubSubPermission.pattern,
        func.count(PubSubPermission.id).label('publisher_count')
    ).filter(
        PubSubPermission.access_type.in_([pubsub_publisher, pubsub_publisher_subscriber])
    ).group_by(PubSubPermission.pattern).subquery()

    # Subquery to count subscribers
    subscriber_count = session.query(
        PubSubPermission.pattern,
        func.count(PubSubPermission.id).label('subscriber_count')
    ).filter(
        PubSubPermission.access_type.in_([pubsub_subscriber, pubsub_publisher_subscriber])
    ).group_by(PubSubPermission.pattern).subquery()

    # Main query with counts
    query = session.query(
        PubSubTopic,
        func.coalesce(publisher_count.c.publisher_count, 0).label('publisher_count'),
        func.coalesce(subscriber_count.c.subscriber_count, 0).label('subscriber_count')
    ).outerjoin(
        publisher_count, PubSubTopic.name == publisher_count.c.pattern
    ).outerjoin(
        subscriber_count, PubSubTopic.name == subscriber_count.c.pattern
    ).order_by(PubSubTopic.name)

    return query

# ################################################################################################################################

def _pubsub_permission(session, id):
    return session.query(PubSubPermission, SecurityBase).\
        join(SecurityBase, PubSubPermission.sec_base_id == SecurityBase.id).\
        filter(PubSubPermission.id==id)

def pubsub_permission(session, id):
    return _pubsub_permission(session, id).one()

@query_wrapper
def pubsub_permission_list(session, filter_by=None, needs_columns=False, **config):

    # Subquery to count subscriptions per security definition
    subscription_count = session.query(
        PubSubSubscription.sec_base_id,
        func.count(PubSubSubscription.id).label('subscription_count')
    ).filter(
        PubSubSubscription.is_delivery_active == True # noqa: E712
    ).group_by(PubSubSubscription.sec_base_id).subquery()

    # Main query with subscription counts
    query = session.query(
        PubSubPermission,
        SecurityBase.name.label('name'),
        func.coalesce(subscription_count.c.subscription_count, 0).label('subscription_count')
    ).join(
        SecurityBase, PubSubPermission.sec_base_id == SecurityBase.id
    ).outerjoin(
        subscription_count, PubSubPermission.sec_base_id == subscription_count.c.sec_base_id
    )

    # Handle search filtering
    if search_query := config.get('query', []):
        search_query = search_query if isinstance(search_query, (list, tuple)) else [search_query]
        filters = []

        for criterion in search_query:
            # Search in both security definition name and pattern
            name_filter = SecurityBase.name.contains(criterion)
            pattern_filter = PubSubPermission.pattern.contains(criterion)

            if criterion.startswith('-'):
                name_filter = not_(name_filter)
                pattern_filter = not_(pattern_filter)

            # OR between name and pattern for each criterion
            filters.append(or_(name_filter, pattern_filter))

        # AND between different search terms
        if filters:
            query = query.filter(and_(*filters))

    return query.order_by(SecurityBase.name)

# ################################################################################################################################

def _pubsub_subscription(session):

    return session.query(
        PubSubSubscription.id,
        PubSubSubscription.sub_key,
        PubSubSubscription.is_delivery_active,
        PubSubSubscription.is_pub_active,
        PubSubSubscription.sec_base_id,
        PubSubSubscription.created,
        PubSubSubscription.last_updated,
        PubSubSubscription.delivery_type,
        PubSubSubscription.push_type,
        PubSubSubscription.rest_push_endpoint_id,
        PubSubSubscription.push_service_name,
        PubSubSubscription.push_batch_size,
        PubSubTopic.name.label('topic_name'),
        PubSubSubscriptionTopic.is_pub_enabled,
        PubSubSubscriptionTopic.is_delivery_enabled,
        SecurityBase.name.label('sec_name'),
        SecurityBase.username,
        SecurityBase.password.label('password'),
        HTTPSOAP.name.label('rest_push_endpoint_name') # type: ignore
    ).\
        join(PubSubSubscriptionTopic, PubSubSubscription.id == PubSubSubscriptionTopic.subscription_id).\
        join(PubSubTopic, PubSubSubscriptionTopic.topic_id == PubSubTopic.id).\
        outerjoin(SecurityBase, PubSubSubscription.sec_base_id == SecurityBase.id).\
        outerjoin(HTTPSOAP, PubSubSubscription.rest_push_endpoint_id == HTTPSOAP.id).\
        order_by(PubSubTopic.name)

def pubsub_subscription(session, id):
    """ An individual Pub/Sub subscription.
    """
    return _pubsub_subscription(session).\
        filter(PubSubSubscription.id == id).\
        one()

@query_wrapper
def pubsub_subscription_list(session, filter_by=None, needs_columns=False):
    """ A list of Pub/Sub subscriptions.
    """
    query = _pubsub_subscription(session)

    # Apply any additional filtering if provided
    if filter_by:
        if isinstance(filter_by, (list, tuple)):
            for filter_criterion in filter_by:
                query = query.filter(filter_criterion)
        else:
            query = query.filter(filter_by)

    # Group by subscription ID to handle subscriptions with multiple topics
    # This ensures we get one row per subscription with the first topic name
    return query

# ################################################################################################################################

def pubsub_subscriptions_by_sec_base(session:'SASession', sec_base_id:'int') -> 'list_[PubSubSubscription]':
    """ Returns all PubSubSubscription rows for a given security definition.
    """
    out = session.query(PubSubSubscription).\
        filter(PubSubSubscription.sec_base_id == sec_base_id).\
        all()
    return out

# ################################################################################################################################

def pubsub_subscriptions_by_rest_endpoint(
    session:'SASession',
    rest_endpoint_id:'int',
) -> 'list_[PubSubSubscription]':
    """ Returns all PubSubSubscription rows whose push endpoint is the given HTTPSOAP connection.
    """
    out = session.query(PubSubSubscription).\
        filter(PubSubSubscription.rest_push_endpoint_id == rest_endpoint_id).\
        all()
    return out

# ################################################################################################################################

def pubsub_subscription_topic_names(session:'SASession', subscription_id:'int') -> 'strlist':
    """ Returns topic names for a subscription by joining PubSubSubscriptionTopic with PubSubTopic.
    """
    rows = session.query(PubSubTopic.name).\
        join(PubSubSubscriptionTopic, PubSubTopic.id == PubSubSubscriptionTopic.topic_id).\
        filter(PubSubSubscriptionTopic.subscription_id == subscription_id).\
        all()

    out = [row[0] for row in rows]
    return out

# ################################################################################################################################
