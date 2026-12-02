# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import contextmanager
from datetime import datetime, timezone

# SQLAlchemy
from sqlalchemy import func, select

# Zato
from live_sql.asserts import assert_postgresql_connection_encrypted as assert_postgresql_engine_encrypted
from live_sql.env import database_env
from zato.common.audit_log.api import event_attr_table, event_body_table, event_link_table, event_table, AuditEvent, AuditLog, \
    AuditOutcome, AuditSource
from zato.common.db_env.database import get_database_engine
from zato.common.audit_log.common import event_data, event_dedup_table, event_payload_table
from zato.common.audit_log.search import build_search_conditions
from zato.common.test.direct_sql.reset import reset_table_rows
from zato.common.test.direct_sql.seed import seed_event_row
from zato.common.typing_ import cast_
from zato.common.util.api import utcnow

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from zato.common.typing_ import anylist, stranydict

    envgen = Iterator[None]

# ################################################################################################################################
# ################################################################################################################################

# The server name all the test events are written under
_server_name = 'test-audit-log-server'

# The channel most of the test events belong to
_channel_name = 'audit.test.channel'

# A second channel proving that filtering by object works
_other_channel_name = 'audit.test.other-channel'

# An event time old enough for retention to always delete it
_expired_event_time = datetime(2020, 1, 1, tzinfo=timezone.utc)

# ################################################################################################################################
# ################################################################################################################################

@contextmanager
def audit_log_env(details:'stranydict') -> 'envgen':
    """ Points the Zato_Database_* variables at one backend for the duration of a test.
    """
    with database_env(details):
        yield

# ################################################################################################################################

def delete_all_events() -> 'None':
    """ Starts a scenario from empty tables because containers can be reused between test runs.
    """
    engine = get_database_engine()
    reset_table_rows(engine, [event_attr_table, event_body_table, event_link_table, event_dedup_table, event_table,
        event_payload_table])

# ################################################################################################################################

def _count_events(source:'str', object_name:'str', query:'str'='') -> 'int':
    """ Runs the same count query the web-admin poll view runs.
    """
    engine = get_database_engine()

    where_conditions = build_search_conditions([source], [object_name], query=query)

    count_query = select(func.count())
    count_query = count_query.select_from(event_table)
    count_query = count_query.where(*where_conditions)

    with engine.connect() as connection:
        count_result = connection.execute(count_query)
        count = count_result.scalar()

    out = cast_('int', count)
    return out

# ################################################################################################################################

def _get_page(source:'str', object_name:'str', page:'int', page_size:'int') -> 'anylist':
    """ Runs the same pagination query the web-admin poll view runs.
    """
    engine = get_database_engine()

    offset = (page - 1) * page_size

    page_query = select(event_table.c.id, event_table.c.cid, event_data)
    page_query = page_query.where(event_table.c.source == source, event_table.c.object_name == object_name)
    page_query = page_query.order_by(event_table.c.id.desc())
    page_query = page_query.limit(page_size)
    page_query = page_query.offset(offset)

    out:'anylist' = []

    with engine.connect() as connection:
        for row in connection.execute(page_query):
            out.append(tuple(row))

    return out

# ################################################################################################################################

def run_audit_log_scenario() -> 'None':
    """ The complete audit log scenario every backend must pass:
    schema creation, inserts, counting, pagination, free-text search with escaping,
    retention and attaching a second writer to an existing schema.
    """

    # Start from empty tables because containers can be reused between test runs ..
    engine = get_database_engine()
    delete_all_events()

    # .. the schema was created and the writer connects ..
    audit_log = AuditLog(_server_name)

    # .. write a few events for the main test channel ..
    audit_log.insert(AuditSource.REST_Channel, AuditEvent.Request_Received, _channel_name,
        cid='cid-1', endpoint='/billing/invoices', size=120, outcome=AuditOutcome.OK,
        data='{"invoice_id": "INV-2026-001", "progress": "100% complete"}')

    audit_log.insert(AuditSource.REST_Channel, AuditEvent.Response_Sent, _channel_name,
        cid='cid-1', endpoint='/billing/invoices', size=64, outcome=AuditOutcome.OK,
        data='{"status": "accepted", "item_name": "value_a"}')

    audit_log.insert(AuditSource.REST_Channel, AuditEvent.Request_Received, _channel_name,
        cid='cid-2', endpoint='/billing/invoices', size=98, outcome=AuditOutcome.Error,
        data='{"invoice_id": "INV-2026-002", "progress": "100 percent complete", "item_name": "valuexa"}')

    # .. one event for another channel to prove filtering works ..
    audit_log.insert(AuditSource.REST_Channel, AuditEvent.Request_Received, _other_channel_name,
        cid='cid-3', endpoint='/crm/customers', size=42, outcome=AuditOutcome.OK,
        data='{"customer_id": "CUST-77"}')

    # .. counting is per source and object ..
    assert _count_events(AuditSource.REST_Channel, _channel_name) == 3
    assert _count_events(AuditSource.REST_Channel, _other_channel_name) == 1

    # .. pagination returns the newest events first ..
    first_page = _get_page(AuditSource.REST_Channel, _channel_name, 1, 2)
    second_page = _get_page(AuditSource.REST_Channel, _channel_name, 2, 2)

    assert len(first_page) == 2
    assert len(second_page) == 1

    first_page_ids:'anylist' = []

    for row in first_page:
        first_page_ids.append(row[0])

    second_page_row = second_page[0]

    assert first_page_ids[0] > first_page_ids[1]
    assert first_page_ids[1] > second_page_row[0]

    # .. the newest event on the first page is the last one written ..
    newest_row = first_page[0]
    assert newest_row[1] == 'cid-2'

    # .. free-text search matches the words of a query, so a percent sign is not part of the number before it ..
    assert _count_events(AuditSource.REST_Channel, _channel_name, '100%') == 2

    # .. each word of a query is a prefix, so value_a matches value_a and valuexa alike ..
    assert _count_events(AuditSource.REST_Channel, _channel_name, 'value_a') == 2

    # .. and every word of a query must be found, which tells one invoice from another ..
    assert _count_events(AuditSource.REST_Channel, _channel_name, 'INV-2026-002') == 1

    # .. retention deletes events older than the window and keeps the recent ones ..
    expired_row = dict(
        cid='cid-expired',
        source=AuditSource.REST_Channel,
        event_type=AuditEvent.Request_Received,
        object_name=_channel_name,
        msg_id='',
        correl_id='',
        ext_client_id='',
        event_time=_expired_event_time,
        server_name=_server_name,
        endpoint='/billing/invoices',
        sub_key='',
        size=10,
        priority=0,
        outcome=AuditOutcome.OK,
        data='{"note": "this event is old enough to be deleted by retention"}',
    )

    _ = seed_event_row(engine, expired_row)

    assert _count_events(AuditSource.REST_Channel, _channel_name) == 4

    now = utcnow()
    audit_log._run_retention(now)

    assert _count_events(AuditSource.REST_Channel, _channel_name) == 3

    # .. and a second writer attaches to the existing schema without any errors.
    other_audit_log = AuditLog(_server_name)
    other_audit_log.insert(AuditSource.Email_IMAP, AuditEvent.Message_Received, 'audit.test.imap',
        cid='cid-4', endpoint='INBOX', msg_id='message-id-1', size=2048, outcome=AuditOutcome.OK,
        data='Subject: Monthly report')

    assert _count_events(AuditSource.Email_IMAP, 'audit.test.imap') == 1

# ################################################################################################################################

def assert_postgresql_connection_encrypted() -> 'None':
    """ Confirms the current PostgreSQL session really is encrypted.
    """
    engine = get_database_engine()
    assert_postgresql_engine_encrypted(engine)

# ################################################################################################################################
# ################################################################################################################################
