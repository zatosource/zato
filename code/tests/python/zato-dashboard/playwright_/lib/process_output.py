# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import re
import threading
import time

# Zato
from zato.common.test.conftest_base_pubsub import Expected_Record_Marker
from zato.common.test.process_util import print_relayed_line

# ################################################################################################################################
# ################################################################################################################################

if 0:
    import subprocess
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The first line of a log record of a streamed process, as the Python logging module or the tracing crate
    # of the Rust components formats it, with or without ANSI colors - each other line continues the record before it,
    # e.g. a traceback
    Record_Start_Pattern = re.compile(r'^(?:\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} - |(?:\x1b\[[\d;]*m)?\d{4}-\d{2}-\d{2}T[\d:.]+Z)')

    # The levels of a record whose traceback is searched for the expected records as well
    Problem_Level_Pattern = re.compile(r' - (?:ERROR|CRITICAL|WARNING) - ')

    # A process that has no readiness line to look for
    No_Ready_Marker = ''

    # The name of the thread that streams the server's output, the same for a restarted server,
    # so that the check for threads left behind by a test sees a replacement rather than a new thread
    Server_Thread_Name = 'stream_output SERVER'

    # The label of the output of the queue bridge that a test module starts
    Queue_Bridge_Label = 'BRIDGE'

    # The name of the thread that streams the output of the queue bridge
    Queue_Bridge_Thread_Name = 'stream_output BRIDGE'

# ################################################################################################################################
# ################################################################################################################################

def stream_output(
    process:'subprocess.Popen',
    label:'str',
    time_reference:'float',
    ready_marker:'str',
    ready_event:'threading.Event',
    expected_records:'list[str]',
    ) -> 'None':
    """ Streams subprocess stdout to the test console with timing information, signalling
    the given event once the process prints the line that says it is ready. A record that contains
    any of the expected records, on its first line or in its traceback, is marked as provoked deliberately
    by a test, together with each line that continues it. An error or warning record is therefore printed
    only once the next record begins or the output ends, and it is matched against the expected records
    of the test that was running when it began, which the next test may have replaced by then.
    """
    is_expected = False
    stdout:'any_' = process.stdout

    # The lines of an error or warning record not printed yet, each with the time it was read at
    pending:'list[tuple[float, str]]' = []

    # The expected records in effect when the held record began
    pending_expected:'list[str]' = []

    for line in iter(stdout.readline, b''):
        text = line.decode('utf-8', errors='replace').rstrip()
        elapsed = time.monotonic() - time_reference

        # An empty marker means this process has no readiness line to wait for
        if ready_marker and ready_marker in text:
            ready_event.set()

        if ModuleCtx.Record_Start_Pattern.match(text):

            # A new record ends the one held so far ..
            _print_pending(label, pending, pending_expected)

            # .. an error or warning record is held until it ends, because its traceback may hold the expected text ..
            if ModuleCtx.Problem_Level_Pattern.search(text):
                pending.append((elapsed, text))
                pending_expected = list(expected_records)
                continue

            is_expected = any(record in text for record in expected_records)

        # .. as is each line that continues it.
        elif pending:
            pending.append((elapsed, text))
            continue

        _print_line(label, elapsed, text, is_expected)

    _print_pending(label, pending, pending_expected)

# ################################################################################################################################

def _print_line(label:'str', elapsed:'float', text:'str', is_expected:'bool') -> 'None':

    # The output is printed rather than logged, because the targets run with log_cli_level=WARNING
    if is_expected:
        print_relayed_line(f'[{label} {elapsed:6.1f}s] {Expected_Record_Marker} {text}')
    else:
        print_relayed_line(f'[{label} {elapsed:6.1f}s] {text}')

# ################################################################################################################################

def _print_pending(label:'str', pending:'list[tuple[float, str]]', expected_records:'list[str]') -> 'None':
    """ Prints the lines of a held error or warning record, marked as expected if any of them contains an expected record.
    """
    record_text = '\n'.join(text for _, text in pending)
    is_expected = any(record in record_text for record in expected_records)

    for elapsed, text in pending:
        _print_line(label, elapsed, text, is_expected)

    pending.clear()

# ################################################################################################################################

def start_streaming(
    process:'subprocess.Popen',
    label:'str',
    expected_records:'list[str]',
    thread_name:'str',
    ) -> 'threading.Thread':
    """ Streams the output of a process that has no readiness line, timed from now, in a thread of its own.
    """
    thread = threading.Thread(
        target=stream_output,
        args=(process, label, time.monotonic(), ModuleCtx.No_Ready_Marker, threading.Event(), expected_records),
        name=thread_name,
        daemon=True,
    )
    thread.start()

    return thread

# ################################################################################################################################
# ################################################################################################################################
