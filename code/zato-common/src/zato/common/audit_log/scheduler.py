# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Where the scheduler's execution history lives - one audit event per job run, inserted with
# the running outcome the moment a server picks the fire message up, then updated in place
# when the run completes or times out. Log lines a service emits during the run are stored
# as event body rows so the run detail screen can tail them while the run is still going.

from __future__ import annotations

# stdlib
from json import dumps
from logging import getLogger
from traceback import format_exc

# gevent
from gevent import spawn

# SQLAlchemy
from sqlalchemy import select

# Zato
from zato.common.api import Alerting, PubSub, SCHEDULER
from zato.common.audit_log.api import AuditEvent, AuditSource
from zato.common.db_env.database import get_database_engine
from zato.common.audit_log.common import event_attr_table, event_body_table, event_table
from zato.common.audit_log.export.state import get_audit_export
from zato.common.audit_log.payload import update_event_payload
from zato.common.audit_log.writes import execute_audit_write, write_audit
from zato.common.util.api import utcnow

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from datetime import datetime
    from gevent import Greenlet
    from sqlalchemy.engine import Connection, Engine
    from zato.common.audit_log.api import AuditLog
    from zato.common.typing_ import any_, anydict, anylist, intlistnone, intnone

    # Dummy assignments to satisfy type checkers
    any_ = any_
    anydict = anydict
    anylist = anylist
    AuditLog = AuditLog
    Connection = Connection
    datetime = datetime
    Engine = Engine
    Greenlet = Greenlet
    intlistnone = intlistnone
    intnone = intnone

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# The names under which a run's searchable attributes are stored
Attr_Job_ID      = 'job_id'
Attr_Current_Run = 'current_run'
Attr_Delay_Ms    = 'delay_ms'

# The event body kinds log lines are stored under - the kind includes the level bucket
# so per-level counts are one GROUP BY away, while the original level name stays in the body.
Log_Kind_System = 'scheduler-log-system'
Log_Kind_Info   = 'scheduler-log-info'
Log_Kind_Warn   = 'scheduler-log-warn'
Log_Kind_Error  = 'scheduler-log-error'

# All log body kinds, in the order the log summary reports them
Log_Kinds = (Log_Kind_System, Log_Kind_Info, Log_Kind_Warn, Log_Kind_Error)

# How many log lines of scheduled runs one statement stores at most
Job_Log_Batch_Max = 500

# How a log record's level name selects the body kind - anything unlisted counts as info
_log_level_kind = {
    'SYSTEM':   Log_Kind_System,
    'WARNING':  Log_Kind_Warn,
    'WARN':     Log_Kind_Warn,
    'ERROR':    Log_Kind_Error,
    'CRITICAL': Log_Kind_Error,
}

# The level name of the entries the scheduler adds on its own
Log_Level_System = 'SYSTEM'

# The jobs the server creates for its own housekeeping - their runs are not recorded.
Unrecorded_Job_Names = frozenset({
    Alerting.Job_Name,
    Alerting.Cert_Job_Name,
    Alerting.Health_Job_Name,
    Alerting.Test_Transfer_Job_Name,
    PubSub.Outgoing.DLQ_Job_Name,
})

# ################################################################################################################################
# ################################################################################################################################

def format_duration_ms(duration_ms:'int') -> 'str':
    """ Renders a millisecond duration the way the run detail screen shows it.
    """
    if duration_ms == 0:
        out = '< 1ms'
    elif duration_ms < 1000:
        out = f'{duration_ms}ms'
    else:
        seconds = duration_ms / 1000
        out = f'{seconds:.1f}s'

    return out

# ################################################################################################################################

def _get_log_kind(level:'str') -> 'str':
    """ Maps a log record's level name to the event body kind its line is stored under.
    """
    if kind := _log_level_kind.get(level):
        out = kind
    else:
        out = Log_Kind_Info

    return out

# ################################################################################################################################
# ################################################################################################################################

def record_job_start(
    audit_log:'AuditLog',
    job_name:'str',
    *,
    cid:'str',
    job_id:'int',
    current_run:'int',
    planned_fire_time:'datetime',
    delay_ms:'int',
    service:'str',
    correl_id:'str' = '',
    parents:'intlistnone' = None,
    ) -> 'intnone':
    """ Writes the running event for a job run the server is about to execute.
    Returns the event id the completion and log writes update, or None when the audit log
    is turned off or the job is one of Unrecorded_Job_Names, in which case those writes no-op.
    A run repeated from the audit log passes the repeated run's cid as correl_id and its event id in parents.
    """

    # The server's own housekeeping jobs are not recorded ..
    if job_name in Unrecorded_Job_Names:
        return None

    # .. otherwise the searchable attributes every history query keys on are built.
    attrs = {
        Attr_Job_ID: job_id,
        Attr_Current_Run: current_run,
        Attr_Delay_Ms: delay_ms,
    }

    # One event per run - the planned fire time rides in the publication time column
    # and the actual fire time is the event time the insert assigns.
    out = audit_log.insert(
        AuditSource.Scheduler,
        AuditEvent.Job_Executed,
        job_name,
        cid=cid,
        correl_id=correl_id,
        pub_time=planned_fire_time,
        endpoint=service,
        outcome=SCHEDULER.OUTCOME.RUNNING,
        attrs=attrs,
        parents=parents,
    )

    # The run opens with its own system entry, the same way the run detail screen expects it.
    if out:
        delay_human = format_duration_ms(delay_ms)
        now = utcnow()
        append_job_log_entry(out, now, Log_Level_System, f'Job started, delay: {delay_human}')

    return out

# ################################################################################################################################

def record_job_complete(event_id:'int', *, outcome:'str', duration_ms:'int', error:'str') -> 'None':
    """ Updates a run's event with its final outcome, duration and error, keeping one record
    per run from start to finish.
    """
    engine = get_database_engine()

    values = {'outcome': outcome, 'duration_ms': duration_ms}

    # The run closes with its own system entry, mirroring the one it opened with, committed together with the outcome ..
    duration_human = format_duration_ms(duration_ms)
    now = utcnow()
    message = f'Job completed, outcome: {outcome}, duration: {duration_human}'
    log_statement = _new_log_entry_statement(event_id, now, Log_Level_System, message)

    _ = write_audit(engine, _complete_run, event_id, values, error, log_statement)

    # .. and the collector sees the finished run as a second record of the same event.
    _emit_updated_row(engine, event_id)

# ################################################################################################################################

def _complete_run(connection:'Connection', event_id:'int', values:'anydict', error:'str', log_statement:'any_') -> 'None':
    """ Updates a run's event with its final columns and error and stores its closing log entry,
    in the transaction of the connection.
    """
    update_event_payload(connection, event_id, values, error)
    _ = connection.execute(log_statement)

# ################################################################################################################################

def record_job_timeout(job_id:'int', current_run:'int', *, elapsed_ms:'int', error:'str') -> 'None':
    """ Marks a run as timed out. The run is located through its job id and run number
    because the timeout arrives from the scheduler process, which never saw the event id.
    """
    engine = get_database_engine()

    # Find the newest event of this very run ..
    job_id_match = select(event_attr_table.c.event_id).where(
        event_attr_table.c.name == Attr_Job_ID).where(
        event_attr_table.c.value_number == job_id)

    current_run_match = select(event_attr_table.c.event_id).where(
        event_attr_table.c.name == Attr_Current_Run).where(
        event_attr_table.c.value_number == current_run)

    event_query = select(event_table.c.id).where(
        event_table.c.source == AuditSource.Scheduler).where(
        event_table.c.id.in_(job_id_match)).where(
        event_table.c.id.in_(current_run_match)).order_by(
        event_table.c.id.desc()).limit(1)

    # .. mark it as timed out in place ..
    event_id = write_audit(engine, _mark_run_timed_out, event_query, elapsed_ms, error)

    # .. unless it was never recorded, which means the audit log was off when it started.
    if event_id is None:
        return

    elapsed_human = format_duration_ms(elapsed_ms)
    now = utcnow()
    append_job_log_entry(event_id, now, Log_Level_System, f'Job timed out after {elapsed_human}')

    # The collector sees the timed out run as a second record of the same event
    _emit_updated_row(engine, event_id)

# ################################################################################################################################

def _mark_run_timed_out(connection:'Connection', event_query:'any_', elapsed_ms:'int', error:'str') -> 'intnone':
    """ Marks the run that the query finds as timed out in place, in the transaction of the connection,
    and returns its event id, or None when the run was never recorded.
    """
    out = connection.execute(event_query).scalar()

    if out is None:
        return None

    values = {'outcome': SCHEDULER.OUTCOME.TIMEOUT, 'duration_ms': elapsed_ms}
    update_event_payload(connection, out, values, error)

    return out

# ################################################################################################################################

def _emit_updated_row(engine:'Engine', event_id:'int') -> 'None':
    """ Hands a run updated in place to the OTLP export, if this process has one.
    """
    if export := get_audit_export():
        export.emit_row(engine, event_id)

# ################################################################################################################################

def append_job_log_entry(event_id:'int', timestamp:'datetime', level:'str', message:'str') -> 'None':
    """ Stores one log line a service emitted during a run, as an event body row keyed
    by the run's event id.
    """
    engine = get_database_engine()

    insert_statement = _new_log_entry_statement(event_id, timestamp, level, message)
    _ = execute_audit_write(engine, insert_statement)

# ################################################################################################################################

def _new_log_entry_row(event_id:'int', timestamp:'datetime', level:'str', message:'str') -> 'anydict':
    """ The event body row that stores one log line of a run, keyed by the run's event id.
    """
    kind = _get_log_kind(level)
    timestamp_iso = timestamp.isoformat()

    body = {
        'timestamp_iso': timestamp_iso,
        'level': level,
        'message': message,
    }
    body_json = dumps(body)

    out = {
        'event_id': event_id,
        'kind': kind,
        'event_time': timestamp,
        'data': body_json,
    }

    return out

# ################################################################################################################################

def _new_log_entry_statement(event_id:'int', timestamp:'datetime', level:'str', message:'str') -> 'any_':
    """ The statement that stores one log line of a run as an event body row keyed by the run's event id.
    """
    row = _new_log_entry_row(event_id, timestamp, level, message)

    out = event_body_table.insert()
    out = out.values(**row)

    return out

# ################################################################################################################################
# ################################################################################################################################

class _JobLogWriter:
    """ Writes the log lines that services emit during scheduled runs in a greenlet of its own, so that a service
    never waits for the commit of its own log lines. The lines pending when a write begins are stored in one
    statement of up to Job_Log_Batch_Max rows, in the order they were emitted.
    """

    def __init__(self) -> 'None':

        # The rows of the log lines not written yet, oldest first
        self._pending:'anylist' = []

        # The greenlet that writes the pending rows, if one was started
        self._writer:'Greenlet | None' = None

# ################################################################################################################################

    def note(self, event_id:'int', timestamp:'datetime', level:'str', message:'str') -> 'None':
        """ Queues one log line of a run, starting the greenlet that writes the queue if none runs.
        """
        row = _new_log_entry_row(event_id, timestamp, level, message)
        self._pending.append(row)

        if self._writer is None or self._writer.dead:
            self._writer = spawn(self._write_pending)

# ################################################################################################################################

    def _write_pending(self) -> 'None':
        """ Writes the pending rows until none is pending.
        """
        while self._pending:

            # Take the oldest rows pending now ..
            rows = self._pending[:Job_Log_Batch_Max]
            del self._pending[:Job_Log_Batch_Max]

            # .. and write them as one statement of the group commit, each row counted as one write.
            statement = event_body_table.insert().values(rows)
            engine = get_database_engine()

            try:
                _ = write_audit(engine, _execute_log_rows, statement, weight=len(rows))
            except Exception:
                logger.warning('Could not write %d log line(s) of scheduled runs -> `%s`', len(rows), format_exc())

# ################################################################################################################################
# ################################################################################################################################

def _execute_log_rows(connection:'Connection', statement:'any_') -> 'None':
    _ = connection.execute(statement)

# ################################################################################################################################

# The one writer of the log lines of the scheduled runs of this process
_job_log_writer = _JobLogWriter()

# ################################################################################################################################

def note_job_log_entry(event_id:'int', timestamp:'datetime', level:'str', message:'str') -> 'None':
    """ Queues one log line that a service emitted during a run, which the run's record receives in the background.
    """
    _job_log_writer.note(event_id, timestamp, level, message)

# ################################################################################################################################
# ################################################################################################################################
