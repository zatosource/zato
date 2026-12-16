# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple
from urllib.request import urlopen

sys.path.insert(0, os.path.dirname(__file__))

# pytest
import pytest

# Zato
from zato.common.test.conftest_base_pubsub import create_zato_server_fixture
from zato.common.test.reservation import PortInUse, start_on_reserved_port

# Local test helpers
from _config import TestConfig
from _imap_test_server import IMAPTestServer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    import logging
    from io import TextIOWrapper
    from zato.common.test.conftest_base_pubsub import SessionState
    from zato.common.typing_ import any_, anydict

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The purpose under which the HTTP port of the scheduler is reserved
    Scheduler_Port_Purpose = 'imap-scheduler-http'

    # What the scheduler logs before it exits when its HTTP port is taken
    Scheduler_Port_Taken_Error = 'Cannot bind HTTP query API'

    # The file that the output of the scheduler goes to
    Scheduler_Log_Path = '/tmp/zato-imap-scheduler-test-scheduler.log'

# ################################################################################################################################
# ################################################################################################################################

class SchedulerProcess(NamedTuple):
    """ A running scheduler and the file that its output goes to.
    """
    process: 'subprocess.Popen[bytes]'
    log_file: 'TextIOWrapper'

# ################################################################################################################################
# ################################################################################################################################

# Source code of the services that the tests point IMAP connections to. The first one records each message
# it receives in the evidence file and marks it as seen, the second one records messages without marking them
# so that the dispatch service's automatic ack can be observed, the third one records each attachment it receives,
# raising for filenames that contain the word "fail", and the fourth one always raises so that tests can confirm
# that messages are not marked as seen when the target service fails.
_test_services_template = '''# -*- coding: utf-8 -*-

# stdlib
from json import dumps

# Zato
from zato.server.service import Service

_evidence_file = '{evidence_file}'

class StoreIMAPMessage(Service):
    """ Records each IMAP message received on input and marks it as seen.
    """
    name = '{service_store_message}'

    def handle(self):

        # The dispatch service hands us the message object itself
        message = self.request.raw_request

        uid = message.uid.decode('utf-8')
        sent_from = message.data.sent_from[0]['email']
        body = message.data.body['plain'][0]

        line = dumps({{
            'uid': uid,
            'subject': message.data.subject,
            'sent_from': sent_from,
            'body': body,
        }})

        # Record the message first ..
        with open(_evidence_file, 'a') as evidence:
            _ = evidence.write(line + '\\n')

        # .. and mark it as seen only afterwards, so a failed write leaves it available for a retry.
        message.mark_seen()

class StoreIMAPMessageNoAck(Service):
    """ Records each IMAP message received on input without marking it as seen,
    which lets tests confirm that the dispatch service acks messages on its own.
    """
    name = '{service_store_message_no_ack}'

    def handle(self):

        # The dispatch service hands us the message object itself
        message = self.request.raw_request

        uid = message.uid.decode('utf-8')
        sent_from = message.data.sent_from[0]['email']
        body = message.data.body['plain'][0]

        line = dumps({{
            'uid': uid,
            'subject': message.data.subject,
            'sent_from': sent_from,
            'body': body,
        }})

        with open(_evidence_file, 'a') as evidence:
            _ = evidence.write(line + '\\n')

class StoreIMAPAttachment(Service):
    """ Records each IMAP attachment received on input, raising for filenames that contain the word "fail"
    so that tests can observe partial failures in the each-attachment mode.
    """
    name = '{service_store_attachment}'

    def handle(self):

        # The dispatch service hands us the attachment object itself
        attachment = self.request.raw_request

        if 'fail' in attachment.filename:
            raise Exception('This attachment is configured to fail in IMAP attachment tests')

        line = dumps({{
            'msg_uid': attachment.msg_uid.decode('utf-8'),
            'subject': attachment.subject,
            'filename': attachment.filename,
            'content_type': attachment.content_type,
            'size': attachment.size,
            'data': attachment.data.decode('utf-8'),
        }})

        with open(_evidence_file, 'a') as evidence:
            _ = evidence.write(line + '\\n')

class AlwaysRaiseIMAPMessage(Service):
    """ Fails on purpose, without marking the input message as seen.
    """
    name = '{service_always_raise}'

    def handle(self):
        raise Exception('This service always raises an error for IMAP message tests')
'''

# ################################################################################################################################
# ################################################################################################################################

def _build_config(
    state:'SessionState',
    logger:'logging.Logger',
    zato_bin:'str',
    server_port:'int',
    invoke_password:'str',
) -> 'anydict':

    # A directory for the evidence file and the generated source code of the test services
    work_directory = tempfile.mkdtemp(prefix='zato_imap_scheduler_work_')

    evidence_file = os.path.join(work_directory, 'imap-messages.jsonl')
    TestConfig.evidence_file = evidence_file

    # Render the test services with the evidence file path embedded ..
    source = _test_services_template.format(
        evidence_file=evidence_file,
        service_store_message=TestConfig.service_store_message,
        service_store_message_no_ack=TestConfig.service_store_message_no_ack,
        service_store_attachment=TestConfig.service_store_attachment,
        service_always_raise=TestConfig.service_always_raise,
    )

    # .. and write them out for the fixture to copy into the server's pickup directory.
    source_path = os.path.join(work_directory, 'imap_scheduler_test_services.py')

    with open(source_path, 'w') as source_file:
        _ = source_file.write(source)

    def _populate(
        host:'str',
        server_port:'int',
        invoke_password:'str',
        server_directory:'str',
        zato_bin:'str',
    ) -> 'None':
        TestConfig.host = host
        TestConfig.server_port = server_port
        TestConfig.invoke_password = invoke_password
        TestConfig.server_directory = server_directory

    out:'anydict' = {
        'placeholders': {},
        'populate_callback': _populate,
        'hot_deploy_sources': [source_path],
    }

    return out

# ################################################################################################################################
# ################################################################################################################################

zato_server = create_zato_server_fixture(
    logger_name='zato.test.email_imap_scheduler.conftest',
    server_log_copy_name='server-logs-email-imap-scheduler.txt',
    template_path='',
    quickstart_prefix='zato_imap_scheduler_qs_',
    extra_server_env={},
    patch_server_conf_bind=True,
    build_config_callback=_build_config,
)

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def imap_test_server() -> 'any_':
    server = IMAPTestServer()
    server.start()
    yield server
    server.stop()

# ################################################################################################################################
# ################################################################################################################################

def _is_scheduler_port_taken() -> 'bool':
    """ Returns whether the output of the scheduler reports that its HTTP port was taken.
    """
    with open(ModuleCtx.Scheduler_Log_Path) as log_file:
        output = log_file.read()

    out = ModuleCtx.Scheduler_Port_Taken_Error in output
    return out

# ################################################################################################################################

@pytest.fixture(scope='session')
def scheduler_process(zato_server:'any_') -> 'any_':
    """ Starts the Rust scheduler binary on a reserved HTTP port for tests whose schedules the scheduler itself is to fire.
    It depends on the server fixture so that it starts only after quickstart wiped the Redis keys.
    """

    # The scheduler starts the same way zato start <scheduler-dir> does it
    zato_base = os.environ['ZATO_TEST_BASE_DIR']
    binary = os.path.join(zato_base, 'code', 'bin', '_zato_scheduler')

    environment = os.environ.copy()
    _ = environment.setdefault('Zato_Scheduler_Redis_Host', 'localhost')
    _ = environment.setdefault('Zato_Scheduler_Redis_Port', '6379')
    _ = environment.setdefault('Zato_Scheduler_Redis_Password', '')
    _ = environment.setdefault('Zato_Scheduler_Log_Level', 'info')

    def start(port:'int') -> 'SchedulerProcess':

        environment['Zato_Scheduler_HTTP_Port'] = str(port)
        metrics_url = f'http://127.0.0.1:{port}/metrics'

        log_file = open(ModuleCtx.Scheduler_Log_Path, 'w')

        process = subprocess.Popen([binary], env=environment, stdout=log_file, stderr=subprocess.STDOUT)

        # Wait until the scheduler's HTTP API is up, which means it is also consuming its command stream
        deadline = time.monotonic() + 30

        while time.monotonic() < deadline:

            # A scheduler whose HTTP port is taken exits at once and is started again on another port.
            if process.poll() is not None:
                if _is_scheduler_port_taken():
                    log_file.close()
                    raise PortInUse(f'The scheduler could not bind port {port}')

            try:
                with urlopen(metrics_url, timeout=1) as response:
                    _ = response.read()
            except Exception:
                time.sleep(0.5)
                continue
            else:
                break

        out = SchedulerProcess(process, log_file)
        return out

    started = start_on_reserved_port(ModuleCtx.Scheduler_Port_Purpose, start)
    scheduler = started.result

    yield scheduler.process

    scheduler.process.kill()
    _ = scheduler.process.wait()
    scheduler.log_file.close()

    started.reservation.release()

# ################################################################################################################################
# ################################################################################################################################
