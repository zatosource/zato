# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import subprocess
import sys

# Zato
from zato.common.test.pubsub_database import ModuleCtx as DatabaseModuleCtx, PubSubDBMode

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import stranydict, strlist

# ################################################################################################################################
# ################################################################################################################################

# The root of the 4.1 tree, five levels above this file
_base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..'))

# The Python interpreter of the Zato virtualenv
_python = os.path.join(_base_dir, 'code', 'bin', 'python')

# The Playwright test files that exercise the audit log through the dashboard
_ui_test_files = (
    'test_pubsub_audit_log.py',
    'test_rest_channel_audit_log.py',
    'test_soap_channel_audit_log.py',
    'test_rest_outconn_audit_log.py',
    'test_soap_outconn_audit_log.py',
    'test_email_imap_audit_log.py',
    'test_rest_channel_internal.py',
)

# Where the Playwright test files live
_ui_test_dir = os.path.join(_base_dir, 'code', 'tests', 'python', 'zato-dashboard', 'playwright_')

# The pytest cache directory for the matrix runs
_cache_dir = os.path.join(_base_dir, 'code', 'tests', '.pytest_cache_audit_log_ui')

# The database modes the tests run against here - plain PostgreSQL is the mode of the Playwright suite itself,
# which runs these files as well
_modes = (PubSubDBMode.PostgreSQL_TLS,)

# ################################################################################################################################
# ################################################################################################################################

def _run_ui_tests(env:'stranydict') -> 'int':
    """ Runs all the audit log Playwright test files, returning the pytest exit code.
    """
    command:'strlist' = [_python, '-m', 'pytest']

    for name in _ui_test_files:
        command.append(os.path.join(_ui_test_dir, name))

    command.extend(['-v', '-s', '-o', f'cache_dir={_cache_dir}'])

    result = subprocess.run(command, cwd=_base_dir, env=env, check=False)

    out = result.returncode
    return out

# ################################################################################################################################

def main() -> 'None':
    """ Runs the audit log tests of the Dashboard against each database mode of the matrix.
    Each test process starts the PostgreSQL server of the mode that Zato_Test_PubSub_DB_Mode selects,
    and the server and the Dashboard of the tests inherit the Zato_Database_* variables of that database.
    """
    failed:'strlist' = []

    for mode in _modes:

        print(f'Audit log matrix: running against {mode}', flush=True)

        env = dict(os.environ)
        env['ZATO_TEST_BASE_DIR'] = _base_dir
        env[DatabaseModuleCtx.Env_Mode] = mode

        # The tests start a server and a Dashboard of their own
        ui_return_code = _run_ui_tests(env)

        if ui_return_code:
            failed.append(f'{mode} (ui)')
            print(f'Audit log matrix: {mode} UI tests failed with code {ui_return_code}', flush=True)

    if failed:
        failed_names = ', '.join(failed)
        print(f'Audit log matrix: failed modes: {failed_names}', flush=True)
        sys.exit(1)

    print('Audit log matrix: all modes passed', flush=True)

# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
