# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import fcntl
import json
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

    # .. log records at the levels below them, whose traceback, when they have one, is diagnostic detail ..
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
    # since the epoch, and its goals, both written in front of each line
    Env_Invocation_Start = 'Zato_Test_Invocation_Start'
    Env_Invocation_Goals = 'Zato_Test_Invocation_Goals'

    # The file, next to the log file, that stores the counts across the recipe lines of one target
    Counts_Suffix = '.counts'

    # The number of interrupts after which the output is no longer read to its end
    Interrupt_Limit       = 2
    Exit_Code_Interrupted = 130

    # Where the processes and the pipe of the output are found
    Proc_Dir   = '/proc'
    Stdin_Path = '/proc/self/fd/0'

    # The git-ignored directory that keeps, for each set of goals, the history of the times at which the previous runs
    # reached their milestones, the journal of the milestones of each run until the next run folds it into the history,
    # and the lock that the folding is done under. The test runner mounts it read-write outside of the copy-on-write view
    # of the repository and names its path in Env_Progress_Dir, so the runs in the runner and the runs on the host share it.
    Progress_Dir            = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.progress')
    Env_Progress_Dir        = 'Zato_Test_Progress_Dir'
    Progress_History_Suffix = '.json'
    Progress_Journal_Infix  = '.journal.'
    Progress_Lock_Suffix    = '.lock'

    # The kinds of the entries of a journal - the start of a log counter, a milestone in the output,
    # the end of the output, an interrupt and the resumption of a previous run
    Kind_Start       = 's'
    Kind_Milestone   = 'm'
    Kind_End         = 'e'
    Kind_Interrupted = 'i'
    Kind_Resumed     = 'r'

    # The state file of the resumption of the goals and the identifier of this run of make, which recipe_shell.sh
    # keeps. A run resumes the previous one when the file names stages that an earlier run completed, and its times
    # skip those stages, so they do not enter the history.
    Env_Resume_State_Path = 'Zato_Resume_State_Path'
    Env_Resume_Run_Id     = 'Zato_Resume_Run_Id'
    Resume_Done_Entry     = 'done'

    # The weight of the newest run when its times are blended into the history, which the earlier runs share the rest of
    Progress_Weight = 0.5

    # How far the estimate moves toward each milestone after the first test, which keeps the steps that run in parallel,
    # whose milestones arrive in a different order in each run, from moving the estimate back and forth
    Anchor_Weight = 0.2

    # The part of the tests of the history that a run that ended on its own reaches to count as complete,
    # unless it reaches the last test of the history
    Progress_Complete_Fraction = 0.9

    # The key of the milestone of the start of a log counter, followed by the number of log counters
    # that the run started before it
    Start_Key_Prefix = 'start#'

    # The milestones in the output - a test that pytest begins in verbose mode and a test that cargo reports
    Pytest_Test_Pattern = re.compile(r'^(\S+\.py::\S+)')
    Cargo_Test_Pattern  = re.compile(r'^test (\S+) \.\.\. ')

    # The percentage stays below 100 until the run ends, so that it keeps its width of two digits,
    # and it is unknown when the goals were never run before
    Progress_Max     = 99
    Progress_Width   = 2
    Progress_Unknown = ' ?%'

# ################################################################################################################################
# ################################################################################################################################

def is_resumed_run() -> 'bool':
    """ Returns whether this run of make resumes the previous run of its goals, in which case the state file
    of the resumption names stages that an earlier run completed.
    """
    if ModuleCtx.Env_Resume_State_Path not in os.environ:
        return False

    state_path = os.environ[ModuleCtx.Env_Resume_State_Path]
    run_id = os.environ[ModuleCtx.Env_Resume_Run_Id]

    if not os.path.exists(state_path):
        return False

    with open(state_path, encoding='utf8') as state_file:
        for line in state_file:
            fields = line.split()
            if fields[0] == ModuleCtx.Resume_Done_Entry and fields[1] != run_id:
                return True

    return False

# ################################################################################################################################
# ################################################################################################################################

class Progress:
    """ Estimates how much of a run of the goals of an invocation of make is complete, from the times at which
    the previous runs of the same goals reached the same milestones, and records the milestones of this run
    for the runs that follow. Each milestone reached moves the estimate toward the time at which the history reached it,
    and between two milestones the estimate advances with the time.
    """
    def __init__(self, invocation_goals:'str', invocation_id:'str', elapsed:'float') -> 'None':

        if ModuleCtx.Env_Progress_Dir in os.environ:
            progress_dir = os.environ[ModuleCtx.Env_Progress_Dir]
        else:
            progress_dir = ModuleCtx.Progress_Dir

        self.progress_dir = progress_dir
        os.makedirs(progress_dir, exist_ok=True)

        self.history_path = os.path.join(progress_dir, invocation_goals + ModuleCtx.Progress_History_Suffix)
        self.journal_prefix = invocation_goals + ModuleCtx.Progress_Journal_Infix
        self.journal_path = os.path.join(progress_dir, self.journal_prefix + invocation_id)
        lock_path = os.path.join(progress_dir, invocation_goals + ModuleCtx.Progress_Lock_Suffix)

        self.has_history = False
        self.total = 0.0
        self.milestones:'dict[str, float]' = {}
        self.seen:'set[str]' = set()

        # How far the history is ahead of this run, as the milestones reached so far estimate it, whether the first test
        # reached has set it, and the highest percentage given so far, below which the estimate does not go back
        self.offset = 0.0
        self.has_test_anchor = False
        self.percent = 0

        # The log counters of one run start one after another or in parallel, so the journals of the previous runs
        # are folded, and the start of this log counter is numbered, under the lock ..
        with open(lock_path, 'a') as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)

            self.fold_previous_runs()
            self.load_history()
            start_index = self.count_starts()

            # .. the start is the first milestone of this log counter ..
            self.journal = open(self.journal_path, 'a', encoding='utf8')
            self.reach(ModuleCtx.Kind_Start, f'{ModuleCtx.Start_Key_Prefix}{start_index}', elapsed)

            # .. and a run that resumes the previous one is marked so that its times are not folded.
            if is_resumed_run():
                _ = self.journal.write(f'{ModuleCtx.Kind_Resumed}\t{elapsed:.3f}\n')
                self.journal.flush()

# ################################################################################################################################

    def fold_previous_runs(self) -> 'None':
        """ Folds into the history the journal of each previous run of the same goals and removes the journal.
        """
        for name in sorted(os.listdir(self.progress_dir)):

            path = os.path.join(self.progress_dir, name)

            if name.startswith(self.journal_prefix) and path != self.journal_path:
                self.fold(path)
                os.remove(path)

# ################################################################################################################################

    def fold(self, journal_path:'str') -> 'None':
        """ Blends the times of a previous run into the history. A complete run keeps only its milestones,
        so that the tests added or removed since are accounted for. A run that was interrupted, killed or ended
        before it covered the tests of the history updates only the milestones that it reached, and a run
        that resumed an earlier one is not folded.
        """
        milestones:'dict[str, float]' = {}
        end = 0.0
        has_end = False
        is_interrupted = False

        with open(journal_path, encoding='utf8') as journal_file:
            for line in journal_file:
                fields = line.rstrip('\n').split('\t', 2)
                kind = fields[0]
                elapsed = float(fields[1])

                if kind == ModuleCtx.Kind_End:
                    has_end = True
                    end = max(end, elapsed)

                elif kind == ModuleCtx.Kind_Interrupted:
                    is_interrupted = True

                elif kind == ModuleCtx.Kind_Resumed:
                    return

                # A milestone that the log counters of a nested make and of the make around it both reached
                # counts from the first of them
                else:
                    key = fields[2]
                    if key not in milestones or elapsed < milestones[key]:
                        milestones[key] = elapsed

        # The first run of the goals is the history as it is ..
        if not os.path.exists(self.history_path):
            if not (has_end and not is_interrupted):
                return
            history = {'total': end, 'milestones': milestones}

        # .. while the runs that follow are blended into it.
        else:
            with open(self.history_path, encoding='utf8') as history_file:
                history = json.load(history_file)

            known = history['milestones']
            blended = {}

            for key, elapsed in milestones.items():
                if key in known:
                    elapsed = self.blend(known[key], elapsed)
                blended[key] = elapsed

            # The total of a complete run follows its last blended milestone by the time this run took after its own
            # last milestone, so that it remains above every milestone, including those of the tests new to the history.
            if has_end and not is_interrupted and self.is_complete(known, milestones):
                history['milestones'] = blended
                history['total'] = max(blended.values()) + end - max(milestones.values())
            else:
                known.update(blended)
                history['total'] = max(history['total'], max(known.values()))

        temporary_path = self.history_path + '.' + str(os.getpid())

        with open(temporary_path, 'w', encoding='utf8') as history_file:
            json.dump(history, history_file)

        os.replace(temporary_path, self.history_path)

# ################################################################################################################################

    def is_complete(self, known:'dict[str, float]', milestones:'dict[str, float]') -> 'bool':
        """ Returns whether a run that ended on its own covered the tests of the history. A run whose later stages
        failed at once ends early, and it updates only the milestones that it reached, as an interrupted run does.
        """
        tests = [key for key in known if not key.startswith(ModuleCtx.Start_Key_Prefix)]

        if not tests:
            return True

        last_test = max(tests, key=known.__getitem__)

        if last_test in milestones:
            return True

        reached = sum(1 for key in tests if key in milestones)

        out = reached >= len(tests) * ModuleCtx.Progress_Complete_Fraction
        return out

# ################################################################################################################################

    def blend(self, previous:'float', current:'float') -> 'float':
        """ Returns the time of the history with the time of the newest run blended in.
        """
        out = previous * (1 - ModuleCtx.Progress_Weight) + current * ModuleCtx.Progress_Weight
        return out

# ################################################################################################################################

    def load_history(self) -> 'None':
        if os.path.exists(self.history_path):
            with open(self.history_path, encoding='utf8') as history_file:
                history = json.load(history_file)

            self.has_history = True
            self.total = history['total']
            self.milestones = history['milestones']

# ################################################################################################################################

    def count_starts(self) -> 'int':
        """ Returns how many log counters this run started before this one.
        """
        out = 0
        start_entry = ModuleCtx.Kind_Start + '\t'

        if os.path.exists(self.journal_path):
            with open(self.journal_path, encoding='utf8') as journal_file:
                for line in journal_file:
                    if line.startswith(start_entry):
                        out += 1

        return out

# ################################################################################################################################

    def reach(self, kind:'str', key:'str', elapsed:'float') -> 'None':
        """ Records a milestone in the journal and moves the estimate toward it, if the history knows it. The start
        and the first test anchor the estimate at once, which a run that resumes an earlier one depends on.
        """
        _ = self.journal.write(f'{kind}\t{elapsed:.3f}\t{key}\n')
        self.journal.flush()

        if key in self.milestones:
            offset = self.milestones[key] - elapsed

            if kind == ModuleCtx.Kind_Milestone and self.has_test_anchor:
                self.offset += ModuleCtx.Anchor_Weight * (offset - self.offset)
            else:
                self.offset = offset

            if kind == ModuleCtx.Kind_Milestone:
                self.has_test_anchor = True

# ################################################################################################################################

    def observe(self, line:'str', elapsed:'float') -> 'None':
        """ Records the milestone that a line of output marks, the first time this log counter sees it.
        """
        match = ModuleCtx.Pytest_Test_Pattern.match(line) or ModuleCtx.Cargo_Test_Pattern.match(line)

        if match:
            key = match.group(1)

            if key not in self.seen:
                self.seen.add(key)
                self.reach(ModuleCtx.Kind_Milestone, key, elapsed)

# ################################################################################################################################

    def get_text(self, elapsed:'float') -> 'str':
        """ Returns the percentage of the run that is complete, padded to the same width whatever its value.
        """
        if not self.has_history:
            return ModuleCtx.Progress_Unknown

        estimate = elapsed + self.offset
        percent = int(estimate * 100 / self.total)
        percent = min(percent, ModuleCtx.Progress_Max)
        percent = max(percent, self.percent)
        self.percent = percent

        out = f'{percent:>{ModuleCtx.Progress_Width}}%'
        return out

# ################################################################################################################################

    def close(self, is_interrupted:'bool', elapsed:'float') -> 'None':
        """ Records how the output of this log counter ended.
        """
        if is_interrupted:
            kind = ModuleCtx.Kind_Interrupted
        else:
            kind = ModuleCtx.Kind_End

        _ = self.journal.write(f'{kind}\t{elapsed:.3f}\n')
        self.journal.close()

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

        invocation_id = os.environ[ModuleCtx.Env_Invocation_Start]
        self.invocation_start = float(invocation_id)
        self.invocation_goals = os.environ[ModuleCtx.Env_Invocation_Goals]

        self.progress = Progress(self.invocation_goals, invocation_id, self.get_elapsed())

        # The prefix that the log counter of a nested make, whose output this one reads, wrote in front of a line,
        # in color or not, which this one replaces with its own
        colors = r'(?:\x1b\[[\d;]*m)*'
        goals = re.escape(self.invocation_goals)
        counts = rf'{colors}\d{{3}}{colors}-{colors}\d{{3}}{colors}'
        elapsed = r'\d{2}:\d{2}:\d{2}\.\d{4}'
        progress = r'[ \d][\d?]%'
        timestamp = r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d'
        self.nested_prefix_pattern = re.compile(rf'^{counts} {elapsed} {colors}{goals}{colors} {progress}{colors} {timestamp} ')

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
            self.progress.close(True, self.get_elapsed())
            self.kill_writers()
            os._exit(ModuleCtx.Exit_Code_Interrupted)

# ################################################################################################################################

    def kill_writers(self) -> 'None':
        """ Kills each process of this process group that has the pipe of the output open, because a process whose output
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

                fds = os.listdir(fd_dir)

            except (ProcessLookupError, FileNotFoundError, PermissionError):
                continue

            # .. a process that runs tests opens and closes its sockets all the time, so a descriptor closed
            # between the listing and the reading of its link does not end the check of the others ..
            for fd in fds:
                try:
                    target = os.readlink(os.path.join(fd_dir, fd))
                except (FileNotFoundError, PermissionError):
                    continue

                # .. and each process that writes to the output is killed.
                if target == pipe:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    break

# ################################################################################################################################

    def classify(self, line:'str') -> 'None':
        """ Updates the counts with what a single line of output contains.
        """
        # A pytest section header begins or ends the summary of warnings ..
        if ModuleCtx.Section_Header_Pattern.match(line):
            self.in_warnings_summary = bool(ModuleCtx.Warnings_Summary_Pattern.match(line))
            self.previous_is_record = False
            return

        # .. which repeats the warnings that were already counted ..
        if self.in_warnings_summary:
            return

        # .. a record that a test provokes deliberately is detail, and so is the traceback that it includes ..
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

        # .. a warning record, a Python warning or a cargo warning is a warning, including the traceback it includes ..
        elif is_warning:
            self.warning_count += 1

        # .. and a traceback is an error, unless it belongs to a log record on the same line or directly before it.
        elif ModuleCtx.Traceback_Marker in line:
            if not (self.previous_is_record or is_detail or self.is_chained):
                self.error_count += 1

        self.previous_is_record = is_error or is_warning or is_detail
        self.is_chained = False

# ################################################################################################################################

    def get_elapsed(self) -> 'float':
        """ Returns the time since the user invoked make, in seconds.
        """
        out = time.time() - self.invocation_start
        return out

# ################################################################################################################################

    def get_prefix(self, use_color:'bool', elapsed_seconds:'float', progress:'str') -> 'str':
        errors   = str(self.error_count).zfill(ModuleCtx.Count_Width)
        warnings = str(self.warning_count).zfill(ModuleCtx.Count_Width)
        goals    = self.invocation_goals

        # The time since the user invoked make, in hours, minutes and seconds with their fractions, follows the counts,
        # the goals of that invocation follow the time, and the percentage of the run that is complete follows the goals ..
        hours, remainder = divmod(int(elapsed_seconds), 3600)
        minutes = remainder // 60
        seconds = elapsed_seconds - hours * 3600 - minutes * 60
        elapsed = f'{hours:02}:{minutes:02}:{seconds:07.4f}'

        # .. each in the neutral color, except that the counts above zero and the goals take the color
        # of the most severe count above zero.
        if use_color:
            neutral = ModuleCtx.Color_Neutral
            goals_color = ModuleCtx.Color_Neutral

            if self.warning_count:
                warnings = f'{ModuleCtx.Color_Warning}{warnings}{ModuleCtx.Color_Neutral}'
                goals_color = ModuleCtx.Color_Warning

            if self.error_count:
                errors = f'{ModuleCtx.Color_Error}{errors}{ModuleCtx.Color_Neutral}'
                goals_color = ModuleCtx.Color_Error

            reset = ModuleCtx.Color_Reset
            out = f'{neutral}{errors}-{warnings} {elapsed} {goals_color}{goals}{neutral} {progress}{reset}'

        else:
            out = f'{errors}-{warnings} {elapsed} {goals} {progress}'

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

                # .. count what it contains and note the milestone it marks ..
                self.classify(text)
                elapsed = self.get_elapsed()
                self.progress.observe(text, elapsed)
                progress = self.progress.get_text(elapsed)
                timestamp = datetime.now().strftime(ModuleCtx.Timestamp_Format)

                # .. write it to the log file without colors ..
                _ = log_file.write(f'{self.get_prefix(False, elapsed, progress)} {timestamp} {text}\n')
                log_file.flush()

                # .. and to the console, in color if the console is a terminal.
                self.write_console(f'{self.get_prefix(self.use_color, elapsed, progress)} {timestamp} {text}\n')

        self.save_counts()
        self.progress.close(self.interrupt_count > 0, self.get_elapsed())
        return 0

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    log_counter = LogCounter(sys.argv[1])
    sys.exit(log_counter.run())

# ################################################################################################################################
# ################################################################################################################################
