# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
import signal
import sys
from dataclasses import dataclass
from datetime import datetime
from http.client import INTERNAL_SERVER_ERROR, responses
from io import BytesIO
from itertools import chain
from time import monotonic
from traceback import format_exc
from urllib.parse import unquote_to_bytes

# gevent
import gevent

# Rust core
from zato_server_core.zato_server_core import HTTPServer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from logging import Logger
    from zato.common.typing_ import any_, anydict, anytuple, byteslist, callable_, strnone

# ################################################################################################################################
# ################################################################################################################################

header_pair      = tuple[str, str]
header_pair_list = list[header_pair]

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # Seconds that a kept-alive connection waits for the first bytes of its next request
    Idle_Timeout = 60.0

    # Seconds that a connection waits for each further read of a request in progress
    Read_Timeout = 30.0

    # Seconds that a stopped server waits for the requests in progress to complete
    Drain_Period = 30.0

    # Seconds between two checks of the requests in progress during the drain
    Drain_Poll_Interval = 0.1

    # The upper bound on the size of a single request, in bytes
    Max_Msg_Size = 100 * 1024 * 1024

    # The environ keys that do not depend on the request
    WSGI_Version     = (1, 0)
    WSGI_URL_Scheme  = 'http'
    WSGI_Script_Name = ''

    # PEP 3333 stores PATH_INFO as a string of the bytes of the decoded path
    Path_Info_Encoding = 'latin-1'

    # The response header that names the server software, compared in lower case
    Server_Header = 'Server'
    Server_Header_Lower = 'server'

    # The response to a request whose application raised an exception
    Error_Status = f'{INTERNAL_SERVER_ERROR} {responses[INTERNAL_SERVER_ERROR]}'
    Error_Body   = b''

    # The access log, one line per request in the Common Log Format
    Access_Logger_Name     = 'zato.webapp.access'
    Access_Log_Format      = '%(message)s'
    Access_Log_Time_Format = '%d/%b/%Y:%H:%M:%S %z'
    Access_Log_No_Value    = '-'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class _ResponseStart:
    """ The status and the headers that the application passes to start_response, and the body that it writes
    through the callable that start_response returns.
    """
    status: 'str'
    headers: 'header_pair_list'
    written: 'byteslist'

# ################################################################################################################################
# ################################################################################################################################

def _close_result(result:'any_') -> 'None':
    """ Calls close of the result of a WSGI application, which the application is not required to provide.
    """
    if hasattr(result, 'close'):
        result.close()

# ################################################################################################################################
# ################################################################################################################################

class _ResponseBody:
    """ The body of a response that the application returned as an iterable, which the HTTP server writes
    chunk by chunk and closes afterwards.
    """
    def __init__(self, written:'byteslist', result:'any_', on_close:'callable_') -> 'None':
        self._chunks = chain(written, result)
        self._result = result
        self._on_close = on_close

# ################################################################################################################################

    def __iter__(self) -> '_ResponseBody':
        return self

# ################################################################################################################################

    def __next__(self) -> 'bytes':
        out = next(self._chunks)
        return out

# ################################################################################################################################

    def close(self) -> 'None':
        """ Closes the result of the application once the server wrote or abandoned the body.
        """
        try:
            _close_result(self._result)
        finally:
            self._on_close()

# ################################################################################################################################
# ################################################################################################################################

class WSGIRequestHandler:
    """ Adapts the request dictionaries of the HTTP server of zato_server_core to a WSGI application.
    """
    def __init__(
        self,
        application:'callable_',
        server_name:'str',
        server_port:'int',
        server_software:'str',
        access_logger:'Logger | None',
        ) -> 'None':
        self.application = application
        self.server_name = server_name
        self.server_port = str(server_port)
        self.server_software = server_software
        self.access_logger = access_logger

        # The requests whose responses are not written yet
        self.in_progress = 0

# ################################################################################################################################

    def handle(self, request:'anydict') -> 'anytuple':
        """ Invokes the application with the environ of a request and returns the status, the header pairs and the body.
        """
        self.in_progress += 1

        # Raw values of the request line, before the environ decodes the path ..
        method = request['REQUEST_METHOD']
        raw_uri = request['RAW_URI']

        environ = self._build_environ(request)

        start = _ResponseStart()
        start.status = ''
        start.headers = []
        start.written = []

        def start_response(status:'str', headers:'header_pair_list', exc_info:'any_'=None) -> 'callable_':
            start.status = status
            start.headers = headers
            return start.written.append

        # .. the application produces the response ..
        result = None

        try:
            result = self.application(environ, start_response)
            out = self._build_response(start, result)

        # .. and an exception of the application is answered with a 500.
        except Exception:
            exception_text = format_exc()
            logger.warning('Exception in `%s %s` -> `%s`', method, raw_uri, exception_text)

            if result is not None:
                _close_result(result)

            self._on_request_done()

            error_headers:'header_pair_list' = []
            error_headers = self._add_server_header(error_headers)
            out = (ModuleCtx.Error_Status, error_headers, ModuleCtx.Error_Body)

        if self.access_logger:
            _log_access(self.access_logger, request, out)

        return out

# ################################################################################################################################

    def _build_environ(self, request:'anydict') -> 'anydict':
        """ Turns the request dictionary of the HTTP server into a PEP 3333 environ.
        """
        # PATH_INFO is decoded from its percent-encoded form ..
        path_info = request['PATH_INFO']
        path_bytes = unquote_to_bytes(path_info)
        request['PATH_INFO'] = path_bytes.decode(ModuleCtx.Path_Info_Encoding)

        # .. the body is read through wsgi.input ..
        body = request['zato.http.raw_request']
        request['wsgi.input'] = BytesIO(body)

        # .. and the keys that do not depend on the request are added.
        request['SCRIPT_NAME']       = ModuleCtx.WSGI_Script_Name
        request['SERVER_NAME']       = self.server_name
        request['SERVER_PORT']       = self.server_port
        request['wsgi.version']      = ModuleCtx.WSGI_Version
        request['wsgi.errors']       = sys.stderr
        request['wsgi.url_scheme']   = ModuleCtx.WSGI_URL_Scheme
        request['wsgi.multithread']  = True
        request['wsgi.multiprocess'] = False
        request['wsgi.run_once']     = False

        return request

# ################################################################################################################################

    def _build_response(self, start:'_ResponseStart', result:'any_') -> 'anytuple':
        """ Turns the result of the application into the status, the header pairs and the body of the HTTP server.
        """
        # A result is returned only after start_response was called ..
        if not start.status:
            raise Exception('Application returned without calling start_response')

        headers = self._add_server_header(start.headers)

        # .. a list or a tuple is joined into bytes, whose length the server sets ..
        if isinstance(result, (list, tuple)):
            start.written.extend(result)
            body = b''.join(start.written)
            _close_result(result)
            self._on_request_done()

        # .. and any other iterable is written chunk by chunk.
        else:
            body = _ResponseBody(start.written, result, self._on_request_done)

        out = (start.status, headers, body)
        return out

# ################################################################################################################################

    def _add_server_header(self, headers:'header_pair_list') -> 'header_pair_list':
        """ Returns the headers of the application with the Server header added if the application did not set one.
        """
        out:'header_pair_list' = []

        for name, _ in headers:
            if name.lower() == ModuleCtx.Server_Header_Lower:
                break
        else:
            out.append((ModuleCtx.Server_Header, self.server_software))

        out.extend(headers)
        return out

# ################################################################################################################################

    def _on_request_done(self) -> 'None':
        self.in_progress -= 1

# ################################################################################################################################
# ################################################################################################################################

def _log_access(access_logger:'Logger', request:'anydict', response:'anytuple') -> 'None':
    """ Writes the line of a request to the access log in the Common Log Format.
    """
    status, _, body = response

    # The size of a body written chunk by chunk is not known in advance ..
    if isinstance(body, bytes):
        body_size = len(body)
        size = str(body_size)
    else:
        size = ModuleCtx.Access_Log_No_Value

    # .. the status line contributes only its code ..
    status_parts = status.split(' ', 1)
    status_code = status_parts[0]

    # .. and the time is the local one, with its offset.
    now = datetime.now()
    now = now.astimezone()
    timestamp = now.strftime(ModuleCtx.Access_Log_Time_Format)

    remote_addr = request['REMOTE_ADDR']
    method = request['REQUEST_METHOD']
    raw_uri = request['RAW_URI']
    protocol = request['SERVER_PROTOCOL']

    line = f'{remote_addr} - - [{timestamp}] "{method} {raw_uri} {protocol}" {status_code} {size}'
    access_logger.info(line)

# ################################################################################################################################
# ################################################################################################################################

def _get_access_logger(access_log_path:'str') -> 'Logger':
    """ Returns the logger that writes the access log to the file under the given path, and only there.
    """
    handler = logging.FileHandler(access_log_path)
    formatter = logging.Formatter(ModuleCtx.Access_Log_Format)
    handler.setFormatter(formatter)

    out = logging.getLogger(ModuleCtx.Access_Logger_Name)
    out.addHandler(handler)
    out.setLevel(logging.INFO)
    out.propagate = False

    return out

# ################################################################################################################################
# ################################################################################################################################

def _wait_for_requests(handler:'WSGIRequestHandler', app_name:'str') -> 'None':
    """ Waits until no request is in progress or until the drain period ends.
    """
    started = monotonic()
    deadline = started + ModuleCtx.Drain_Period

    while handler.in_progress > 0:
        now = monotonic()
        if now >= deadline:
            suffix = 'request' if handler.in_progress == 1 else 'requests'
            logger.warning('%s stopped with %d %s still in progress', app_name, handler.in_progress, suffix)
            break
        gevent.sleep(ModuleCtx.Drain_Poll_Interval)

# ################################################################################################################################
# ################################################################################################################################

def serve_wsgi(
    application:'callable_',
    *,
    app_name:'str',
    host:'str',
    port:'int',
    server_software:'str',
    access_log_path:'strnone' = None,
    max_msg_size:'int' = ModuleCtx.Max_Msg_Size,
    ) -> 'None':
    """ Serves a WSGI application on the HTTP server of zato_server_core until the process receives SIGTERM or SIGINT,
    after which it waits for the requests in progress and returns. Each connection is served in a greenlet of its own.
    """
    # The access log is written only if the caller names its file ..
    if access_log_path:
        access_logger = _get_access_logger(access_log_path)
    else:
        access_logger = None

    # .. the handler adapts the requests of the server to the application ..
    handler = WSGIRequestHandler(application, host, port, server_software, access_logger)

    # .. the server listens on TCP only ..
    bind_address = (host, port)
    unix_socket_path = None
    idle_timeout = ModuleCtx.Idle_Timeout
    read_timeout = ModuleCtx.Read_Timeout

    server = HTTPServer(
        bind_address, handler.handle, server_software, max_msg_size, unix_socket_path, idle_timeout, read_timeout)

    # .. a stop signal closes its listeners from a greenlet of its own, which ends serve_forever ..
    def on_stop_signal() -> 'None':
        _ = gevent.spawn(server.stop)

    _ = gevent.signal_handler(signal.SIGTERM, on_stop_signal)
    _ = gevent.signal_handler(signal.SIGINT, on_stop_signal)

    logger.info('Starting %s on %s:%s', app_name, host, port)
    _ = server.serve_forever()

    # .. and the requests in progress are given the drain period to complete.
    _wait_for_requests(handler, app_name)
    logger.info('Stopped %s', app_name)

# ################################################################################################################################
# ################################################################################################################################
