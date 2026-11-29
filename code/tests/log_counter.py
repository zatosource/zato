# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import re
import signal
import sys
import time
from datetime import datetime

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from types import FrameType

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # Log records at the error and warning levels ..
    Error_Record_Pattern   = re.compile(r' - (?:ERROR|CRITICAL) - ')
    Warning_Record_Pattern = re.compile(r' - WARN(?:ING)? - ')

    # .. log records at the levels below them, whose traceback, when they carry one, is diagnostic detail ..
    Detail_Record_Pattern = re.compile(r' - (?:DEBUG|INFO) - ')

    # .. and all the levels as the tracing crate of the Rust components formats them, after a UTC timestamp
    # and with or without ANSI colors ..
    Tracing_Error_Record_Pattern   = re.compile(r'\d{4}-\d\d-\d\dT[\d:.]+Z(?:\x1b\[[\d;]*m)?\s+(?:\x1b\[[\d;]*m)?\s*ERROR\b')
    Tracing_Warning_Record_Pattern = re.compile(r'\d{4}-\d\d-\d\dT[\d:.]+Z(?:\x1b\[[\d;]*m)?\s+(?:\x1b\[[\d;]*m)?\s*WARN\b')
    Tracing_Detail_Record_Pattern  = re.compile(r'\d{4}-\d\d-\d\dT[\d:.]+Z(?:\x1b\[[\d;]*m)?\s+(?:\x1b\[[\d;]*m)?\s*(?:TRACE|DEBUG|INFO)\b')

    # .. a record that pytest repeats in the captured log of a failure, which is already counted, so neither the record
    # nor its traceback counts again, whatever its level ..
    Captured_Record_Pattern = re.compile(r'^(?:DEBUG|INFO|WARNING|ERROR|CRITICAL) +\S+:\S+:\d+ ')

    # .. a line of the server output that a test provokes deliberately, which is detail whatever its level,
    # identical to Expected_Record_Marker of zato.common.test.conftest_base_pubsub ..
    Expected_Record_Marker = '[Expected]'

    # .. the line that the failure_reports pytest plugin writes for each failure ..
    Failure_Marker = '>>> ZATO TEST FAILURE'

    # .. the line that pytest writes when a conftest cannot be loaded, before any plugin of the session runs ..
    Conftest_Failure_Pattern = re.compile(r'^\w+Error while loading conftest ')

    # .. the first line of a traceback ..
    Traceback_Marker = 'Traceback (most recent call last)'

    # .. the lines that join a chained traceback to the one before it, which was already classified ..
    Chained_Traceback_Markers = {
        'During handling of the above exception, another exception occurred:',
        'The above exception was the direct cause of the following exception:',
    }

    # .. the label and the elapsed time that the test fixtures put in front of each line of a process they relay,
    # e.g. "[SERVER   94.2s] " ..
    Relay_Prefix_Pattern = re.compile(r'^\[[A-Z][A-Z_-]* +\d+\.\ds\] ?')

    # .. a Python warning, such as a DeprecationWarning or an SAWarning ..
    Python_Warning_Pattern = re.compile(r'\b[A-Z]\w*Warning: ')

    # .. and the errors, warnings and failed tests that cargo reports.
    Cargo_Error_Pattern   = re.compile(r'^error(?:\[E\d+\])?: |^test .+ \.\.\. FAILED$')
    Cargo_Warning_Pattern = re.compile(r'^warning: ')

    # The header of any pytest section, and of the section that repeats the warnings of the session
    Section_Header_Pattern   = re.compile(r'^=+ .+ =+$')
    Warnings_Summary_Pattern = re.compile(r'^=+ warnings summary =+$')

    Timestamp_Format = '%Y-%m-%d %H:%M:%S'
    Count_Width      = 3

    Color_Error   = '\033[31m'
    Color_Warning = '\033[33m'
    Color_Neutral = '\033[97m'
    Color_Reset   = '\033[0m'

    # Set by recipe_shell.sh when the console of the outermost recipe line is a terminal, so that a line whose output
    # it captures through a pipe, such as a nested make, still writes to the console in color
    Env_Console_Is_Terminal = 'Zato_Test_Console_Is_Terminal'

    # Set by the GNUmakefile in the run of make that the user invoked - when that run started, in seconds
    # since the epoch, which the time written in front of each line is counted from
    Env_Invocation_Start = 'Zato_Test_Invocation_Start'

    # The name of each log file is the name of its target between these two, which is written in front of each line,
    # so that the lines of the targets that a run of make runs in parallel can be told apart
    Log_Name_Prefix = 'logs-'
    Log_Name_Suffix = '.txt'

    # The file, next to the log file, that holds the counts across the recipe lines of one target
    Counts_Suffix = '.counts'

    # The number of interrupts after which the output is no longer read to its end
    Interrupt_Limit       = 2
    Exit_Code_Interrupted = 130

    # Where the processes and the pipe of the output are found
    Proc_Dir   = '/proc'
    Stdin_Path = '/proc/self/fd/0'

# ################################################################################################################################
# ################################################################################################################################

class LogCounter:
    """ Reads the output of a recipe line, prefixes each line with the number of errors and warnings seen so far
    and with a timestamp, writes it to the console, in color when the console is a terminal, and appends it to the log file.
    """
    def __init__(self, log_path:'str') -> 'None':
        self.log_path = log_path
        self.counts_path = log_path + ModuleCtx.Counts_Suffix

        self.error_count   = 0
        self.warning_count = 0

        self.interrupt_count     = 0
        self.previous_is_record  = False
        self.in_warnings_summary = False
        self.is_chained          = False

        self.invocation_start = float(os.environ[ModuleCtx.Env_Invocation_Start])

        log_name = os.path.basename(log_path)
        self.target = log_name.removeprefix(ModuleCtx.Log_Name_Prefix).removesuffix(ModuleCtx.Log_Name_Suffix)

        # The prefix that the log counter of a nested make, whose output this one reads, wrote in front of a line,
        # in color or not, which this one replaces with its own
        colors = r'(?:\x1b\[[\d;]*m)*'
        target = r'[\w.+-]+'
        counts = rf'{colors}\d{{3}}{colors}-{colors}\d{{3}}{colors}'
        elapsed = r'\d{2}:\d{2}:\d{2}\.\d{4}'
        timestamp = r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d'
        self.nested_prefix_pattern = re.compile(rf'^{counts} {elapsed} {colors}{target}{colors} {timestamp} ')

        self.is_console_open = True
        self.use_color       = sys.stdout.isatty()

        if ModuleCtx.Env_Console_Is_Terminal in os.environ:
            self.use_color = True

        self.load_counts()

# ################################################################################################################################

    def load_counts(self) -> 'None':
        """ Continues from the counts of the previous recipe lines of the same target.
        """
        if os.path.exists(self.counts_path):
            with open(self.counts_path) as counts_file:
                error_count, warning_count = counts_file.read().split()
                self.error_count   = int(error_count)
                self.warning_count = int(warning_count)

# ################################################################################################################################

    def save_counts(self) -> 'None':
        with open(self.counts_path, 'w') as counts_file:
            _ = counts_file.write(f'{self.error_count} {self.warning_count}\n')

# ################################################################################################################################

    def on_interrupt(self, signum:'int', frame:'FrameType | None') -> 'None':
        """ Keeps reading after the first interrupt, so the output of the teardown of the tests is not lost,
        and stops at once after the second one, together with the processes that write to the output.
        """
        self.interrupt_count += 1

        if self.interrupt_count >= ModuleCtx.Interrupt_Limit:
            self.save_counts()
            self.kill_writers()
            os._exit(ModuleCtx.Exit_Code_Interrupted)

# ################################################################################################################################

    def kill_writers(self) -> 'None':
        """ Kills each process of this process group that holds the pipe of the output, because a process whose output
        has no reader can no longer report the interrupts it receives, and the tests that it runs would continue unseen.
        """
        pipe = os.readlink(ModuleCtx.Stdin_Path)
        process_group = os.getpgid(0)
        own_pid = os.getpid()

        for name in os.listdir(ModuleCtx.Proc_Dir):

            if not name.isdigit():
                continue

            pid = int(name)

            if pid == own_pid:
                continue

            fd_dir = os.path.join(ModuleCtx.Proc_Dir, name, 'fd')

            # A process may exit at any point between the listing of the processes and the signal,
            # and one of another user, such as the init process of a container, cannot be inspected or signaled ..
            try:
                if os.getpgid(pid) != process_group:
                    continue

                targets = {os.readlink(os.path.join(fd_dir, fd)) for fd in os.listdir(fd_dir)}

                # .. and each one that writes to the output is killed.
                if pipe in targets:
                    os.kill(pid, signal.SIGKILL)

            except (ProcessLookupError, FileNotFoundError, PermissionError):
                continue

# ################################################################################################################################

    def classify(self, line:'str') -> 'None':
        """ Updates the counts with what a single line of output holds.
        """
        # A pytest section header begins or ends the summary of warnings ..
        if ModuleCtx.Section_Header_Pattern.match(line):
            self.in_warnings_summary = bool(ModuleCtx.Warnings_Summary_Pattern.match(line))
            self.previous_is_record = False
            return

        # .. which repeats the warnings that were already counted ..
        if self.in_warnings_summary:
            return

        # .. a record that a test provokes deliberately is detail, and so is the traceback that it carries ..
        if ModuleCtx.Expected_Record_Marker in line:
            self.previous_is_record = True
            self.is_chained = False
            return

        stripped = line.strip()
        stripped = ModuleCtx.Relay_Prefix_Pattern.sub('', stripped).strip()

        # .. a chained traceback continues the traceback before it, so it is classified as that one was ..
        if stripped in ModuleCtx.Chained_Traceback_Markers:
            self.is_chained = True
            return

        # .. with only the empty lines around the joining line between the two ..
        if self.is_chained and not stripped:
            return

        is_error = bool(ModuleCtx.Error_Record_Pattern.search(line)) \
            or bool(ModuleCtx.Tracing_Error_Record_Pattern.search(line)) \
            or ModuleCtx.Failure_Marker in line \
            or bool(ModuleCtx.Conftest_Failure_Pattern.match(line)) \
            or bool(ModuleCtx.Cargo_Error_Pattern.match(line))

        is_warning = bool(ModuleCtx.Warning_Record_Pattern.search(line)) \
            or bool(ModuleCtx.Tracing_Warning_Record_Pattern.search(line)) \
            or bool(ModuleCtx.Python_Warning_Pattern.search(line)) \
            or bool(ModuleCtx.Cargo_Warning_Pattern.match(line))

        is_detail = bool(ModuleCtx.Detail_Record_Pattern.search(line)) \
            or bool(ModuleCtx.Tracing_Detail_Record_Pattern.search(line)) \
            or bool(ModuleCtx.Captured_Record_Pattern.match(line))

        # .. an error record, a failure or a cargo error is an error ..
        if is_error:
            self.error_count += 1

        # .. a warning record, a Python warning or a cargo warning is a warning, including the traceback it carries ..
        elif is_warning:
            self.warning_count += 1

        # .. and a traceback is an error, unless it belongs to a log record on the same line or directly before it.
        elif ModuleCtx.Traceback_Marker in line:
            if not (self.previous_is_record or is_detail or self.is_chained):
                self.error_count += 1

        self.previous_is_record = is_error or is_warning or is_detail
        self.is_chained = False

# ################################################################################################################################

    def get_prefix(self, use_color:'bool') -> 'str':
        errors   = str(self.error_count).zfill(ModuleCtx.Count_Width)
        warnings = str(self.warning_count).zfill(ModuleCtx.Count_Width)
        target   = self.target

        # The time since the user invoked make, in hours, minutes and seconds with their fractions, follows the counts,
        # and the target of the line follows the time ..
        elapsed_seconds = time.time() - self.invocation_start
        hours, remainder = divmod(int(elapsed_seconds), 3600)
        minutes = remainder // 60
        seconds = elapsed_seconds - hours * 3600 - minutes * 60
        elapsed = f'{hours:02}:{minutes:02}:{seconds:07.4f}'

        # .. each in the neutral color, except that the counts above zero and the target take the color
        # of the most severe count above zero.
        if use_color:
            neutral = ModuleCtx.Color_Neutral
            target_color = ModuleCtx.Color_Neutral

            if self.warning_count:
                warnings = f'{ModuleCtx.Color_Warning}{warnings}{ModuleCtx.Color_Neutral}'
                target_color = ModuleCtx.Color_Warning

            if self.error_count:
                errors = f'{ModuleCtx.Color_Error}{errors}{ModuleCtx.Color_Neutral}'
                target_color = ModuleCtx.Color_Error

            reset = ModuleCtx.Color_Reset
            out = f'{neutral}{errors}-{warnings} {elapsed} {target_color}{target}{reset}'

        else:
            out = f'{errors}-{warnings} {elapsed} {target}'

        return out

# ################################################################################################################################

    def write_console(self, text:'str') -> 'None':
        """ Writes to the console for as long as it is open, while the log file still receives every line.
        """
        if not self.is_console_open:
            return

        try:
            _ = sys.stdout.buffer.write(text.encode('utf8'))
            _ = sys.stdout.buffer.flush()
        except OSError:
            self.is_console_open = False

# ################################################################################################################################

    def run(self) -> 'int':
        """ Processes the output until its writers close it, and returns the exit code of the process.
        """
        _ = signal.signal(signal.SIGINT, self.on_interrupt)

        with open(self.log_path, 'a', encoding='utf8') as log_file:

            # Read each line as soon as it is complete ..
            while line := sys.stdin.buffer.readline():
                text = line.decode('utf8', errors='replace').rstrip('\n')

                # .. without the prefix of a nested log counter ..
                text = self.nested_prefix_pattern.sub('', text, count=1)

                # .. count what it holds ..
                self.classify(text)
                timestamp = datetime.now().strftime(ModuleCtx.Timestamp_Format)

                # .. write it to the log file without colors ..
                _ = log_file.write(f'{self.get_prefix(False)} {timestamp} {text}\n')
                log_file.flush()

                # .. and to the console, in color if the console is a terminal.
                self.write_console(f'{self.get_prefix(self.use_color)} {timestamp} {text}\n')

        self.save_counts()
        return 0

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    log_counter = LogCounter(sys.argv[1])
    sys.exit(log_counter.run())

# ################################################################################################################################
# ################################################################################################################################
