# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The progress of the helpers of the functional, HA and failover test suites, such as the start of a container
# or the wait until it accepts connections. code/tests/recipe_shell.sh loads this module as a pytest plugin into every
# test target except the performance targets, and without the plugin no progress is written.
#
# Each report is written through the terminal reporter of pytest, which first ends the line of the test that is running,
# so the report has a line of its own and the outcome of the test is written again with its name. A report has no log
# level, so code/tests/log_counter.py counts it neither as an error nor as a warning.

# stdlib
import time

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from _pytest.main import Session
    from _pytest.terminal import TerminalReporter

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The name under which pytest registers its terminal reporter
    Reporter_Plugin_Name = 'terminalreporter'

    # How often a wait reports that it is still in progress, in seconds
    Wait_Report_Interval = 10

# ################################################################################################################################
# ################################################################################################################################

class _Console:
    """ The terminal reporter of the pytest session, set when this module is loaded as a plugin.
    """
    reporter:'TerminalReporter | None' = None

# ################################################################################################################################
# ################################################################################################################################

def pytest_sessionstart(session:'Session') -> 'None':
    _Console.reporter = session.config.pluginmanager.get_plugin(ModuleCtx.Reporter_Plugin_Name)

# ################################################################################################################################

def report(text:'str') -> 'None':
    """ Writes one line of progress to the console of a test target that loaded the plugin.
    """
    reporter = _Console.reporter

    if reporter:
        reporter.write_line(text)
        reporter.flush()

# ################################################################################################################################
# ################################################################################################################################

class WaitProgress:
    """ Reports a wait when it begins, every Wait_Report_Interval seconds while it lasts and when it ends.
    """
    def __init__(self, description:'str') -> 'None':
        self.description = description
        self.start_time  = time.monotonic()
        self.next_report = self.start_time + ModuleCtx.Wait_Report_Interval

        report(f'Waiting for {description}')

# ################################################################################################################################

    def update(self) -> 'None':
        """ Reports that the wait is still in progress, once each interval has passed.
        """
        now = time.monotonic()

        if now >= self.next_report:
            elapsed = now - self.start_time
            report(f'Still waiting for {self.description}, {elapsed:.0f} s elapsed')
            self.next_report = now + ModuleCtx.Wait_Report_Interval

# ################################################################################################################################

    def finish(self, text:'str') -> 'None':
        """ Reports the outcome of the wait together with how long it took.
        """
        elapsed = time.monotonic() - self.start_time
        report(f'{text} after {elapsed:.1f} s')

# ################################################################################################################################
# ################################################################################################################################
