# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
import sys
from socket import IPPROTO_TCP, TCP_NODELAY
from socketserver import BaseServer

# gevent
from gevent.pywsgi import WSGIServer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from gevent._socket3 import socket as gevent_socket
    from zato.common.typing_ import any_

    gevent_socket = gevent_socket

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class ClientDisconnectServer(BaseServer):
    """ The base of a test HTTP server whose client may disconnect before its response is written, e.g. a client whose
    timeout a delayed response outlasts. Such a disconnect is logged at INFO, and any other error of a request
    is reported with its traceback, as socketserver reports it.
    """
    def handle_error(self, request:'any_', client_address:'any_') -> 'None':

        exception = sys.exc_info()[1]

        if isinstance(exception, ConnectionError):
            logger.info('Client %s disconnected before its response was written -> %s', client_address, exception)
        else:
            super().handle_error(request, client_address)

# ################################################################################################################################
# ################################################################################################################################

class NoDelayWSGIServer(WSGIServer):
    """ A gevent WSGI server of the tests that sends each write of a response at once. The handler of gevent writes
    the headers and the body of a response in two calls, and with the Nagle algorithm enabled the body waits for
    the acknowledgement of the headers, which the client delays by up to 40 ms, so each request on a connection
    takes at least that long.
    """
    def handle(self, sock:'gevent_socket', address:'any_') -> 'None':
        sock.setsockopt(IPPROTO_TCP, TCP_NODELAY, 1)
        super().handle(sock, address)

# ################################################################################################################################
# ################################################################################################################################
