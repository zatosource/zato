# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import json
import logging
import os
import threading
import time
import uuid
from http.client import OK
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event
from typing import NamedTuple

# Zato
from zato.common.test.http_server import ClientDisconnectServer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist

# ################################################################################################################################
# ################################################################################################################################

anydict_list  = list['anydict']
receiver_list = list['WebhookReceiver']

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger('zato.test.pubsub_push.receiver')

# ################################################################################################################################
# ################################################################################################################################

_Mode_Accept     = 'accept'
_Mode_Reject_503 = 'reject_503'
_Mode_Hang       = 'hang'
_Mode_Gate       = 'gate'

# How long the delivered file count has to stay unchanged before receivers count as quiet
# and for how long we keep observing them at most.
_Quiet_Settle_Time = 1.0
_Quiet_Timeout     = 15.0

# The address that a receiver listens on unless it is given another one
Default_Host = '127.0.0.1'

# The headers that identify each copy of a pushed message, and the file in which each request is recorded.
_Header_Msg_ID           = 'X-Zato-Msg-ID'
_Header_Delivery_Attempt = 'X-Zato-Delivery-Attempt'

# The key of the ID of a message in each envelope of a push of several messages
_Envelope_Msg_ID = 'msg_id'
_Request_Records_File    = 'requests.jsonl'

# The number of digits of the arrival time that opens the name of each delivered message file,
# so that the order of the names is the order in which the messages arrived.
_File_Name_Time_Width = 20

# ################################################################################################################################
# ################################################################################################################################

class EvaluationResult(NamedTuple):
    status_code: int
    should_persist: bool

# ################################################################################################################################
# ################################################################################################################################

class ReceiverBehavior:
    """ Controls how the receiver responds to incoming requests.
    """

    def __init__(self) -> 'None':
        self.mode:'str' = _Mode_Accept
        self.hang_seconds:'float' = 0.0
        self.reject_count:'int' = 0
        self.auto_recover_after:'int' = 0
        self.rejected_bodies:'anylist' = []
        self.request_arrived = Event()
        self.gate_released = Event()
        self.response_sent = Event()
        self._lock = threading.Lock()

# ################################################################################################################################

    def reset(self) -> 'None':
        """ Resets the behavior to accept mode with all counters cleared.
        """
        with self._lock:
            self.mode = _Mode_Accept
            self.hang_seconds = 0.0
            self.reject_count = 0
            self.auto_recover_after = 0
            self.rejected_bodies = []

# ################################################################################################################################

    def set_accept(self) -> 'None':
        """ Switches to accept mode.
        """
        with self._lock:
            self.mode = _Mode_Accept

# ################################################################################################################################

    def set_reject_503(self, auto_recover_after:'int'=0) -> 'None':
        """ Switches to reject mode, optionally auto-recovering after N rejections.
        """
        with self._lock:
            self.mode = _Mode_Reject_503
            self.reject_count = 0
            self.auto_recover_after = auto_recover_after
            self.rejected_bodies = []

# ################################################################################################################################

    def set_hang(self, seconds:'float') -> 'None':
        """ Switches to hang mode with the given delay.
        """
        with self._lock:
            self.mode = _Mode_Hang
            self.hang_seconds = seconds

# ################################################################################################################################

    def set_gate(self) -> 'None':
        """ Switches to gate mode, in which the next request is held until the gate is released
        and every request after it is accepted.
        """
        with self._lock:
            self.mode = _Mode_Gate
            self.request_arrived.clear()
            self.gate_released.clear()
            self.response_sent.clear()

# ################################################################################################################################

    def evaluate(self, body:'bytes') -> 'EvaluationResult':
        """ Returns an EvaluationResult for the current request.
        """
        with self._lock:

            if self.mode == _Mode_Accept:
                out = EvaluationResult(status_code=200, should_persist=True)
                return out

            if self.mode == _Mode_Reject_503:
                self.reject_count += 1
                self.rejected_bodies.append(body)

                if self.auto_recover_after > 0:
                    if self.reject_count >= self.auto_recover_after:
                        self.mode = _Mode_Accept

                out = EvaluationResult(status_code=503, should_persist=False)
                return out

            is_gated = self.mode == _Mode_Gate

            # .. only the first request is held, which is why the mode reverts before the gate opens ..
            if is_gated:
                self.mode = _Mode_Accept

            # .. otherwise, mode is hang - capture the delay while under lock ..
            delay = self.hang_seconds

        # .. a held request waits outside the lock until the gate is released ..
        if is_gated:
            self.request_arrived.set()
            _ = self.gate_released.wait()

            out = EvaluationResult(status_code=200, should_persist=True)
            return out

        # .. sleep outside the lock so other threads are not blocked ..
        time.sleep(delay)

        out = EvaluationResult(status_code=200, should_persist=True)
        return out

# ################################################################################################################################
# ################################################################################################################################

class _WebhookHTTPServer(ClientDisconnectServer, HTTPServer):
    """ HTTPServer subclass that carries the behavior, output directory, and delivery event.
    """

    def __init__(self, address:'tuple[str, int]', handler:'type', behavior:'ReceiverBehavior',
        output_directory:'str', delivery_event:'Event') -> 'None':
        super().__init__(address, handler)
        self.behavior = behavior
        self.output_directory = output_directory
        self.delivery_event = delivery_event

# ################################################################################################################################
# ################################################################################################################################

class _RequestHandler(BaseHTTPRequestHandler):
    """ Handles incoming webhook POST requests.
    """

    server: '_WebhookHTTPServer'

    def log_message(self, format:'str', *arguments:'any_') -> 'None':
        """ Routes HTTP server log messages through the module logger.
        """
        message = format % arguments
        logger.debug('[HTTP] %s', message)

# ################################################################################################################################

    def _record_request(self, status_code:'int') -> 'None':
        """ Appends the identifier, the attempt number and the time of one request to the request records.
        Requests that are not pub/sub deliveries carry neither header.
        """
        msg_id = self.headers.get(_Header_Msg_ID)
        if msg_id is None:
            msg_id = ''

        attempt = self.headers.get(_Header_Delivery_Attempt)
        if attempt is None:
            attempt = '0'

        record = {
            'msg_id': msg_id,
            'delivery_attempt': int(attempt),
            'status_code': status_code,
            'time': time.time(),
        }

        line = json.dumps(record) + '\n'
        records_path = os.path.join(self.server.output_directory, _Request_Records_File)

        with open(records_path, 'a') as records_file:
            _ = records_file.write(line)

# ################################################################################################################################

    def do_POST(self) -> 'None': # noqa: N802
        """ Handles a POST request from a Zato push delivery.
        """

        # Read the request body ..
        content_length_header = self.headers.get('Content-Length')
        if content_length_header is None:
            content_length_header = '0'
        content_length = int(content_length_header)
        body = self.rfile.read(content_length)

        logger.debug('Received POST %s (%d bytes)', self.path, content_length)

        # .. evaluate the behavior ..
        behavior = self.server.behavior
        result = behavior.evaluate(body)

        logger.debug('Evaluated -> status_code=%d, should_persist=%s', result.status_code, result.should_persist)

        # .. record the request, by which a test accounts for each repeated copy of a message ..
        self._record_request(result.status_code)

        # .. if we should persist, write the payload to disk ..
        if result.should_persist:
            output_directory = self.server.output_directory
            unique_id = uuid.uuid4()
            hex_string = unique_id.hex
            arrival_time = time.monotonic_ns()
            file_name = f'{arrival_time:0{_File_Name_Time_Width}d}-{hex_string}.json'
            file_path = os.path.join(output_directory, file_name)

            # Write to a temporary name first and rename atomically - readers polling
            # the directory must never see a half-written .json file, otherwise they
            # count a delivery whose content they then skip as incomplete.
            temporary_path = file_path + '.tmp'

            with open(temporary_path, 'wb') as output_file:
                _ = output_file.write(body)

            os.rename(temporary_path, file_path)

            logger.debug('Persisted payload to %s', file_path)

            # .. signal that a delivery arrived ..
            delivery_event = self.server.delivery_event
            _ = delivery_event.set()

        # .. an accepted push of several messages, a JSON list of their envelopes, is answered with the IDs of all of them ..
        if result.status_code == OK and body.startswith(b'['):
            envelopes = json.loads(body)
            accepted = [envelope[_Envelope_Msg_ID] for envelope in envelopes]
            response_body = json.dumps(accepted).encode('utf8')
            content_type = 'application/json'

        # .. while any other request is answered with no body ..
        else:
            response_body = b''
            content_type = 'text/plain'

        # .. send the response ..
        self.send_response(result.status_code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(response_body)))
        self.end_headers()
        _ = self.wfile.write(response_body)

        # .. and signal that it was written to the connection.
        behavior.response_sent.set()

# ################################################################################################################################
# ################################################################################################################################

class WebhookReceiver:
    """ An HTTP receiver that runs in a background thread.
    """

    def __init__(self, port:'int', output_directory:'str', expected_path:'str'='', host:'str'=Default_Host) -> 'None':
        self.host = host
        self.port = port
        self.output_directory = output_directory
        self.expected_path = expected_path
        self.behavior = ReceiverBehavior()
        self._server:'_WebhookHTTPServer | None' = None
        self._thread:'threading.Thread | None' = None
        self._delivery_event = threading.Event()

# ################################################################################################################################

    def start(self) -> 'None':
        """ Starts the HTTP server in a daemon thread.
        """
        os.makedirs(self.output_directory, exist_ok=True)

        address = (self.host, self.port)
        server = _WebhookHTTPServer(address, _RequestHandler, self.behavior, self.output_directory, self._delivery_event)

        self._server = server

        # A receiver that is stopped and started again runs under the same thread name as before
        thread = threading.Thread(target=server.serve_forever, name=f'receiver-{self.port}', daemon=True)
        thread.start()
        self._thread = thread

        logger.info('Receiver started on port %d, output -> %s', self.port, self.output_directory)

# ################################################################################################################################

    def stop(self) -> 'None':
        """ Shuts down the HTTP server.
        """
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            self._thread = None
            logger.info('Receiver stopped on port %d', self.port)

# ################################################################################################################################

    def restart(self) -> 'None':
        """ Restarts the receiver on the same port.
        """
        logger.info('Restarting receiver on port %d', self.port)
        self.stop()
        self.start()

# ################################################################################################################################

    def get_delivered_messages(self) -> 'anydict_list':
        """ Returns all delivered message payloads from disk, in the order of their arrival.
        """
        out:'anydict_list' = []

        file_names = sorted(os.listdir(self.output_directory))

        for file_name in file_names:
            if not file_name.endswith('.json'):
                continue

            file_path = os.path.join(self.output_directory, file_name)

            with open(file_path, 'r') as input_file:
                content = input_file.read()

            # .. skip files that are still being written ..
            if not content:
                continue

            parsed = json.loads(content)
            out.append(parsed)

        logger.info('Read %d delivered messages from %s', len(out), self.output_directory)

        return out

# ################################################################################################################################

    def get_request_records(self) -> 'anydict_list':
        """ Returns every request received, in the order of arrival, with its msg_id, attempt number,
        status code and time.
        """
        out:'anydict_list' = []

        records_path = os.path.join(self.output_directory, _Request_Records_File)

        if not os.path.exists(records_path):
            return out

        with open(records_path) as records_file:
            for line in records_file:
                out.append(json.loads(line))

        return out

# ################################################################################################################################

    def clear_output(self) -> 'None':
        """ Removes all delivered message files from the output directory.
        """
        file_names = os.listdir(self.output_directory)

        for file_name in file_names:
            file_path = os.path.join(self.output_directory, file_name)
            if os.path.isfile(file_path):
                os.remove(file_path)

        logger.debug('Cleared output directory %s', self.output_directory)

# ################################################################################################################################

    def delivered_count(self) -> 'int':
        """ Returns the number of delivered message files.
        """
        count = 0

        for file_name in os.listdir(self.output_directory):
            if file_name.endswith('.json'):
                count += 1

        return count

# ################################################################################################################################

    def wait_for_delivery(self, expected_count:'int'=1, timeout:'float'=30.0) -> 'anydict_list':
        """ Blocks until at least expected_count messages have been delivered, then returns them.
        """
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            # Count the parsed messages, not the files - the two must never diverge,
            # otherwise a file observed mid-write satisfies the count while the parsed
            # list comes back one message short.
            out = self.get_delivered_messages()
            if len(out) >= expected_count:
                return out

            # .. wait for the next delivery signal, then recheck ..
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            _ = self._delivery_event.wait(timeout=min(remaining, 1.0))
            self._delivery_event.clear()

        out = self.get_delivered_messages()
        return out

# ################################################################################################################################
# ################################################################################################################################

def wait_until_receivers_quiet(
    receivers:'receiver_list',
    settle_time:'float'=_Quiet_Settle_Time,
    timeout:'float'=_Quiet_Timeout,
    ) -> 'None':
    """ Blocks until no new message has been delivered to any of the receivers for settle_time seconds.
    """
    deadline = time.monotonic() + timeout

    # A count no observation can match, so we always sleep at least once - a delivery
    # the server already accepted may not have reached its receiver yet.
    previous_count = -1
    is_quiet = False

    while time.monotonic() < deadline:

        current_count = 0

        for receiver in receivers:
            current_count += receiver.delivered_count()

        # .. two consecutive observations agreeing mean nothing else is in flight ..
        if current_count == previous_count:
            is_quiet = True
            break

        previous_count = current_count
        time.sleep(settle_time)

    if not is_quiet:
        logger.info('Receivers still receiving after %s seconds, last count -> %d', timeout, previous_count)

# ################################################################################################################################
# ################################################################################################################################
