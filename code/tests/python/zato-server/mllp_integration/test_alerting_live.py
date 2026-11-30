# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import socketserver
import threading
import time

# SQLAlchemy
from sqlalchemy import select

# Zato
from zato.common.api import Alerting
from zato.common.alerting.names import get_notification_conn_name
from zato.common.audit_log.api import AuditEvent
from zato.common.audit_log.common import alert_table

# Zato - test helpers
from conftest import wait_for_port_open
from live_environment.audit import new_database_engine
from test_mllp_audit import _build_adt_a01, _send_and_receive, _wait_for_events

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, strlist, strstrdict
    any_ = any_
    anylist = anylist
    strlist = strlist
    strstrdict = strstrdict

# ################################################################################################################################
# ################################################################################################################################

_connection_type_channel = 'channel-hl7-mllp'
_generic_service_name    = 'zato.generic.connection'
_smtp_service_name       = 'zato.email.smtp'

# The names of everything this module creates
_channel_name      = 'test-alerting-accept'
_error_channel_name = 'test-alerting-error'
_rule_name         = 'test_alerting_error_rate'

# What the server logs for each message whose service on the error channel raised
_error_channel_record = f'Service callback error for message on channel `{_error_channel_name}`'

# The MSH-3 value routing messages to the error channel
_error_sender_application = 'ALERTING_ERROR_SYSTEM'

# Who the alert emails go to and who they come from
_alert_addresses = ['ops@example.com']
_alert_from      = 'alerts@example.com'

# The one rule the test publishes into the alerts ruleset - it watches the error
# channel and replaces the seeded defaults for the duration of the test, so no
# default rule fires alongside it about the very same traffic.
_rule_text = f"""
rule
    {_rule_name}
docs
    Watches the error channel for the live alerting test.
when
    alert.object_name is '{_error_channel_name}' and
    alert.error_rate is at least 0.4
then
    outcome.action = 'email'
    outcome.addresses = '{_alert_addresses[0]}'
"""

# How long to wait for routes and connection pools to settle after a create call
_settle_seconds = 1

# How long to wait for the captured email to arrive
_email_wait_seconds = 5.0

# ################################################################################################################################
# ################################################################################################################################

def _start_smtp_capture() -> 'tuple':
    """ Starts an SMTP server that captures every message body it receives.
    Returns (port, server, messages) - the caller invokes server.shutdown().
    """

    messages:'strlist' = []

    class _SMTPHandler(socketserver.StreamRequestHandler):

        def _send(self, line:'str') -> 'None':
            _ = self.wfile.write((line + '\r\n').encode('ascii'))

        def handle(self) -> 'None':
            self._send('220 alerting-capture ESMTP')

            in_data = False
            data_lines:'strlist' = []

            while True:
                line = self.rfile.readline()
                if not line:
                    break
                text = line.decode('utf-8', 'replace').rstrip('\r\n')

                if in_data:

                    # The message body ends with a lone dot
                    if text == '.':
                        in_data = False
                        messages.append('\n'.join(data_lines))
                        data_lines = []
                        self._send('250 OK message accepted')
                    else:
                        data_lines.append(text)
                    continue

                verb = text.split(' ')[0].upper()

                if verb in ('EHLO', 'HELO'):
                    self._send('250-alerting-capture')
                    self._send('250 AUTH PLAIN LOGIN')
                elif verb == 'AUTH':
                    self._send('235 Authentication successful')
                elif verb in ('MAIL', 'RCPT', 'NOOP', 'RSET'):
                    self._send('250 OK')
                elif verb == 'DATA':
                    in_data = True
                    self._send('354 End data with <CR><LF>.<CR><LF>')
                elif verb == 'QUIT':
                    self._send('221 Bye')
                    break
                else:
                    self._send('250 OK')

    class _ThreadingTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    server = _ThreadingTCPServer(('127.0.0.1', 0), _SMTPHandler)
    port = server.server_address[1]

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    out = port, server, messages
    return out

# ################################################################################################################################

def _get_alerts(database_env:'strstrdict', rule_name:'str') -> 'anylist':
    """ Returns the alert rows one rule raised, oldest first, each as a dict.
    """

    engine = new_database_engine(database_env)

    query = select(alert_table)
    query = query.where(alert_table.c.rule_name == rule_name)
    query = query.order_by(alert_table.c.id)

    out:'anylist' = []

    with engine.connect() as connection:
        for row in connection.execute(query):
            out.append(dict(row._mapping))

    engine.dispose()
    return out

# ################################################################################################################################

def _wait_for_messages(messages:'strlist', expected_count:'int') -> 'None':
    """ Polls until the SMTP capture received the expected number of messages.
    """

    deadline = time.monotonic() + _email_wait_seconds

    while time.monotonic() < deadline:
        if len(messages) >= expected_count:
            return
        time.sleep(0.1)

# ################################################################################################################################

def _get_smtp_conn(zato_client:'any_', name:'str') -> 'any_':
    """ Returns the SMTP connection of the given name - the seeded notification
    connection always exists, so not finding it is an error of its own.
    """

    data, _ = zato_client.get_list(f'{_smtp_service_name}.get-list')

    for item in data:
        if item['name'] == name:
            return item

    raise Exception(f'SMTP connection `{name}` not found')

# ################################################################################################################################

def _set_notification_smtp_conn(zato_client:'any_', host:'str', port:'int', is_active:'bool') -> 'None':
    """ Points the seeded notification SMTP connection - the one the alerting sweep
    delivers through - at the given address, active or not.
    """

    conn_name = get_notification_conn_name()
    item = _get_smtp_conn(zato_client, conn_name)

    _ = zato_client.invoke(f'{_smtp_service_name}.edit', {
        'id': item['id'],
        'name': conn_name,
        'is_active': is_active,
        'host': host,
        'port': port,
        'timeout': 30,
        'is_debug': False,
        'mode': 'plain',
        'needs_tls_verify': False,
        'ping_address': _alert_addresses[0],
        'username': 'alerts-test',
    })

# ################################################################################################################################
# ################################################################################################################################

class TestAlertingLive:
    """ Live tests for scheduler-driven alerting - the sweep job exists by default,
    a rule published into the rule engine's alerts ruleset matches the facts the
    collectors measure over real seeded traffic, and the dispatched email
    is captured by a local SMTP server.
    """

    channel_id:'int' = 0
    error_channel_id:'int' = 0
    smtp_conn_edited:'bool' = False

# ################################################################################################################################

    def test_01_sweep_job_exists_by_default(self, zato_client:'any_') -> 'None':
        """ The server created the alerting job on boot - scheduler-driven means
        the job invokes the sweep service on its interval with no setup at all.
        """

        job = zato_client.invoke('zato.scheduler.job.get-by-name', {'name': Alerting.Job_Name})

        assert job['name'] == Alerting.Job_Name, job
        assert job['service_name'] == Alerting.Service, job
        assert job['is_active'] is True, job
        assert job['minutes'] == Alerting.Job_Interval_Minutes, job

# ################################################################################################################################

    def test_02_create_channels_and_seed_traffic(
        self,
        zato_client:'any_',
        zato_server:'dict',
        mllp_port:'int',
        expected_server_records:'strlist',
        ) -> 'None':
        """ Creates an audited accept route and an audited error route, then sends
        real MLLP traffic through both - the error channel accumulates the error
        outcomes the error-rate collector will notice.
        """
        database_env = zato_server['database_env']

        expected_server_records.append(_error_channel_record)

        # The audited default route - healthy traffic
        response = zato_client.create(
            f'{_generic_service_name}.create',
            name=_channel_name,
            type_=_connection_type_channel,
            is_active=True,
            is_internal=False,
            is_channel=True,
            is_outconn=False,
            service='test.hl7.mllp.accept',
            is_default=True,
            pool_size=1,
            is_audit_log_active=True,
        )

        assert 'id' in response
        self.__class__.channel_id = response['id']

        # The audited error route - its service always raises
        response = zato_client.create(
            f'{_generic_service_name}.create',
            name=_error_channel_name,
            type_=_connection_type_channel,
            is_active=True,
            is_internal=False,
            is_channel=True,
            is_outconn=False,
            service='test.hl7.mllp.error',
            msh3_sending_app=_error_sender_application,
            pool_size=1,
            is_audit_log_active=True,
        )

        assert 'id' in response
        self.__class__.error_channel_id = response['id']

        wait_for_port_open(mllp_port)

        # The routes settle asynchronously after the create calls return
        time.sleep(_settle_seconds)

        # One healthy message and two erroring ones - the error channel's
        # share of error outcomes lands well above the rule's threshold
        message_bytes = _build_adt_a01('ALERT-OK-001')
        ack_bytes = _send_and_receive('127.0.0.1', mllp_port, message_bytes)
        assert b'MSA|AA|ALERT-OK-001' in ack_bytes

        for control_id in ('ALERT-ERR-001', 'ALERT-ERR-002'):
            message_bytes = _build_adt_a01(control_id, sender_application=_error_sender_application)
            ack_bytes = _send_and_receive('127.0.0.1', mllp_port, message_bytes)
            assert b'MSA|AR|' in ack_bytes

        # The error outcomes are in the audit trail for the collector to find
        ack_events = _wait_for_events(database_env, _error_channel_name, 2, AuditEvent.Ack_Sent)
        assert len(ack_events) == 2, ack_events

# ################################################################################################################################

    def test_03_sweep_raises_dispatches_and_deduplicates(
        self,
        zato_client:'any_',
        zato_server:'dict',
        ) -> 'None':
        """ The sweep service - what the scheduler job invokes - collects the seeded
        error rate, raises an alert, sends the email through the configured SMTP
        connection, and a second sweep only increments the count.
        """
        database_env = zato_server['database_env']

        smtp_port, smtp_server, messages = _start_smtp_capture()

        try:

            # The sweep delivers through the seeded notification connection, which ships
            # inactive with placeholder details - point it at the capture and activate it
            _set_notification_smtp_conn(zato_client, '127.0.0.1', smtp_port, True)
            self.__class__.smtp_conn_edited = True

            # The rule watching the error channel, published into the rule engine's
            # alerts ruleset - it replaces the seeded defaults for the test's duration
            response = zato_client.invoke('test.alerting.rule.save', {'text': _rule_text})

            assert response['is_ok'], response

            # The connection pool settles asynchronously after the create call
            time.sleep(_settle_seconds)

            # The first sweep - exactly what the scheduler job invokes on its interval
            _ = zato_client.invoke(Alerting.Service, {
                Alerting.Extra_From: _alert_from,
            })

            # The alert was raised and dispatched ..
            alerts = _get_alerts(database_env, _rule_name)

            assert len(alerts) == 1, alerts
            alert = alerts[0]

            assert alert['object_name'] == _error_channel_name, alert
            assert alert['kind'] == _rule_name, alert
            assert alert['count'] == 1, alert
            assert 'error rate' in alert['message'], alert

            # .. every occurrence is an alert-raised audit event ..
            raised_events = _wait_for_events(database_env, _error_channel_name, 1, AuditEvent.Alert_Raised)
            assert len(raised_events) == 1, raised_events

            # .. and the email went out through the captured SMTP connection.
            _wait_for_messages(messages, 1)
            assert len(messages) == 1, messages

            # Long headers arrive folded - unfolding makes the content assertable
            email_text = messages[0].replace('\n ', ' ')
            assert 'error rate' in email_text, email_text
            assert _error_channel_name in email_text, email_text
            assert _alert_addresses[0] in email_text, email_text

            # The second sweep, still inside the dedup window, only counts -
            # the alert's count grows and no second email goes out
            _ = zato_client.invoke(Alerting.Service, {
                Alerting.Extra_From: _alert_from,
            })

            alerts = _get_alerts(database_env, _rule_name)

            assert len(alerts) == 1, alerts
            assert alerts[0]['count'] == 2, alerts

            # Every occurrence lands in the audit trail, deduplicated or not
            raised_events = _wait_for_events(database_env, _error_channel_name, 2, AuditEvent.Alert_Raised)
            assert len(raised_events) == 2, raised_events

            # The dispatch itself was suppressed
            assert len(messages) == 1, messages

        finally:
            smtp_server.shutdown()
            smtp_server.server_close()

# ################################################################################################################################

    def test_04_cleanup(self, zato_client:'any_') -> 'None':
        """ Deletes everything this module created, so the other test modules
        start from the same clean slate as before.
        """

        response = zato_client.invoke('test.alerting.rule.delete', {})
        assert response['is_ok'], response

        # The seeded notification connection goes back to being inactive
        if self.__class__.smtp_conn_edited:
            _set_notification_smtp_conn(zato_client, '127.0.0.1', 25, False)

        for connection_id in (
            self.__class__.channel_id,
            self.__class__.error_channel_id,
        ):
            if connection_id:
                _ = zato_client.delete(f'{_generic_service_name}.delete', id=connection_id)

# ################################################################################################################################
# ################################################################################################################################
