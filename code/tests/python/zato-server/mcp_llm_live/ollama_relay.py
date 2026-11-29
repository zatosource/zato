# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import errno
import json
import threading
import time
from functools import cache
from http.client import OK
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# requests
import requests

# Zato
from zato.common.test.reservation import PortInUse, start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.test.reservation import PortReservation
    from zato.common.typing_ import any_, anydict, floatnone, stranydict

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The address the relay listens on and the purpose of its port reservation
    Host = '127.0.0.1'
    Port_Purpose = 'Ollama streaming relay'

    # The OpenAI-compatible path of chat completions, the only requests the relay streams
    Chat_Completions_Suffix = '/chat/completions'

    # The framing of server-sent events in a streamed chat completion
    Data_Prefix = b'data: '
    Done_Marker = b'[DONE]'

    # The headers of a request that are forwarded to Ollama
    Forwarded_Headers = ('Content-Type', 'Authorization')

    # The prefix of every line the relay prints
    Log_Prefix = '[OLLAMA]'

    # A partial line longer than this is printed before its newline arrives, in characters
    Line_Width = 160

    # How long the model may produce nothing before the relay reports that it is still waiting, in seconds
    Wait_Report_Interval = 10.0

    # The connect and read timeouts of the requests to Ollama, in seconds - the read timeout is longer
    # than the timeout of the LLM connections of the suites, so the server always gives up first
    Connect_Timeout = 30
    Read_Timeout = 900

# ################################################################################################################################
# ################################################################################################################################

class _TokenPrinter:
    """ Prints the tokens of one chat completion as they arrive, a line at a time, and reports the periods
    in which the model produces nothing, such as the evaluation of the prompt before the first token.
    """

    def __init__(self, model:'str', prompt_size:'int') -> 'None':
        self.model = model
        self.prompt_size = prompt_size
        self.start_time = time.monotonic()
        self.last_print_time = self.start_time
        self.first_token_time:'floatnone' = None

        # The kind of the text in the buffer, either the reasoning of the model or its answer
        self.kind = ''
        self.buffer = ''

        self.lock = threading.Lock()
        self.is_done = threading.Event()
        self.wait_reporter = threading.Thread(target=self._report_waits, daemon=True)

# ################################################################################################################################

    def _print(self, text:'str') -> 'None':
        elapsed = time.monotonic() - self.start_time
        print(f'{ModuleCtx.Log_Prefix} {elapsed:6.1f}s {text}', flush=True)
        self.last_print_time = time.monotonic()

# ################################################################################################################################

    def _report_waits(self) -> 'None':

        while not self.is_done.wait(ModuleCtx.Wait_Report_Interval):

            with self.lock:

                silent_for = time.monotonic() - self.last_print_time
                if silent_for < ModuleCtx.Wait_Report_Interval:
                    continue

                if self.first_token_time is None:
                    self._print(f'waiting for the first token of `{self.model}`, prompt of {self.prompt_size} characters')
                else:
                    self._print(f'waiting for the next token of `{self.model}`')

# ################################################################################################################################

    def start(self) -> 'None':
        self._print(f'sent a prompt of {self.prompt_size} characters to `{self.model}`')
        self.wait_reporter.start()

# ################################################################################################################################

    def _flush_line(self, line:'str') -> 'None':
        self._print(f'{self.kind} | {line}')

# ################################################################################################################################

    def add(self, kind:'str', text:'str') -> 'None':
        """ Adds the text of one token, printing each line of the buffer that is complete or longer than a line may be.
        """
        with self.lock:

            # The first token of the reply ..
            if self.first_token_time is None:
                self.first_token_time = time.monotonic()
                self._print(f'first token after {self.first_token_time - self.start_time:.1f}s')

            # .. a change from the reasoning to the answer ends the line of the reasoning ..
            if kind != self.kind:
                if self.buffer:
                    self._flush_line(self.buffer)
                    self.buffer = ''
                self.kind = kind

            self.buffer += text

            # .. each complete line is printed ..
            while '\n' in self.buffer:
                line, self.buffer = self.buffer.split('\n', 1)
                self._flush_line(line)

            # .. and so is a line that has not ended yet but is already long.
            if len(self.buffer) >= ModuleCtx.Line_Width:
                self._flush_line(self.buffer)
                self.buffer = ''

# ################################################################################################################################

    def finish(self, summary:'str') -> 'None':
        self.is_done.set()

        with self.lock:
            if self.buffer:
                self._flush_line(self.buffer)
                self.buffer = ''
            self._print(summary)

# ################################################################################################################################
# ################################################################################################################################

class _Handler(BaseHTTPRequestHandler):
    """ Forwards each request to Ollama. A chat completion is requested from Ollama as a stream, whose tokens
    are printed as they arrive and assembled into the response the client asked for.
    """
    server:'_Server'

    def _read_body(self) -> 'bytes':
        length = int(self.headers['Content-Length'])
        out = self.rfile.read(length)
        return out

# ################################################################################################################################

    def _get_forwarded_headers(self) -> 'stranydict':
        out:'stranydict' = {}

        for name in ModuleCtx.Forwarded_Headers:
            value = self.headers[name]
            if value is not None:
                out[name] = value

        return out

# ################################################################################################################################

    def _send(self, status:'int', body:'bytes', content_type:'str') -> 'None':
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)

# ################################################################################################################################

    def _forward(self, body:'bytes | None') -> 'None':
        """ Forwards a request other than a chat completion to Ollama and returns its response unchanged.
        """
        url = self.server.target_url + self.path
        headers = self._get_forwarded_headers()
        timeout = (ModuleCtx.Connect_Timeout, ModuleCtx.Read_Timeout)

        response = requests.request(self.command, url, data=body, headers=headers, timeout=timeout)
        self._send(response.status_code, response.content, response.headers['Content-Type'])

# ################################################################################################################################

    def _stream_chat(self, raw_body:'bytes') -> 'None':
        """ Requests the chat completion from Ollama as a stream, prints its tokens and returns the whole completion.
        """
        url = self.server.target_url + self.path
        headers = self._get_forwarded_headers()
        timeout = (ModuleCtx.Connect_Timeout, ModuleCtx.Read_Timeout)

        request_body = json.loads(raw_body)
        request_body['stream'] = True
        request_body['stream_options'] = {'include_usage': True}

        prompt_size = sum(len(message['content']) for message in request_body['messages'])
        printer = _TokenPrinter(request_body['model'], prompt_size)
        printer.start()

        first_chunk:'anydict' = {}
        content = ''
        finish_reason = None
        usage:'anydict' = {}

        with requests.post(url, json=request_body, headers=headers, stream=True, timeout=timeout) as response:

            # An error of Ollama is returned to the client as it is ..
            if response.status_code != OK:
                printer.finish(f'request failed with HTTP {response.status_code} -> {response.text}')
                self._send(response.status_code, response.content, response.headers['Content-Type'])
                return

            # .. otherwise each event of the stream contains the next tokens ..
            for line in response.iter_lines():

                if not line.startswith(ModuleCtx.Data_Prefix):
                    continue

                payload = line[len(ModuleCtx.Data_Prefix):]

                if payload == ModuleCtx.Done_Marker:
                    break

                chunk = json.loads(payload)

                if not first_chunk:
                    first_chunk = chunk

                # .. the last event contains the token usage alone ..
                if 'usage' in chunk:
                    chunk_usage = chunk['usage']
                    if chunk_usage is not None:
                        usage = chunk_usage

                for choice in chunk['choices']:
                    delta = choice['delta']

                    # .. a reasoning model streams its reasoning before the answer ..
                    if 'reasoning' in delta:
                        printer.add('reasoning', delta['reasoning'])

                    if 'content' in delta:
                        token = delta['content']
                        if token:
                            printer.add('answer', token)
                            content += token

                    if choice['finish_reason'] is not None:
                        finish_reason = choice['finish_reason']

        printer.finish(f'done, {usage["prompt_tokens"]} prompt and {usage["completion_tokens"]} completion tokens, ' +
            f'finish reason `{finish_reason}`')

        # .. and the client receives the completion in the shape of a response that was not streamed.
        completion = {
            'id': first_chunk['id'],
            'object': 'chat.completion',
            'created': first_chunk['created'],
            'model': first_chunk['model'],
            'choices': [{
                'index': 0,
                'message': {'role': 'assistant', 'content': content},
                'finish_reason': finish_reason,
            }],
            'usage': usage,
        }

        body = json.dumps(completion).encode('utf8')
        self._send(OK, body, 'application/json')

# ################################################################################################################################

    def do_GET(self) -> 'None':
        self._forward(None)

# ################################################################################################################################

    def do_POST(self) -> 'None':
        body = self._read_body()

        if self.path.endswith(ModuleCtx.Chat_Completions_Suffix):
            self._stream_chat(body)
        else:
            self._forward(body)

# ################################################################################################################################

    def log_message(self, format:'str', *args:'any_') -> 'None':
        pass

# ################################################################################################################################
# ################################################################################################################################

class _Server(ThreadingHTTPServer):
    """ The HTTP server of the relay, which knows the base address of Ollama that it forwards to
    and keeps the reservation of its port.
    """
    daemon_threads = True
    target_url:'str'
    reservation:'PortReservation'

# ################################################################################################################################
# ################################################################################################################################

def _start_on_port(port:'int') -> '_Server':
    """ Binds the relay to the port, raising PortInUse when another process took it first.
    """
    try:
        out = _Server((ModuleCtx.Host, port), _Handler)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            raise PortInUse(f'Port {port} of the Ollama relay is in use') from e
        raise

    return out

# ################################################################################################################################

@cache
def ensure_relay(target_base_url:'str') -> 'str':
    """ Starts, once per process, the relay in front of the Ollama instance at the base address and returns
    the OpenAI-compatible address of the relay. The reservation of its port is held until the process exits.
    """
    started = start_on_reserved_port(ModuleCtx.Port_Purpose, _start_on_port)

    server = started.result
    server.target_url = target_base_url
    server.reservation = started.reservation

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    out = f'http://{ModuleCtx.Host}:{started.reservation.port}/v1'
    return out

# ################################################################################################################################
# ################################################################################################################################
