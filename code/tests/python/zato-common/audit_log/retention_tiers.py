# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
from datetime import timedelta
from json import loads
from shutil import rmtree
from tempfile import mkdtemp

# SQLAlchemy
from sqlalchemy import func, select

# Zato
from common import delete_all_events
from zato.common.audit_log.api import event_attr_table, event_body_table, event_link_table, event_table, get_source_env_suffix, \
    register_prunability, AuditEvent, AuditLink, AuditLog, AuditOutcome, AuditSource, Env_Retention_Days_Prefix
from zato.common.audit_log.common import event_data
from zato.common.db_env.database import get_database_engine
from zato.common.audit_log import retention
from zato.common.audit_log.query import outstanding_conditions
from zato.common.audit_log.retention import Env_Archive_Dir, Env_Content_Retention_Days
from zato.common.test.direct_sql.seed import seed_audit_events
from zato.common.typing_ import cast_
from zato.common.util.api import utcnow

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.engine import Engine
    from zato.common.typing_ import any_, anydict, anydictnone, anylist, intlist, strdictnone
    anylist = anylist

    # Dummy assignments to satisfy type checkers
    any_ = any_
    anydict = anydict
    anydictnone = anydictnone
    Engine = Engine
    intlist = intlist
    strdictnone = strdictnone

# ################################################################################################################################
# ################################################################################################################################

# The server name all the test events are written under
_server_name = 'test-audit-log-server'

# The channel the retention test events belong to
_channel_name = 'audit.test.retention'

# A source whose registered predicate protects all its content regardless of age
_protected_source = 'audit-test-protected'

# How many days of message content the scenario keeps
_content_retention_days = 7

# Old enough for content pruning but too recent for row deletion
_content_expired_age_days = 12

# Old enough for row deletion
_row_expired_age_days = 45

# How many days of rows the scenario keeps for the source it deletes rows of - said explicitly,
# so that the scenario does not depend on what the defaults happen to be.
_source_retention_days = 30

# The environment variable holding the above
_env_source_retention_days = f'{Env_Retention_Days_Prefix}{get_source_env_suffix(AuditSource.MLLP_Channel)}'

# The MLLP outgoing connection whose exchanges the chunk order scenario writes, and how many of them
_mllp_connection = 'audit.test.retention.mllp'
_mllp_pair_count = 6

# How many rows one chunk of the row tier takes in that scenario - fewer than the pairs, so the run has several
_chunk_size = 4

# The kinds of the archive lines that hold attribute rows and lineage link rows
_archive_kind_attr = 'attr'
_archive_kind_link = 'link'

# ################################################################################################################################
# ################################################################################################################################

def _insert_event_at(
    audit_log:'AuditLog',
    age_days:'int',
    *,
    source:'str' = AuditSource.MLLP_Channel,
    outcome:'str' = AuditOutcome.OK,
    data:'str' = '',
    attrs:'strdictnone' = None,
    bodies:'strdictnone' = None,
    ) -> 'int':
    """ Seeds one event that is the given number of days old - retention only ever looks at the event time.
    """
    pending = audit_log.new_pending_event(source, AuditEvent.Interchange_Received, _channel_name,
        cid=f'cid-retention-{age_days}-{outcome}', outcome=outcome, data=data, attrs=attrs, bodies=bodies)

    pending.values['event_time'] = utcnow() - timedelta(days=age_days)

    out = seed_audit_events(get_database_engine(), [pending])[0]
    return out

# ################################################################################################################################

def _get_event_row(event_id:'int') -> 'anydictnone':
    """ Returns one event row as a dict, or None if it no longer exists.
    """
    engine = get_database_engine()

    query = select(event_table, event_data)
    query = query.where(event_table.c.id == event_id)

    with engine.connect() as connection:
        result = connection.execute(query)
        row = result.first()

    if row:
        out = dict(row._mapping)
    else:
        out = None

    return out

# ################################################################################################################################

def _count_rows(table:'any_', event_id_column:'any_', event_id:'int') -> 'int':
    """ Counts the rows of one companion table that reference one event.
    """
    engine = get_database_engine()

    query = select(func.count())
    query = query.select_from(table)
    query = query.where(event_id_column == event_id)

    with engine.connect() as connection:
        result = connection.execute(query)
        count = result.scalar()

    out = cast_('int', count)
    return out

# ################################################################################################################################

def _count_outstanding(source:'str') -> 'int':
    """ Counts the open exchanges of one source the way the outstanding filter of the page does.
    """
    engine = get_database_engine()

    conditions = outstanding_conditions(source)

    query = select(func.count())
    query = query.select_from(event_table)
    query = query.where(event_table.c.source == source)

    for condition in conditions:
        query = query.where(condition)

    with engine.connect() as connection:
        result = connection.execute(query)
        count = result.scalar()

    out = cast_('int', count)
    return out

# ################################################################################################################################

def _never_prune(row:'anydict') -> 'bool':
    """ The predicate of a source that never allows its content to be pruned.
    """
    return False

# ################################################################################################################################
# ################################################################################################################################

def run_retention_tiers_scenario() -> 'None':
    """ The tiered-retention scenario every backend must pass: content pruning ahead
    of row deletion, per-source prunability predicates protecting what must not be pruned,
    companion rows deleted together with their events, and archive files written before anything is lost.
    """
    delete_all_events()

    audit_log = AuditLog(_server_name)

    # Everything retention prunes or deletes is archived into this directory first
    archive_dir = mkdtemp(prefix='zato-audit-log-archive-')

    os.environ[Env_Content_Retention_Days] = f'{_content_retention_days}'
    os.environ[_env_source_retention_days] = f'{_source_retention_days}'
    os.environ[Env_Archive_Dir] = archive_dir

    try:

        # A successful event past the content cutoff - its payload goes, its row stays ..
        prunable_id = _insert_event_at(audit_log, _content_expired_age_days,
            data='the payload retention prunes',
            attrs={'msg_type': 'ADT^A01'},
            bodies={'request': 'the body retention prunes'})

        # .. a failure of the same age - the default predicate protects it ..
        failed_id = _insert_event_at(audit_log, _content_expired_age_days,
            outcome=AuditOutcome.Error, data='the payload an operator still needs')

        # .. an event of a source whose own predicate protects everything ..
        register_prunability(_protected_source, _never_prune)

        protected_id = _insert_event_at(audit_log, _content_expired_age_days,
            source=_protected_source, data='the payload the predicate protects')

        # .. an event past the row cutoff, with companions that must disappear with it ..
        expired_id = _insert_event_at(audit_log, _row_expired_age_days,
            data='the payload of a row past the retention window',
            attrs={'msg_type': 'ADT^A08'},
            bodies={'request': 'the body of a row past the retention window'})

        # .. a recent event linked to the expired one - the link goes when its parent does ..
        recent_id = _insert_event_at(audit_log, 0, data='a recent payload retention never touches')
        audit_log.add_links(recent_id, [expired_id], AuditLink.Resubmit_Of)

        # .. run retention the same way periodic inserts do ..
        now = utcnow()
        audit_log._run_retention(now)

        # .. the prunable event kept its row, attributes and outcome but lost its content ..
        row = _get_event_row(prunable_id)
        assert row is not None
        assert row['data'] == ''
        assert row['outcome'] == AuditOutcome.OK
        assert _count_rows(event_attr_table, event_attr_table.c.event_id, prunable_id) == 1
        assert _count_rows(event_body_table, event_body_table.c.event_id, prunable_id) == 0

        # .. the failure kept everything ..
        row = _get_event_row(failed_id)
        assert row is not None
        assert row['data'] == 'the payload an operator still needs'

        # .. so did the source with its own predicate ..
        row = _get_event_row(protected_id)
        assert row is not None
        assert row['data'] == 'the payload the predicate protects'

        # .. the expired event is gone along with its attributes, bodies and links ..
        assert _get_event_row(expired_id) is None
        assert _count_rows(event_attr_table, event_attr_table.c.event_id, expired_id) == 0
        assert _count_rows(event_body_table, event_body_table.c.event_id, expired_id) == 0
        assert _count_rows(event_link_table, event_link_table.c.parent_event_id, expired_id) == 0

        # .. the recent event was never touched ..
        row = _get_event_row(recent_id)
        assert row is not None
        assert row['data'] == 'a recent payload retention never touches'

        # .. everything that was pruned or deleted went to the archive first ..
        archive_files = os.listdir(archive_dir)
        assert len(archive_files) == 1, archive_files

        archive_path = os.path.join(archive_dir, archive_files[0])

        with open(archive_path, encoding='utf-8') as archive_file:
            archive_content = archive_file.read()

        assert 'the payload retention prunes' in archive_content
        assert 'the body retention prunes' in archive_content
        assert 'the payload of a row past the retention window' in archive_content
        assert 'the body of a row past the retention window' in archive_content
        assert 'a recent payload retention never touches' not in archive_content

        # .. including the attributes and the lineage links of the deleted event, while the attributes
        # of the event whose content was pruned stay in the database and out of the archive.
        attr_entries:'anylist' = []
        link_entries:'anylist' = []

        for line in archive_content.splitlines():
            entry = loads(line)

            if entry['kind'] == _archive_kind_attr:
                attr_entries.append(entry)

            elif entry['kind'] == _archive_kind_link:
                link_entries.append(entry)

        assert len(attr_entries) == 1, attr_entries
        assert len(link_entries) == 1, link_entries

        attr_entry = attr_entries[0]
        assert attr_entry['event_id'] == expired_id
        assert attr_entry['value'] == 'ADT^A08'

        link_entry = link_entries[0]
        assert link_entry['parent_event_id'] == expired_id
        assert link_entry['child_event_id'] == recent_id
        assert link_entry['link_type'] == AuditLink.Resubmit_Of

    finally:
        _ = os.environ.pop(Env_Content_Retention_Days, None)
        _ = os.environ.pop(_env_source_retention_days, None)
        _ = os.environ.pop(Env_Archive_Dir, None)
        rmtree(archive_dir, ignore_errors=True)

    _run_chunk_order_checks(audit_log)

# ################################################################################################################################

def _run_chunk_order_checks(audit_log:'AuditLog') -> 'None':
    """ Confirms the row tier deletes expired events oldest first, chunk by chunk, so between two chunks
    no message reads as outstanding because the acknowledgment that closed it left ahead of it.
    """
    delete_all_events()

    # Every exchange is older than the retention window
    event_time = utcnow() - timedelta(days=_row_expired_age_days)
    batch:'anylist' = []

    for index in range(_mllp_pair_count):
        msg_id = f'MSG{index:05d}'
        cid = f'cid-retention-mllp-{index}'

        for event_type in (AuditEvent.Message_Sent, AuditEvent.Ack_Received):
            pending = audit_log.new_pending_event(AuditSource.MLLP_Outgoing, event_type, _mllp_connection,
                cid=cid, msg_id=msg_id, outcome=AuditOutcome.OK)
            pending.values['event_time'] = event_time
            batch.append(pending)

    engine = get_database_engine()
    _ = seed_audit_events(engine, batch)

    assert _count_outstanding(AuditSource.MLLP_Outgoing) == 0

    # Each chunk is observed as it goes - the deletion itself is the real one
    outstanding_between_chunks = []
    delete_events = retention._delete_events
    chunk_size = retention._chunk_size

    def observing_delete_events(engine:'Engine', ids:'intlist') -> 'None':
        delete_events(engine, ids)
        outstanding_between_chunks.append(_count_outstanding(AuditSource.MLLP_Outgoing))

    patched_retention = cast_('any_', retention)
    patched_retention._delete_events = observing_delete_events
    patched_retention._chunk_size = _chunk_size

    try:
        now = utcnow()
        audit_log._run_retention(now)
    finally:
        retention._delete_events = delete_events
        retention._chunk_size = chunk_size

    # Several chunks ran, and after none of them did a message stand without its acknowledgment
    assert len(outstanding_between_chunks) > 1, outstanding_between_chunks
    assert outstanding_between_chunks == [0] * len(outstanding_between_chunks), outstanding_between_chunks

# ################################################################################################################################
# ################################################################################################################################
