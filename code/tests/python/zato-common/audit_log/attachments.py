# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
from datetime import timedelta

# SQLAlchemy
from sqlalchemy import func, select

# Zato
from common import delete_all_events
from zato.common.audit_log.api import event_body_table, AuditBody, AuditEvent, AuditLog, AuditOutcome, AuditSource
from zato.common.db_env.database import get_database_engine
from zato.common.audit_log.attachment import build_attachment, get_attachment, list_attachments, Env_Max_Attachment_Size
from zato.common.audit_log.body import resolve_body
from zato.common.test.direct_sql.seed import seed_audit_events
from zato.common.typing_ import cast_
from zato.common.util.api import utcnow

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import anydict, anylist

    # Dummy assignments to satisfy type checkers
    anydict = anydict
    anylist = anylist

# ################################################################################################################################
# ################################################################################################################################

# The server name all the test events are written under
_server_name = 'test-audit-log-server'

# The connection the test events belong to
_conn_name = 'audit.test.email'

# The two files the round trip travels with
_pdf_name = 'report.pdf'
_pdf_type = 'application/pdf'
_pdf_content = b'%PDF-1.4 test bytes'

_csv_name = 'rows.csv'
_csv_type = 'text/csv'
_csv_content = b'a,b,c\n1,2,3\n'

# The cap the oversized attachment is measured against
_small_cap = 10

# An event this old is past the default retention window
_row_expired_age_days = 40

# The raw content round trip - file names in three scripts, sizes of 0 bytes, 1 byte and 5 MB
_japanese_name = 'せいきゅうしょ_にせんにじゅうろくねん.pdf'
_greek_name    = 'τιμολόγιο_Ιανουάριος.bin'
_polish_name   = 'zażółć_gęślą_jaźń.dat'
_binary_type   = 'application/octet-stream'
_one_byte      = b'\x00'

_byte_values = 256
_five_megabytes_size = 5 * 1024 * 1024

# ################################################################################################################################
# ################################################################################################################################

def _count_attachment_rows(event_id:'int') -> 'int':
    """ How many attachment body rows one event has, straight off the table.
    """
    engine = get_database_engine()

    count_query = select(func.count())
    count_query = count_query.select_from(event_body_table)
    count_query = count_query.where(event_body_table.c.event_id == event_id)
    count_query = count_query.where(event_body_table.c.kind == AuditBody.Attachment)

    with engine.connect() as connection:
        result = connection.execute(count_query)
        count = result.scalar()

    out = cast_('int', count)
    return out

# ################################################################################################################################

def run_attachment_scenario() -> 'None':
    """ The attachment envelope scenario every backend must pass: the round trip of several
    attachments, the size cap, the resolve_body exclusion and retention deleting attachment
    rows together with their events.
    """
    delete_all_events()

    engine = get_database_engine()
    audit_log = AuditLog(_server_name)

    # An event carrying a message body and two attachments ..
    envelopes = [
        build_attachment(_pdf_name, _pdf_type, _pdf_content),
        build_attachment(_csv_name, _csv_type, _csv_content),
    ]

    event_id = audit_log.insert(AuditSource.Email_SMTP, AuditEvent.Message_Sent, _conn_name,
        cid='cid-attachment-1', outcome=AuditOutcome.OK, data='{"subject": "Attachment test"}',
        bodies={AuditBody.Request: 'the message body'}, attachments=envelopes)
    event_id = cast_('int', event_id)

    # .. the metadata list contains each file's name, type, size and kept-flag, and never the bytes ..
    items = list_attachments(engine, event_id)

    assert len(items) == 2

    assert items[0]['filename'] == _pdf_name
    assert items[0]['content_type'] == _pdf_type
    assert items[0]['size'] == len(_pdf_content)
    assert items[0]['is_content_kept'] is True
    assert 'content' not in items[0]

    assert items[1]['filename'] == _csv_name

    # .. the bytes come back decoded through the body-row id the metadata names ..
    pdf_attachment = get_attachment(engine, items[0]['id'])
    pdf_attachment = cast_('anydict', pdf_attachment)
    assert pdf_attachment['content'] == _pdf_content

    csv_attachment = get_attachment(engine, items[1]['id'])
    csv_attachment = cast_('anydict', csv_attachment)
    assert csv_attachment['content'] == _csv_content

    # .. an id nothing was stored under answers with nothing ..
    assert get_attachment(engine, 987654321) is None

    # .. and a body row of another kind is no attachment either.
    body_row_query = select(event_body_table.c.id)
    body_row_query = body_row_query.where(event_body_table.c.event_id == event_id)
    body_row_query = body_row_query.where(event_body_table.c.kind == AuditBody.Request)

    with engine.connect() as connection:
        body_row_id = connection.execute(body_row_query).scalar()

    body_row_id = cast_('int', body_row_id)
    assert get_attachment(engine, body_row_id) is None

    # The event still resolves its message body for an empty kind - the attachment rows,
    # newer than the body row, must not shadow it
    resolved = resolve_body(engine, AuditSource.Email_SMTP, event_id)
    assert resolved == 'the message body'

    # An attachment over the cap keeps its metadata and loses its bytes
    os.environ[Env_Max_Attachment_Size] = f'{_small_cap}'

    try:
        oversized = build_attachment(_pdf_name, _pdf_type, _pdf_content)
    finally:
        del os.environ[Env_Max_Attachment_Size]

    assert oversized['size'] == len(_pdf_content)
    assert oversized['is_content_kept'] is False
    assert oversized['content'] == b''

    oversized_event_id = audit_log.insert(AuditSource.Email_SMTP, AuditEvent.Message_Sent, _conn_name,
        cid='cid-attachment-2', outcome=AuditOutcome.OK, attachments=[oversized])
    oversized_event_id = cast_('int', oversized_event_id)

    oversized_items = list_attachments(engine, oversized_event_id)

    assert len(oversized_items) == 1
    assert oversized_items[0]['is_content_kept'] is False

    oversized_attachment = get_attachment(engine, oversized_items[0]['id'])
    oversized_attachment = cast_('anydict', oversized_attachment)
    assert oversized_attachment['content'] == b''

    # An event past the retention window takes its attachment rows with it ..
    expired_event = audit_log.new_pending_event(AuditSource.Email_SMTP, AuditEvent.Message_Sent, _conn_name,
        cid='cid-attachment-3', outcome=AuditOutcome.OK,
        attachments=[build_attachment(_csv_name, _csv_type, _csv_content)])

    expired_event.values['event_time'] = utcnow() - timedelta(days=_row_expired_age_days)

    expired_event_id = seed_audit_events(engine, [expired_event])[0]

    assert _count_attachment_rows(expired_event_id) == 1

    audit_log._run_retention(utcnow())

    assert _count_attachment_rows(expired_event_id) == 0

    # .. while the event within the window keeps its own.
    assert _count_attachment_rows(event_id) == 2

    run_raw_content_scenario()

# ################################################################################################################################

def _five_megabytes() -> 'bytes':
    """ Five megabytes holding every byte value, so no value is lost or altered on the way.
    """
    values = range(_byte_values)
    pattern = bytes(values)
    repetitions = _five_megabytes_size // _byte_values

    out = pattern * repetitions
    return out

# ################################################################################################################################

def run_raw_content_scenario() -> 'None':
    """ Attachments of 0 bytes, 1 byte and 5 MB, with file names in Japanese, Greek and Polish,
    come back byte for byte, and the stored column contains the raw bytes rather than an encoding of them.
    """
    engine = get_database_engine()
    audit_log = AuditLog(_server_name)

    large_content = _five_megabytes()
    large_cap = len(large_content)

    expected = [
        (_japanese_name, b''),
        (_greek_name, _one_byte),
        (_polish_name, large_content),
    ]

    envelopes:'anylist' = []

    for filename, content in expected:
        envelope = build_attachment(filename, _binary_type, content, max_size=large_cap)
        envelopes.append(envelope)

    event_id = audit_log.insert(AuditSource.Email_SMTP, AuditEvent.Message_Sent, _conn_name,
        cid='cid-attachment-raw', outcome=AuditOutcome.OK, attachments=envelopes)
    event_id = cast_('int', event_id)

    items = list_attachments(engine, event_id)

    assert len(items) == len(expected)

    for item, (filename, content) in zip(items, expected):

        # The metadata keeps the name exactly as given ..
        assert item['filename'] == filename
        assert item['size'] == len(content)
        assert item['is_content_kept'] is True

        # .. the bytes read back are the bytes written ..
        attachment = get_attachment(engine, item['id'])
        attachment = cast_('anydict', attachment)
        assert attachment['content'] == content

        # .. and the column itself stores them as they are.
        content_query = select(event_body_table.c.content)
        content_query = content_query.where(event_body_table.c.id == item['id'])

        with engine.connect() as connection:
            stored = connection.execute(content_query).scalar()

        stored = cast_('bytes', stored)
        assert bytes(stored) == content

# ################################################################################################################################
# ################################################################################################################################
