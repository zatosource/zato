# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from http.client import INTERNAL_SERVER_ERROR

# SQLAlchemy
from sqlalchemy import select

# Zato
from common import delete_all_events
from resubmit_context import run_hop_ack_checks, run_request_context_checks, run_run_once_checks
from zato.common.audit_log.api import event_attr_table, event_body_table, event_link_table, event_table, AuditEvent, AuditLog, \
    AuditOutcome, AuditSource
from zato.common.db_env.database import get_database_engine
from zato.common.audit_log.common import event_data, event_dedup_table, AuditBody, AuditClassification
from zato.common.audit_log.dedup import acquire_dedup_key, build_dedup_key, complete_dedup_key, get_in_doubt, \
    release_dedup_key
from zato.common.audit_log.resubmit import bulk_resubmit, find_event_ids, get_resubmit_handler, get_stored_payload, \
    is_event_type_resubmittable, load_event, register_resubmit_handler, require_event_type, resend_hop, \
    source_resubmit_actions, Action_Reprocess, Action_Resend, Resubmit_Label, ResubmitFilter, ResubmitException, \
    Retry_Label, Row_Error, Row_Resubmitted, Row_Would_Resubmit
from zato.common.destination.model import new_send_result
from zato.common.json_internal import dumps, loads
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.engine import Row
    from zato.common.destination.model import HopSendResult
    from zato.common.typing_ import anydict, anylist
    Row = Row
    anydict = anydict
    anylist = anylist
    HopSendResult = HopSendResult

# ################################################################################################################################
# ################################################################################################################################

# The server name all the test events are written under
_server_name = 'test-audit-log-server'

# The connection the per-hop resend checks deliver through
_hop_connection_name = 'audit.test.core.hop'

# The connection the bulk resubmit checks deliver through
_bulk_connection_name = 'audit.test.core.bulk'

# Who asks for the resubmits in this scenario
_actor = 'resubmit.operator'

# ################################################################################################################################
# ################################################################################################################################

def _get_event_row(event_id:'int') -> 'anydict':
    """ Returns one event row as a dict.
    """
    engine = get_database_engine()

    query = select(event_table, event_data)
    query = query.where(event_table.c.id == event_id)

    with engine.connect() as connection:
        result = connection.execute(query)
        row = result.first()

    row = cast_('Row', row)

    out = dict(row._mapping)
    return out

# ################################################################################################################################

def _get_attr_value(event_id:'int', name:'str') -> 'str':
    """ Returns the value of one attribute of one event.
    """
    engine = get_database_engine()

    query = select(event_attr_table.c.value)
    query = query.where(event_attr_table.c.event_id == event_id)
    query = query.where(event_attr_table.c.name == name)

    with engine.connect() as connection:
        result = connection.execute(query)
        row = result.first()

    row = cast_('Row', row)

    out = row[0]
    return out

# ################################################################################################################################

def _get_ledger_actor(dedup_key:'str') -> 'str':
    """ Returns who claimed one dedup key, straight off the ledger.
    """
    engine = get_database_engine()

    query = select(event_dedup_table.c.actor)
    query = query.where(event_dedup_table.c.dedup_key == dedup_key)

    with engine.connect() as connection:
        result = connection.execute(query)
        row = result.first()

    row = cast_('Row', row)

    out = row[0]
    return out

# ################################################################################################################################

def _get_parent_ids(child_event_id:'int') -> 'anylist':
    """ Returns the lineage parents of one child event.
    """
    engine = get_database_engine()

    query = select(event_link_table.c.parent_event_id)
    query = query.where(event_link_table.c.child_event_id == child_event_id)
    query = query.order_by(event_link_table.c.id)

    out:'anylist' = []

    with engine.connect() as connection:
        for row in connection.execute(query):
            out.append(row[0])

    return out

# ################################################################################################################################

def _run_load_event_checks(audit_log:'AuditLog') -> 'None':
    """ Confirms a stored event is read back whole, and that the ways an event
    can be unresubmittable - missing, non-JSON, payloadless - are each reported.
    """
    event_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, 'audit.test.core.load',
        cid='cid-core-load-1', msg_id='msg-core-load-1', outcome=AuditOutcome.OK,
        data=dumps({'payload': 'the-stored-payload'}))
    event_id = cast_('int', event_id)

    event = load_event(event_id)

    assert event.id == event_id
    assert event.cid == 'cid-core-load-1'
    assert event.source == AuditSource.REST_Outgoing
    assert event.event_type == AuditEvent.Request_Sent
    assert event.object_name == 'audit.test.core.load'
    assert event.msg_id == 'msg-core-load-1'
    assert get_stored_payload(event) == 'the-stored-payload'

    # The type gate lets the right type through and names the wrong one ..
    require_event_type(event, AuditEvent.Request_Sent, 'resent per hop')

    try:
        require_event_type(event, AuditEvent.Message_Received, 'reprocessed')
    except ResubmitException as e:
        assert 'reprocessed' in str(e)
        assert AuditEvent.Request_Sent in str(e)
    else:
        raise Exception('A type mismatch was expected to be rejected')

    # .. an event that does not exist cannot be resubmitted ..
    try:
        _ = load_event(event_id + 1_000_000)
    except ResubmitException as e:
        assert 'was not found' in str(e)
    else:
        raise Exception('A missing event was expected to be rejected')

    # .. an event without JSON data cannot be resubmitted ..
    raw_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, 'audit.test.core.load',
        cid='cid-core-load-2', data='this is not JSON')
    raw_id = cast_('int', raw_id)

    try:
        _ = load_event(raw_id)
    except ResubmitException as e:
        assert 'has no JSON data' in str(e)
    else:
        raise Exception('Non-JSON data was expected to be rejected')

    # .. and an event whose data has no payload inside cannot be resubmitted either.
    payloadless_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, 'audit.test.core.load',
        cid='cid-core-load-3', data=dumps({'note': 'a reconciliation-only entry'}))
    payloadless_id = cast_('int', payloadless_id)

    payloadless = load_event(payloadless_id)

    try:
        _ = get_stored_payload(payloadless)
    except ResubmitException as e:
        assert 'has no payload' in str(e)
    else:
        raise Exception('A payloadless event was expected to be rejected')

    # A source that stores the body itself in the data column is read raw - the non-JSON body
    # that was refused above is the payload as it stands ..
    raw = load_event(raw_id, is_raw_payload=True)

    assert raw.id == raw_id
    assert raw.cid == 'cid-core-load-2'
    assert get_stored_payload(raw) == 'this is not JSON'

    # .. a JSON body read raw stays the text it is rather than being parsed ..
    raw_json = load_event(event_id, is_raw_payload=True)

    assert get_stored_payload(raw_json) == dumps({'payload': 'the-stored-payload'})

    # .. and the default path is what it was.
    plain = load_event(event_id)
    assert get_stored_payload(plain) == 'the-stored-payload'

# ################################################################################################################################

def _run_registry_checks() -> 'None':
    """ Confirms the handler registry hands back what a source registered
    and rejects a lookup nothing was registered for.
    """
    def handler() -> 'None':
        pass

    register_resubmit_handler('audit-test-core', Action_Resend, handler)

    assert get_resubmit_handler('audit-test-core', Action_Resend) is handler

    try:
        _ = get_resubmit_handler('audit-test-core', Action_Reprocess)
    except ResubmitException as e:
        assert Action_Reprocess in str(e)
        assert 'audit-test-core' in str(e)
    else:
        raise Exception('An unregistered handler was expected to be rejected')

# ################################################################################################################################

def _run_resubmittable_declaration_checks() -> 'None':
    """ Confirms the shared per-source catalog answers what can be sent again -
    a declared type says yes, an undeclared type of a declared source says no,
    and a source with no catalog at all says no for everything.
    """

    # Every catalog entry names its label and the service that performs it ..
    for actions in source_resubmit_actions.values():
        for action in actions.values():
            assert action['label'] in (Resubmit_Label, Retry_Label)
            assert action['service'].startswith('zato.audit-log.')

    # .. and a quarantined file is retried rather than resubmitted
    file_transfer_actions = source_resubmit_actions[AuditSource.File_Outgoing]
    assert file_transfer_actions[AuditEvent.File_Quarantined]['label'] == Retry_Label

    # A declared type of a declared source can be sent again ..
    assert is_event_type_resubmittable(AuditSource.REST_Outgoing, AuditEvent.Request_Sent) is True
    assert is_event_type_resubmittable(AuditSource.MLLP_Channel, AuditEvent.Message_Received) is True

    # .. an undeclared type of a declared source cannot ..
    assert is_event_type_resubmittable(AuditSource.REST_Outgoing, AuditEvent.Response_Received) is False
    assert is_event_type_resubmittable(AuditSource.MLLP_Channel, AuditEvent.Ack_Sent) is False

    # .. and a source with no catalog cannot send anything again.
    assert is_event_type_resubmittable(AuditSource.SQL_Outgoing, AuditEvent.Response_Received) is False

    # A job run, a service request and a channel request can each be run again ..
    assert is_event_type_resubmittable(AuditSource.Scheduler, AuditEvent.Job_Executed) is True
    assert is_event_type_resubmittable(AuditSource.Service, AuditEvent.Service_Request) is True
    assert is_event_type_resubmittable(AuditSource.REST_Channel, AuditEvent.Request_Received) is True
    assert is_event_type_resubmittable(AuditSource.SOAP_Channel, AuditEvent.Request_Received) is True

    # .. each through the service of its own kind, the two channels sharing one ..
    scheduler_actions = source_resubmit_actions[AuditSource.Scheduler]
    service_actions = source_resubmit_actions[AuditSource.Service]
    rest_channel_actions = source_resubmit_actions[AuditSource.REST_Channel]
    soap_channel_actions = source_resubmit_actions[AuditSource.SOAP_Channel]

    assert scheduler_actions[AuditEvent.Job_Executed]['service'] == 'zato.audit-log.scheduler.reprocess'
    assert service_actions[AuditEvent.Service_Request]['service'] == 'zato.audit-log.service.reprocess'
    assert rest_channel_actions[AuditEvent.Request_Received]['service'] == 'zato.audit-log.http-channel.reprocess'
    assert soap_channel_actions[AuditEvent.Request_Received]['service'] == 'zato.audit-log.http-channel.reprocess'

    # .. while a service's response and a channel's response are not what gets run again.
    assert is_event_type_resubmittable(AuditSource.Service, AuditEvent.Service_Response) is False
    assert is_event_type_resubmittable(AuditSource.REST_Channel, AuditEvent.Response_Sent) is False

# ################################################################################################################################

def _run_hop_resend_checks(audit_log:'AuditLog') -> 'None':
    """ Confirms a per-hop resend delivers the exact stored payload, records the attempt
    as its own event linked to the original, and records a failed attempt too.
    """
    original_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, _hop_connection_name,
        cid='cid-core-hop-orig', msg_id='msg-core-hop-1', outcome=AuditOutcome.Error,
        status='Connection timeout', data=dumps({'payload': 'hop-payload'}))
    original_id = cast_('int', original_id)

    sent:'anylist' = []

    def send(payload:'str') -> 'HopSendResult':
        sent.append(payload)
        out = new_send_result('hop-response', response_text='hop-response')
        return out

    result = resend_hop(load_event(original_id), send, audit_log, 'cid-core-hop-new', _actor)

    # The exact stored payload went out and the target's answer came back ..
    assert sent == ['hop-payload']
    assert result.response == 'hop-response'

    # .. the attempt is its own outgoing event linked to the original ..
    attempt_id = cast_('int', result.event_id)
    row = _get_event_row(attempt_id)

    assert row['event_type'] == AuditEvent.Request_Sent
    assert row['object_name'] == _hop_connection_name
    assert row['cid'] == 'cid-core-hop-new'
    assert row['correl_id'] == 'cid-core-hop-orig'
    assert row['msg_id'] == 'msg-core-hop-1'
    assert row['outcome'] == AuditOutcome.OK
    assert loads(row['data']) == {'payload': 'hop-payload'}

    assert _get_parent_ids(attempt_id) == [original_id]

    # .. and the new event says who asked for the resend.
    assert _get_attr_value(attempt_id, 'actor') == _actor

    # .. what the original carried beyond the payload is carried over too, so the attempt
    # is as repeatable as the original was ..
    detailed_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, _hop_connection_name,
        cid='cid-core-hop-detailed', outcome=AuditOutcome.Error, status='Connection timeout',
        data=dumps({'payload': 'hop-payload', 'destination_name': 'Warehouse', 'method': 'PUT'}))
    detailed_id = cast_('int', detailed_id)

    detailed_result = resend_hop(load_event(detailed_id), send, audit_log, 'cid-core-hop-detailed-new')

    detailed_attempt_id = cast_('int', detailed_result.event_id)
    detailed_row = _get_event_row(detailed_attempt_id)

    assert loads(detailed_row['data']) == {
        'payload': 'hop-payload',
        'destination_name': 'Warehouse',
        'method': 'PUT',
    }

    # .. a request that went out with no body stores the empty string as its payload,
    # and it resends all the same, the empty payload going out again ..
    bodyless_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, _hop_connection_name,
        cid='cid-core-hop-bodyless', outcome=AuditOutcome.Error, status='Connection timeout',
        data=dumps({'payload': '', 'method': 'GET'}))
    bodyless_id = cast_('int', bodyless_id)

    bodyless_sent:'anylist' = []

    def bodyless_send(payload:'str') -> 'HopSendResult':
        bodyless_sent.append(payload)
        out = new_send_result('hop-bodyless-response')
        return out

    bodyless_result = resend_hop(load_event(bodyless_id), bodyless_send, audit_log, 'cid-core-hop-bodyless-new')

    assert bodyless_sent == ['']
    assert bodyless_result.response == 'hop-bodyless-response'

    bodyless_attempt_id = cast_('int', bodyless_result.event_id)
    bodyless_row = _get_event_row(bodyless_attempt_id)

    assert bodyless_row['outcome'] == AuditOutcome.OK
    assert loads(bodyless_row['data']) == {'payload': '', 'method': 'GET'}

    # .. only outgoing events can be resent per hop ..
    inbound_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Message_Received, _hop_connection_name,
        cid='cid-core-hop-inbound', data=dumps({'payload': 'inbound-payload'}))
    inbound_id = cast_('int', inbound_id)

    try:
        _ = resend_hop(load_event(inbound_id), send, audit_log, 'cid-core-hop-rejected')
    except ResubmitException:
        pass
    else:
        raise Exception('An inbound event was expected to be rejected')

    # .. an attempt nothing came back from is recorded as its own error event before
    # the caller learns about it ..
    def failing_send(payload:'str') -> 'HopSendResult':
        raise Exception('The hop target is down')

    try:
        _ = resend_hop(load_event(original_id), failing_send, audit_log, 'cid-core-hop-fail')
    except Exception as e:
        assert str(e) == 'The hop target is down'
    else:
        raise Exception('A failed send was expected to propagate')

    engine = get_database_engine()

    query = select(event_table, event_data)
    query = query.where(event_table.c.cid == 'cid-core-hop-fail')

    with engine.connect() as connection:
        result_rows = connection.execute(query).fetchall()

    assert len(result_rows) == 1

    error_row = dict(result_rows[0]._mapping)
    assert error_row['outcome'] == AuditOutcome.Error
    assert error_row['status'] == 'The hop target is down'
    assert error_row['correl_id'] == 'cid-core-hop-orig'

    # .. and an attempt the destination answered by turning the message down is a failed resend
    # just the same, recorded with the status the destination answered with and with what it said.
    rejected_status = f'HTTP {INTERNAL_SERVER_ERROR} Internal Server Error'
    rejected_body = 'The endpoint refused it'

    def rejecting_send(payload:'str') -> 'HopSendResult':
        out = new_send_result(rejected_body, is_rejected=True, status=rejected_status,
            response_text=rejected_body, classification=AuditClassification.Transient)
        return out

    try:
        _ = resend_hop(load_event(original_id), rejecting_send, audit_log, 'cid-core-hop-rejected-send')
    except ResubmitException as e:
        assert str(e) == rejected_status
    else:
        raise Exception('A rejected send was expected to be reported as a failed resend')

    query = select(event_table, event_data)
    query = query.where(event_table.c.cid == 'cid-core-hop-rejected-send')

    with engine.connect() as connection:
        rejected_rows = connection.execute(query).fetchall()

    assert len(rejected_rows) == 1

    rejected_row = dict(rejected_rows[0]._mapping)
    assert rejected_row['outcome'] == AuditOutcome.Error
    assert rejected_row['status'] == rejected_status
    assert rejected_row['classification'] == AuditClassification.Transient
    assert rejected_row['correl_id'] == 'cid-core-hop-orig'

    # .. with what the destination said kept as the response body of the row.
    body_query = select(event_body_table.c.data)
    body_query = body_query.where(event_body_table.c.event_id == rejected_row['id'])
    body_query = body_query.where(event_body_table.c.kind == AuditBody.Response)

    with engine.connect() as connection:
        body_rows = connection.execute(body_query).fetchall()

    assert len(body_rows) == 1
    assert body_rows[0][0] == rejected_body

# ################################################################################################################################

def _run_dedup_checks() -> 'None':
    """ Confirms the dedup ledger - deterministic keys, atomic single acquisition,
    in-doubt detection of interrupted resubmits, and release making a key acquirable again.
    """
    engine = get_database_engine()

    # The same operation always hashes to the same key, a different one never does ..
    first_key = build_dedup_key(Action_Resend, 123, 'payload-a')

    assert first_key == build_dedup_key(Action_Resend, 123, 'payload-a')
    assert first_key != build_dedup_key(Action_Resend, 123, 'payload-b')
    assert first_key != build_dedup_key(Action_Resend, 124, 'payload-a')
    assert first_key != build_dedup_key(Action_Reprocess, 123, 'payload-a')

    # .. a key is claimed exactly once, and the ledger says by whom ..
    assert acquire_dedup_key(engine, first_key, 'cid-core-dedup-1', Action_Resend, _actor) is True
    assert acquire_dedup_key(engine, first_key, 'cid-core-dedup-2', Action_Resend, _actor) is False

    assert _get_ledger_actor(first_key) == _actor

    # .. a claimed key without an outcome is an interrupted resubmit - in doubt ..
    in_doubt = get_in_doubt(engine)

    assert len(in_doubt) == 1
    assert in_doubt[0]['dedup_key'] == first_key
    assert in_doubt[0]['cid'] == 'cid-core-dedup-1'
    assert in_doubt[0]['action'] == Action_Resend

    # .. recording the outcome takes it out of doubt while keeping it claimed ..
    complete_dedup_key(engine, first_key, AuditOutcome.OK)

    assert get_in_doubt(engine) == []
    assert acquire_dedup_key(engine, first_key, 'cid-core-dedup-3', Action_Resend) is False

    # .. and a released key is acquirable again - what a failed resubmit does.
    second_key = build_dedup_key(Action_Resend, 125, 'payload-c')

    assert acquire_dedup_key(engine, second_key, 'cid-core-dedup-4', Action_Resend) is True

    release_dedup_key(engine, second_key)

    assert acquire_dedup_key(engine, second_key, 'cid-core-dedup-5', Action_Resend) is True

    # Completed so the bulk resubmit checks later in the scenario start with nothing in doubt
    complete_dedup_key(engine, second_key, AuditOutcome.OK)

# ################################################################################################################################

def _run_bulk_resubmit_checks(audit_log:'AuditLog') -> 'None':
    """ Confirms bulk resubmit end to end - server-side filtering in id order, the dry run,
    per-row outcomes with one failure not aborting the rest, the payload transform,
    dedup preventing double-apply, a failed row staying retryable, and the one
    audit event recording the whole operation.
    """
    engine = get_database_engine()

    payloads = ['bulk-one', 'bulk-two-bad', 'bulk-three']
    seeded_ids:'anylist' = []

    for index, payload in enumerate(payloads):
        event_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, _bulk_connection_name,
            cid=f'cid-core-bulk-{index}', outcome=AuditOutcome.Error, status='Connection timeout',
            data=dumps({'payload': payload}))
        seeded_ids.append(event_id)

    resubmit_filter = ResubmitFilter()
    resubmit_filter.source = AuditSource.REST_Outgoing
    resubmit_filter.event_type = AuditEvent.Request_Sent
    resubmit_filter.object_name = _bulk_connection_name
    resubmit_filter.outcome = AuditOutcome.Error

    # The filter matches the seeded events in id order ..
    assert find_event_ids(resubmit_filter) == seeded_ids

    resubmitted:'anylist' = []

    def resubmit_one(event:'anydict', payload:'str') -> 'None':

        # The marker arrives uppercased because the transform ran first
        if 'BAD' in payload:
            raise ValueError('This payload cannot be delivered')

        resubmitted.append(payload)

    # .. a dry run reports every row without sending anything ..
    dry_result = bulk_resubmit(resubmit_filter, resubmit_one, audit_log, 'cid-core-bulk-dry',
        transform=str.upper, dry_run=True)

    assert dry_result.is_dry_run is True
    assert dry_result.total == 3
    assert dry_result.resubmitted_count == 0
    assert dry_result.bulk_event_id is None
    assert resubmitted == []

    for row in dry_result.rows:
        assert row['result'] == Row_Would_Resubmit

    # .. the real run transforms and delivers, and the one failing row does not abort the rest ..
    first_result = bulk_resubmit(resubmit_filter, resubmit_one, audit_log, 'cid-core-bulk-first',
        transform=str.upper, actor=_actor)

    assert first_result.total == 3
    assert first_result.resubmitted_count == 2
    assert first_result.error_count == 1
    assert first_result.duplicate_count == 0
    assert resubmitted == ['BULK-ONE', 'BULK-THREE']

    results_by_id = {row['event_id']: row['result'] for row in first_result.rows}

    assert results_by_id[seeded_ids[0]] == Row_Resubmitted
    assert results_by_id[seeded_ids[1]] == Row_Error
    assert results_by_id[seeded_ids[2]] == Row_Resubmitted

    # .. the whole operation is one audit event with the per-row outcomes inside ..
    first_bulk_event_id = cast_('int', first_result.bulk_event_id)
    bulk_row = _get_event_row(first_bulk_event_id)

    assert bulk_row['event_type'] == AuditEvent.Bulk_Resubmit
    assert bulk_row['outcome'] == AuditOutcome.Error
    assert loads(bulk_row['data']) == {'rows': first_result.rows}

    # .. the bulk event and every ledger row it claimed say who asked for the resubmit ..
    assert _get_attr_value(first_bulk_event_id, 'actor') == _actor

    first_bulk_key = build_dedup_key(Action_Resend, seeded_ids[0], 'BULK-ONE')
    assert _get_ledger_actor(first_bulk_key) == _actor

    # .. rerunning catches the already-applied rows while the failed one stays retryable ..
    def fixed_resubmit_one(event:'anydict', payload:'str') -> 'None':
        resubmitted.append(payload)

    second_result = bulk_resubmit(resubmit_filter, fixed_resubmit_one, audit_log, 'cid-core-bulk-second',
        transform=str.upper)

    assert second_result.resubmitted_count == 1
    assert second_result.duplicate_count == 2
    assert second_result.error_count == 0
    assert resubmitted == ['BULK-ONE', 'BULK-THREE', 'BULK-TWO-BAD']

    second_bulk_event_id = cast_('int', second_result.bulk_event_id)
    bulk_row = _get_event_row(second_bulk_event_id)
    assert bulk_row['outcome'] == AuditOutcome.OK

    # .. a third identical run applies nothing at all ..
    third_result = bulk_resubmit(resubmit_filter, fixed_resubmit_one, audit_log, 'cid-core-bulk-third',
        transform=str.upper)

    assert third_result.resubmitted_count == 0
    assert third_result.duplicate_count == 3
    assert len(resubmitted) == 3

    # .. and nothing is left in doubt - every claimed key recorded its outcome.
    assert get_in_doubt(engine) == []

    # A row that has nothing to send is an error row of its own - the rows after it are reached, the
    # operation is recorded, and the row has no key to leave behind ..
    no_payload_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, _bulk_connection_name,
        cid='cid-core-bulk-no-payload', outcome=AuditOutcome.Error, status='Connection timeout',
        data=dumps({'note': 'recorded without its request'}))

    last_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Request_Sent, _bulk_connection_name,
        cid='cid-core-bulk-last', outcome=AuditOutcome.Error, status='Connection timeout',
        data=dumps({'payload': 'bulk-last'}))

    fourth_result = bulk_resubmit(resubmit_filter, fixed_resubmit_one, audit_log, 'cid-core-bulk-fourth',
        transform=str.upper)

    assert fourth_result.total == 5
    assert fourth_result.resubmitted_count == 1
    assert fourth_result.duplicate_count == 3
    assert fourth_result.error_count == 1
    assert resubmitted == ['BULK-ONE', 'BULK-THREE', 'BULK-TWO-BAD', 'BULK-LAST']

    results_by_id = {row['event_id']: row['result'] for row in fourth_result.rows}

    assert results_by_id[no_payload_id] == Row_Error
    assert results_by_id[last_id] == Row_Resubmitted

    fourth_bulk_event_id = cast_('int', fourth_result.bulk_event_id)
    bulk_row = _get_event_row(fourth_bulk_event_id)
    assert bulk_row['outcome'] == AuditOutcome.Error

    # .. and a dry run reports the same row as the error it would be.
    dry_result = bulk_resubmit(resubmit_filter, fixed_resubmit_one, audit_log, 'cid-core-bulk-dry-no-payload',
        transform=str.upper, dry_run=True)

    results_by_id = {row['event_id']: row['result'] for row in dry_result.rows}

    assert results_by_id[no_payload_id] == Row_Error
    assert results_by_id[last_id] == Row_Would_Resubmit
    assert dry_result.error_count == 1
    assert get_in_doubt(engine) == []

# ################################################################################################################################
# ################################################################################################################################

def run_resubmit_core_scenario() -> 'None':
    """ The shared resubmit core scenario every backend must pass: loading stored events
    back with every rejection path, the per-source declarations of what can be sent again,
    the per-source handler registry, the per-hop resend, what a call the log could not keep
    whole refuses, the acknowledgment a repeated MLLP delivery records, one resubmit per row,
    the dedup ledger and bulk resubmit with dry runs and double-apply prevention.
    """
    delete_all_events()

    audit_log = AuditLog(_server_name)

    _run_load_event_checks(audit_log)
    _run_resubmittable_declaration_checks()
    _run_registry_checks()
    _run_hop_resend_checks(audit_log)
    run_request_context_checks(audit_log)
    run_hop_ack_checks(audit_log)
    run_run_once_checks(audit_log)
    _run_dedup_checks()
    _run_bulk_resubmit_checks(audit_log)

# ################################################################################################################################
# ################################################################################################################################
