# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from csv import DictReader
from dataclasses import dataclass
from io import StringIO
from time import monotonic
from traceback import format_exc

# Zato
from zato.common.api import FileTransfer, Workflow_Handler
from zato.common.audit_log.common import AuditEvent, AuditOutcome
from zato.common.audit_log.file_transfer import record_schedule_event
from zato.common.audit_log.file_transfer_run import build_ledger_record, days_ago, Decision_Failed, Decision_Picked_Up, \
    Decision_Quarantined, Decision_Skipped, find_seen_before, load_attempt_memory, Phase_Acking, \
    Phase_Checking_Directory, Phase_Delivering, Phase_Listing, Phase_Reading, Phase_Waiting, \
    Retry_Memory_Days, Seen_Before_Window_Days, Skip_Claim_Unconfirmed, Skip_Claimed_Elsewhere, Skip_Not_A_File
from zato.common.exception import JobRunFailed
from zato.common.file_transfer.api import FileRejected, OutcomeUnknown
from zato.common.model.file_transfer_ import FileTransferItem
from zato.common.util.api import new_cid_server, utcnow
from zato.common.util.file_transfer_scheduler import apply_schedule_defaults, get_schedule_service_name
from zato.common.util.workflow_handler import get_business_key
from zato.server.service.internal.outgoing.file_transfer.ack import ack_one_file, elapsed_ms, move_out_of_the_way, \
    note_failed_ack, record_acked, resolve_subdirectory, retry_failed_acks
from zato.server.service.internal.outgoing.file_transfer.candidates import get_candidates, get_file_name, \
    keep_entries_past_backoff, keep_stable_entries
from zato.server.service.internal.outgoing.file_transfer.run import add_delivered_today, close_interrupted_runs, \
    close_run, close_run_list_failed, close_run_no_directory, error_summary, get_scheduler_context, note_exchanges, \
    note_listing, open_run

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.audit_log.api import AuditLog
    from zato.common.typing_ import any_, anylist, stranydict
    from zato.server.service import Service
    from zato.server.service.internal.outgoing.file_transfer.candidates import Selection
    from zato.server.service.internal.outgoing.file_transfer.run import RunContext

# ################################################################################################################################
# ################################################################################################################################

_scheduler = FileTransfer.Scheduler

# The statuses one file's handling ends with.
_status_processed   = 'processed'
_status_failed      = 'failed'
_status_skipped     = 'skipped'
_status_quarantined = 'quarantined'

# The ledger decision of each file status.
_decision_for_status = {
    _status_processed:   Decision_Picked_Up,
    _status_failed:      Decision_Failed,
    _status_skipped:     Decision_Skipped,
    _status_quarantined: Decision_Quarantined,
}

# The error of a claim lost to another consumer.
_claim_lost_error = 'Already claimed by another consumer'

# The error of a claim that the remote end may have performed without confirming it.
_claim_unconfirmed_error = 'Claim not confirmed by the remote end'

# The claims that the remote end may have performed without confirming them, and the claims that could not be released,
# keyed by connection and schedule, each one mapping the claim path of a file to its original path.
# The next run of the schedule renames each such file back.
_claims_to_release:'stranydict' = {}

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class FileResult:
    """ The result of one file's handling.
    """
    status:        str = ''
    reason:        str = ''
    file_cid:      str = ''
    attempt:       int = 0
    error:         str = ''
    is_acked:      bool = False
    is_ack_failed: bool = False

    # The file stays under a claim name that a run interrupted from now on must not release,
    # because another consumer has the claim or because the file was delivered without an ack
    is_claim_held: bool = False

# ################################################################################################################################
# ################################################################################################################################

def _note_claim_to_release(conn_name:'str', schedule_name:'str', claim_path:'str', full_path:'str') -> 'None':
    """ Remembers a claimed file that the next run of the schedule renames back to its original name.
    """
    claims_key = f'{conn_name}.{schedule_name}'
    claims = _claims_to_release.setdefault(claims_key, {})
    claims[claim_path] = full_path

# ################################################################################################################################

def _release_pending_claims(service:'Service', conn:'any_', conn_name:'str', schedule_name:'str') -> 'None':
    """ Renames back each file that an earlier run of the schedule claimed without a confirmation from the remote end,
    or could not release, so that the run picks it up again.
    """
    claims_key = f'{conn_name}.{schedule_name}'

    if claims_key not in _claims_to_release:
        return

    claims = _claims_to_release[claims_key]

    for claim_path, full_path in list(claims.items()):

        # A file that is not under its claim name was not claimed, and a file under its original name is never replaced ..
        try:
            is_claimed = conn.exists(claim_path)
            is_original_taken = conn.exists(full_path)

            if is_claimed and not is_original_taken:
                _ = conn.move(claim_path, full_path)
                service.logger.info('Released the pending claim `%s` -> `%s`', claim_path, full_path)
            else:
                service.logger.info('Dropped the pending claim `%s` -> `%s`, claim exists:%s, original exists:%s',
                    claim_path, full_path, is_claimed, is_original_taken)

        # .. and a remote end that is still unreachable leaves the claim to the next run.
        except Exception:
            service.logger.info('Could not release the pending claim on `%s` in `%s`, it is released in the next run -> %s',
                claim_path, conn_name, error_summary(format_exc()))
            continue

        del claims[claim_path]

# ################################################################################################################################

def _release_claim(
    service:'Service',
    conn:'any_',
    conn_name:'str',
    schedule_name:'str',
    full_path:'str',
    current_path:'str',
    failure:'stranydict',
    ) -> 'None':
    """ Renames a claimed file back to its original name and records the outcome in the failure data.
    A claim that cannot be released is released by the next run of the schedule.
    """
    if current_path == full_path:
        return

    try:
        _ = conn.move(current_path, full_path)
    except Exception:
        release_error = error_summary(format_exc())
        service.logger.info('Could not release the claim on `%s` in `%s`, it is released in the next run -> %s',
            current_path, conn_name, release_error)
        _note_claim_to_release(conn_name, schedule_name, current_path, full_path)
        failure['claim_released'] = False
        failure['release_error'] = release_error
    else:
        service.logger.info('Released the claim `%s` -> `%s`', current_path, full_path)
        failure['claim_released'] = True

# ################################################################################################################################

def _quarantine_one_file(
    service:'Service',
    conn:'any_',
    run:'RunContext',
    schedule:'stranydict',
    directory:'str',
    file_name:'str',
    current_path:'str',
    failure:'stranydict',
    ) -> 'str':
    """ Moves a file to the quarantine directory and returns its new path, empty if the move failed.
    """
    quarantine_directory = resolve_subdirectory(directory, schedule['quarantine_directory'])

    try:
        out = move_out_of_the_way(conn, run, quarantine_directory, file_name, current_path)
    except Exception:
        quarantine_error = format_exc()
        failure['quarantine_error'] = error_summary(quarantine_error)
        service.logger.warning('Could not quarantine `%s` in `%s` of `%s` -> %s', current_path, quarantine_directory,
            run.conn_name, failure['quarantine_error'])
        out = ''
    else:
        service.logger.info('Quarantined `%s` as `%s`', current_path, out)

    return out

# ################################################################################################################################

def _workflow_inputs(schedule:'stranydict', item:'FileTransferItem') -> 'anylist':
    """ Returns the input of each instance that a file starts, with the number that follows the key of the file
    in the key of the instance, or an empty number for an instance started for the whole file.
    """
    out:'anylist' = []
    file_data = item.to_dict()
    unit = schedule[Workflow_Handler.Key_Unit]

    # The whole file is the input of one instance ..
    if unit == Workflow_Handler.Unit_File:
        out.append(('', file_data))

    # .. or each line or each CSV row is the input of an instance of its own, with the file without its data.
    else:
        text = file_data.pop('data')

        if unit == Workflow_Handler.Unit_Line:
            for line_number, line in enumerate(text.splitlines(), 1):
                if line:
                    line_input = {
                        Workflow_Handler.Input_Line_Key: line,
                        Workflow_Handler.Input_Line_Number_Key: line_number,
                        Workflow_Handler.Input_File_Key: file_data,
                    }
                    out.append((str(line_number), line_input))

        # .. a CSV row has its columns by the names that the header of the file gives them ..
        elif unit == Workflow_Handler.Unit_CSV_Row:
            reader = DictReader(StringIO(text))
            for row_number, row in enumerate(reader, 1):
                row_input = dict(row)
                row_input[Workflow_Handler.Input_Row_Number_Key] = row_number
                row_input[Workflow_Handler.Input_File_Key] = file_data
                out.append((str(row_number), row_input))

        # .. and no other unit exists.
        else:
            raise Exception(f'Unknown unit `{unit}` of schedule `{schedule["name"]}`')

    return out

# ################################################################################################################################

def _workflow_requests(workflow_name:'str', schedule:'stranydict', item:'FileTransferItem') -> 'anylist':
    """ Returns the requests that start a workflow with one file, one per file, line or CSV row, each under
    the business key of its input or else under the connection, the schedule, the path, the modification time
    and the size of the file, followed by the number of the line or of the row, as the idempotency key,
    so that the same file found again starts no second instance.
    """
    out:'anylist' = []

    separator = Workflow_Handler.Key_Separator
    business_key = schedule[Workflow_Handler.Key_Business_Key]
    description = f'File transfer schedule `{schedule["name"]}`'

    size = str(item.size)
    key_parts = (item.conn_name, item.schedule_name, item.full_path, item.last_modified, size)
    file_key = separator.join(key_parts)

    for number, workflow_input in _workflow_inputs(schedule, item):

        if business_key:
            key = get_business_key(workflow_input, business_key, description)
        elif number:
            key = f'{file_key}{separator}{number}'
        else:
            key = file_key

        request = {
            Workflow_Handler.Start_Key_Workflow_Name: workflow_name,
            Workflow_Handler.Start_Key_Key: key,
            Workflow_Handler.Start_Key_Input: workflow_input,
            Workflow_Handler.Start_Key_Responds: Workflow_Handler.Responds_Instance_ID,
            Workflow_Handler.Start_Key_Open_Key_Prefix: '',
        }
        out.append(request)

    return out

# ################################################################################################################################

def _process_one_file(
    service:'Service',
    conn:'any_',
    context:'stranydict',
    schedule:'stranydict',
    directory:'str',
    entry:'any_',
    attempt:'int',
    first_failed_iso:'str',
    run:'RunContext',
    ) -> 'FileResult':
    """ Claims, reads, delivers and acks one file, quarantining it after its last allowed attempt.
    """

    # Our response to produce
    out = FileResult()
    out.attempt = attempt

    # Local aliases
    conn_name     = context[_scheduler.Extra_Conn_Name]
    conn_type     = context[_scheduler.Extra_Conn_Type]
    schedule_name = schedule['name']
    max_attempts  = schedule['max_attempts']

    # A schedule handled by a workflow delivers each file to the service that starts the workflow
    workflow_name = schedule.get(Workflow_Handler.Key_Workflow)
    service_name = get_schedule_service_name(schedule)

    # The run's cid is the correlation id of every event of the run ..
    run_cid = run.run_cid

    # .. and the file's cid is shared by the schedule-level and connection-level events of the file.
    file_cid = new_cid_server()
    conn.cid = file_cid
    out.file_cid = file_cid

    audit_log:'AuditLog' = conn.wrapper.audit_log

    file_name = get_file_name(entry)
    full_path = f'{directory}/{file_name}'

    # The path the file is read from, changed by a claim.
    current_path = full_path

    # The scheduler's run number is a searchable attribute of every event of the file.
    attrs_extra = {'current_run': run.data['current_run']}

    # The data a reprocess needs to rebuild the item.
    event_extra:'stranydict' = {
        'conn_type': conn_type,
        'last_modified': entry.last_modified_iso,
        'encoding': schedule['encoding'],
        'attempt': attempt,
        'max_attempts': max_attempts,
    }

    # With claiming on, the file is renamed before it is read, a failed rename means another consumer claimed it.
    if schedule['should_claim']:
        run.begin_claim(file_name)
        claim_path = full_path + _scheduler.Claim_Suffix
        try:
            _ = conn.move(full_path, claim_path)

        # The file may be under its claim name already, which is why the next run renames it back if it is
        except OutcomeUnknown:
            service.logger.info('Claim of file `%s` not confirmed, it is released in the next run', full_path)
            _note_claim_to_release(conn_name, schedule_name, claim_path, full_path)
            _ = record_schedule_event(audit_log, conn_name, AuditEvent.File_Claimed, full_path,
                cid=file_cid, correl_id=run_cid, schedule=schedule_name, outcome=AuditOutcome.Error,
                file_name=file_name, error=_claim_unconfirmed_error, attrs_extra=attrs_extra)
            out.status = _status_skipped
            out.reason = Skip_Claim_Unconfirmed
            return out

        except Exception:
            service.logger.info('File `%s` already claimed by another consumer, skipping', full_path)
            _ = record_schedule_event(audit_log, conn_name, AuditEvent.File_Claimed, full_path,
                cid=file_cid, correl_id=run_cid, schedule=schedule_name, outcome=AuditOutcome.Error,
                file_name=file_name, error=_claim_lost_error, attrs_extra=attrs_extra)
            out.status = _status_skipped
            out.reason = Skip_Claimed_Elsewhere
            out.is_claim_held = True
            return out
        current_path = claim_path
        service.logger.info('Claimed `%s` as `%s`, attempt %s', full_path, claim_path, attempt)

    service_ms = 0

    # Download the file to a local spool file, computing its checksum on the way. A file that could not be read
    # never reached the service, so the failure does not count as an attempt and the file stays for the next run.
    run.set_phase(Phase_Reading, file_name)
    read_start = monotonic()

    try:
        spooled = conn.read_to_spool(current_path)
    except Exception:
        error = error_summary(format_exc())
        out.error = error
        out.status = _status_failed
        service.logger.warning('Could not read `%s` from `%s`, it is read again in the next run -> %s', full_path,
            conn_name, error)
        failure = dict(event_extra)
        _release_claim(service, conn, conn_name, schedule_name, full_path, current_path, failure)
        return out

    read_ms = elapsed_ms(read_start)

    try:
        item = FileTransferItem(conn_type, conn_name, schedule_name, directory, file_name, full_path,
            spooled.size, entry.last_modified_iso, spooled.path, schedule['encoding'])

        # .. the spool file is deleted once the service returns, whatever the outcome ..
        try:

            # .. look up an earlier delivery of the same checksum ..
            checksum = spooled.checksum
            seen_before_since = days_ago(Seen_Before_Window_Days)
            seen_before = find_seen_before(conn_name, schedule_name, checksum, seen_before_since)

            # .. and invoke the target service under the file's cid.
            run.set_phase(Phase_Delivering, file_name)

            service_start = monotonic()

            if workflow_name:
                for request in _workflow_requests(workflow_name, schedule, item):
                    _ = service.invoke(service_name, request, cid=file_cid)
            else:
                _ = service.invoke(service_name, item, cid=file_cid)

            service_ms = elapsed_ms(service_start)

            service.logger.info('Delivered `%s` to `%s`, %s bytes, checksum %s, read %s ms, service %s ms, cid %s',
                full_path, service_name, spooled.size, checksum, read_ms, service_ms, file_cid)

        finally:
            item.close()

    except Exception as e:

        # A file the service refused is an expected outcome, which is logged without a traceback ..
        is_rejected = isinstance(e, FileRejected)

        if is_rejected:
            error = str(e)
            out.error = error
            service.logger.info('Rejected `%s` from `%s` by `%s` -> %s, cid %s', full_path, conn_name, service_name,
                error, file_cid)

        # .. whereas any other exception is a failure of the service.
        else:
            error = format_exc()
            out.error = error_summary(error)
            service.logger.warning('Could not invoke `%s` with file `%s` from `%s` -> `%s`',
                service_name, full_path, conn_name, error)

        failure = dict(event_extra)
        failure['read_ms'] = read_ms
        failure['service_ms'] = service_ms

        # A rejected file and the last allowed attempt quarantine the file ..
        if is_rejected:
            is_last_attempt = True
        else:
            is_last_attempt = max_attempts > 0
            if is_last_attempt:
                is_last_attempt = attempt >= max_attempts

        if is_last_attempt:
            quarantine_path = _quarantine_one_file(service, conn, run, schedule, directory, file_name, current_path,
                failure)
            if quarantine_path:
                failure['quarantine_path'] = quarantine_path
                out.status = _status_quarantined
            else:
                _release_claim(service, conn, conn_name, schedule_name, full_path, current_path, failure)
                out.status = _status_failed

        # .. an earlier one leaves it in place for the next run.
        else:
            _release_claim(service, conn, conn_name, schedule_name, full_path, current_path, failure)
            out.status = _status_failed

        _ = record_schedule_event(audit_log, conn_name, AuditEvent.Delivery_Failed, full_path,
            cid=file_cid, correl_id=run_cid, schedule=schedule_name, outcome=AuditOutcome.Error,
            file_name=file_name, service=service_name, size=entry.size, error=error, duration_ms=read_ms + service_ms,
            extra=failure, attrs_extra=attrs_extra)

        if out.status == _status_quarantined:
            quarantined = {
                'conn_type': conn_type,
                'attempts': attempt,
                'quarantine_path': failure['quarantine_path'],
                'first_failed_iso': first_failed_iso,
                'error': out.error,
            }
            _ = record_schedule_event(audit_log, conn_name, AuditEvent.File_Quarantined, full_path,
                cid=file_cid, correl_id=run_cid, schedule=schedule_name, outcome=AuditOutcome.Error,
                file_name=file_name, service=service_name, size=entry.size, extra=quarantined, attrs_extra=attrs_extra)

        return out

    # The delivery is recorded before the file is acked.
    delivered = dict(event_extra)
    delivered['read_ms'] = read_ms
    delivered['service_ms'] = service_ms

    if seen_before:
        delivered['seen_before_event_id'] = seen_before['event_id']
        delivered['seen_before_iso'] = seen_before['event_time'].isoformat()
        delivered['seen_before_file_name'] = seen_before['file_name']

    # The delivery includes today's count against the schedule's expectation.
    delivered_today = add_delivered_today(conn_name, schedule_name)
    run.data['delivered_today'] = delivered_today

    delivered['delivered_today'] = delivered_today
    delivered['expected_files'] = schedule['expected_files']
    delivered['expected_by'] = schedule['expected_by']

    delivered_attrs = dict(attrs_extra)
    delivered_attrs['checksum'] = checksum

    _ = record_schedule_event(audit_log, conn_name, AuditEvent.Delivered, full_path,
        cid=file_cid, correl_id=run_cid, schedule=schedule_name, outcome=AuditOutcome.OK,
        file_name=file_name, service=service_name, size=entry.size, duration_ms=read_ms + service_ms,
        extra=delivered, attrs_extra=delivered_attrs)

    out.status = _status_processed

    # A failed ack is recorded for this file alone, the next run of the schedule acks the file, and this run continues.
    run.set_phase(Phase_Acking, file_name)
    ack_start = monotonic()

    try:
        destination = ack_one_file(conn, run, schedule, directory, file_name, full_path, current_path)
    except Exception:
        ack_ms = elapsed_ms(ack_start)
        error = format_exc()
        service.logger.warning('Could not ack `%s` from `%s` after `%s` picked it up, it is acked in the next run -> %s',
            full_path, conn_name, service_name, error_summary(error))
        _ = record_schedule_event(audit_log, conn_name, AuditEvent.File_Acked, full_path,
            cid=file_cid, correl_id=run_cid, schedule=schedule_name, outcome=AuditOutcome.Error,
            file_name=file_name, service=service_name, error=error, duration_ms=ack_ms,
            extra={'ack_ms': ack_ms}, attrs_extra=attrs_extra)
        note_failed_ack(conn_name, schedule_name, full_path, file_name, file_cid, current_path)
        out.is_ack_failed = True
        out.is_claim_held = schedule['should_claim']
        return out

    ack_ms = elapsed_ms(ack_start)
    service.logger.info('Acked `%s` from `%s`, moved to `%s` in %s ms', full_path, current_path, destination, ack_ms)
    record_acked(audit_log, conn_name, schedule, full_path, file_name, file_cid, run, destination, ack_ms)

    out.is_acked = True
    return out

# ################################################################################################################################

def _note_skips(service:'Service', run:'RunContext', selection:'Selection') -> 'None':
    """ Adds the skipped entries of a selection to the ledger and the skip counts.
    """
    for entry, reason, next_attempt_iso in selection.skipped:
        name = get_file_name(entry)

        # A directory is never a candidate for a transfer, so only the files skipped are logged
        if reason != Skip_Not_A_File:
            service.logger.info('Skipped `%s` in `%s` -> %s, size %s, modified %s, next attempt %s',
                name, run.directory, reason, entry.size, entry.last_modified_iso, next_attempt_iso)
        record = build_ledger_record(name, entry.size, entry.last_modified_iso, Decision_Skipped,
            reason=reason, next_attempt_iso=next_attempt_iso)
        run.ledger.append(record)
        run.count_skip(reason)

# ################################################################################################################################

def _note_first_failure(data:'stranydict', name:'str', error:'str') -> 'None':
    """ Records the first failed file and its error, later failures do not replace it.
    """
    if data.get('first_failed_file'):
        return

    data['first_failed_file'] = name
    data['first_failed_error'] = error

# ################################################################################################################################

def _note_file_result(run:'RunContext', entry:'any_', result:'FileResult', duration_ms:'int') -> 'None':
    """ Adds one file's result to the run's counts and ledger.
    """
    data = run.data
    name = get_file_name(entry)
    decision = _decision_for_status[result.status]

    if result.status == _status_processed:
        data['processed'] += 1
        if result.is_acked:
            data['acked'] += 1
        if result.is_ack_failed:
            data['ack_failed'] += 1

    elif result.status == _status_failed:
        data['failed'] += 1
        _note_first_failure(data, name, result.error)

    elif result.status == _status_quarantined:
        data['failed'] += 1
        data['quarantined'] += 1
        _note_first_failure(data, name, result.error)

    else:
        run.count_skip(result.reason)

    record = build_ledger_record(name, entry.size, entry.last_modified_iso, decision,
        reason=result.reason, file_cid=result.file_cid, duration_ms=duration_ms, attempt=result.attempt)
    run.ledger.append(record)

    # The file is no longer in progress, so a run interrupted from now on has no claim of it to release ..
    _ = data.pop('current_file', None)

    # .. which is committed at once if the file stays under a claim name that must not be released,
    # .. and is otherwise the run's progress.
    if result.is_claim_held:
        run.save()
    else:
        run.note_progress()

# ################################################################################################################################

def _select_files(
    service:'Service',
    conn:'any_',
    schedule:'stranydict',
    directory:'str',
    entries:'anylist',
    run:'RunContext',
    ) -> 'anylist':
    """ The files the run takes, as (entry, attempt, first_failed_iso) triples, the rest go into the ledger.
    """

    # Keep only what the schedule may pick up ..
    selection = get_candidates(schedule, entries)
    _note_skips(service, run, selection)
    candidates = selection.kept
    candidate_count = len(candidates)

    # .. in stability mode, keep the files that stopped changing ..
    if candidates:
        if schedule['ready_how'] == _scheduler.ReadyHow.Stability:
            run.set_phase(Phase_Waiting)
            wait_start = monotonic()
            selection = keep_stable_entries(conn, directory, candidates, schedule['stability_delay'])
            run.data['stability_wait_ms'] = elapsed_ms(wait_start)
            _note_skips(service, run, selection)
            candidates = selection.kept

    # .. and keep the files past their retry backoff.
    if candidates:
        since = days_ago(Retry_Memory_Days)
        memory = load_attempt_memory(run.conn_name, run.schedule_name, since)
        now = utcnow()
        selection = keep_entries_past_backoff(candidates, memory, schedule['retry_backoff'], now)
        _note_skips(service, run, selection)
        out = selection.kept
    else:
        out = []

    picked_up_count = len(out)
    run.note_progress(candidates=candidate_count, picked_up=picked_up_count)

    service.logger.info('Listed %s entries in `%s`, %s candidates, picked up %s', len(entries), directory,
        candidate_count, picked_up_count)

    return out

# ################################################################################################################################

def process_files(service:'Service', context:'stranydict') -> 'None':
    """ One run of a file transfer schedule, the context is the extra data of the schedule's job.
    """

    # Local aliases
    conn_name     = context[_scheduler.Extra_Conn_Name]
    conn_type     = context[_scheduler.Extra_Conn_Type]
    schedule      = context[_scheduler.Extra_Schedule]
    schedule_name = schedule['name']

    apply_schedule_defaults(schedule)

    # The run's cid.
    run_cid = service.cid

    # The directory without a trailing slash.
    directory = schedule['directory'].rstrip('/')

    # Each connection type has its own facade on the service.
    facade_attr = FileTransfer.Facade_Attr[conn_type]
    facade = getattr(service, facade_attr)
    conn = facade[conn_name]

    # An inactive connection has no clients in its queue, so its schedule's runs are skipped
    if not conn.wrapper.config.is_active:
        service.logger.info('Skipping a run of schedule `%s`, connection `%s` is inactive', schedule_name, conn_name)
        return

    audit_log:'AuditLog' = conn.wrapper.audit_log

    # Interrupted runs are closed, and their claims released, before the new one opens, as are the claims
    # that the remote end did not confirm and the claims that earlier runs could not release ..
    close_interrupted_runs(audit_log, conn_name, schedule_name, conn)
    _release_pending_claims(service, conn, conn_name, schedule_name)

    # .. and the new run's row is written before the directory is touched.
    scheduler_context = get_scheduler_context(service)
    run = open_run(audit_log, conn_name, directory, run_cid, schedule, scheduler_context)

    # The files that earlier runs delivered without acking them are acked before the directory is listed.
    retry_failed_acks(service, conn, conn_name, schedule, directory, run)

    # A connection or listing error closes the run as list-failed with the phase it failed in.
    phase = Phase_Listing
    directory_exists = True
    entries:'anylist' = []
    list_ms = 0

    try:
        run.set_phase(Phase_Listing)
        list_start = monotonic()

        # The directory is listed straight away, whether it exists is checked only if the listing fails ..
        try:
            entries = conn.list(directory)
        except Exception:
            phase = Phase_Checking_Directory
            run.set_phase(Phase_Checking_Directory)
            directory_exists = conn.exists(directory)

            # .. and a directory that exists means that the listing failed for another reason.
            if directory_exists:
                phase = Phase_Listing
                raise

        list_ms = elapsed_ms(list_start)

    except Exception:
        error = format_exc()
        summary = error_summary(error)
        service.logger.warning('Could not list `%s` in `%s` -> %s', directory, conn_name, summary)
        note_exchanges(run, conn)
        close_run_list_failed(run, phase, error)
        raise JobRunFailed(f'Could not list `{directory}` in `{conn_name}` -> {summary}') from None

    # What was said to the server and what it said back is the run's own request and response.
    note_exchanges(run, conn)

    # A missing directory is an error of the run - the schedule points to a place that is not there.
    if not directory_exists:
        service.logger.warning('Directory `%s` does not exist in `%s`', directory, conn_name)
        close_run_no_directory(run)
        return

    note_listing(run, entries, list_ms)

    # An empty directory means nothing to do ..
    if not entries:
        close_run(run)
        return

    # .. otherwise each file is handled on its own, a failed file does not end the run.
    picked_up = _select_files(service, conn, schedule, directory, entries, run)

    for index, (entry, attempt, first_failed_iso) in enumerate(picked_up, 1):

        file_name = get_file_name(entry)
        run.note_progress(picked_up_so_far=index, current_file=file_name)
        file_start = monotonic()

        try:
            result = _process_one_file(service, conn, context, schedule, directory, entry, attempt,
                first_failed_iso, run)
        except Exception:
            error = format_exc()
            service.logger.warning('Could not handle file `%s` from `%s` -> `%s`', file_name, conn_name, error)
            result = FileResult()
            result.status = _status_failed
            result.attempt = attempt
            result.error = error_summary(error)

        duration_ms = elapsed_ms(file_start)
        _note_file_result(run, entry, result, duration_ms)

    # The run's row is closed.
    close_run(run)

# ################################################################################################################################
# ################################################################################################################################
