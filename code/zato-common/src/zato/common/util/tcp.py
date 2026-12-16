# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
from datetime import datetime, timedelta
from logging import getLogger
from socket import timeout as SocketTimeoutException
from time import sleep
from traceback import format_exc
from uuid import uuid4

# gevent
from gevent import socket
from gevent.server import StreamServer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger('zato')

# The tables of TCP sockets of the network namespace of the process, of IPv4 and IPv6 respectively
_proc_net_tcp_paths = ('/proc/net/tcp', '/proc/net/tcp6')

# The state that a listening socket has in these tables
_proc_net_tcp_listen = '0A'

# ################################################################################################################################
# ################################################################################################################################

class SocketReaderCtx:
    """ Configuration and context used to read that from sockets via read_from_socket.
    """
    __slots__ = 'conn_id', 'socket', 'max_wait_time', 'max_msg_size', 'read_buffer_size', 'recv_timeout', \
        'should_log_messages', 'buffer', 'is_ok', 'reason'

    def __init__(
        self,
        conn_id:'str',
        socket:'socket',
        max_wait_time:'int',
        max_msg_size:'int',
        read_buffer_size:'int',
        recv_timeout:'int',
        should_log_messages:'object',
        ):
        self.conn_id = conn_id
        self.socket = socket
        self.max_wait_time = max_wait_time
        self.max_msg_size = max_msg_size
        self.read_buffer_size = read_buffer_size
        self.recv_timeout = recv_timeout
        self.should_log_messages = should_log_messages
        self.buffer = []
        self.is_ok = False
        self.reason = ''

# ################################################################################################################################
# ################################################################################################################################

def get_free_port(start:'int' = 30000) -> 'int':
    """ Returns the first port equal to or greater than start that a server can actually bind to.
    """
    out = start

    # Merely checking listeners is not enough because an outbound connection may occupy a port
    # in a non-LISTEN state, e.g. ESTABLISHED, in which case a server would still not be able
    # to bind to such a port, which is why each candidate is probed with an actual bind call -
    # a socket that is only bound, without listening or connecting, leaves no TIME_WAIT behind.
    while True:
        tcp_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            tcp_socket.bind(('', out))
        except OSError:
            out += 1
        else:
            break
        finally:
            tcp_socket.close()

    return out

# ################################################################################################################################

def _has_listener(path:'str', port:'int') -> 'bool':
    """ Returns True if the table of TCP sockets under path has a listening socket of any address on the port.
    """
    out = False

    with open(path) as table:

        # The first line of each table contains the names of its columns ..
        _ = next(table)

        # .. and each of the other lines is a socket, with its local address in the form of hex_ip:hex_port.
        for line in table:
            fields = line.split()
            state = fields[3]

            if state != _proc_net_tcp_listen:
                continue

            local_address = fields[1]
            _, local_port = local_address.rsplit(':', 1)

            if int(local_port, 16) == port:
                out = True
                break

    return out

# ################################################################################################################################

def is_port_taken(port:'int') -> 'bool':
    """ Returns True if a TCP socket of any address listens on the port. The tables of the kernel are read
    rather than a socket bound to the port, because a probe like that would occupy the port until the kernel released it.
    """
    out = False

    for path in _proc_net_tcp_paths:

        # The table of IPv6 sockets does not exist if the kernel runs with IPv6 disabled
        if not os.path.exists(path):
            continue

        if _has_listener(path, port):
            out = True
            break

    return out

# ################################################################################################################################

def _is_port_ready(port, needs_taken):
    taken = is_port_taken(port)
    return taken if needs_taken else not taken

# ################################################################################################################################

def _wait_for_port(port, timeout, interval, needs_taken):
    port_ready = _is_port_ready(port, needs_taken)

    if not port_ready:
        start = datetime.utcnow()
        wait_until = start + timedelta(seconds=timeout)

        while not port_ready:
            sleep(interval)
            port_ready = _is_port_ready(port, needs_taken)
            if datetime.utcnow() > wait_until:
                break

    return port_ready

# ################################################################################################################################

def wait_for_zato(
    address:'str',
    url_path:'str',
    timeout:'int'=60,
    interval:'float'=0.1,
    needs_log:'bool'=True,
    ) -> 'bool':
    """ Waits until a Zato server responds.
    """

    # Requests
    from requests import get as requests_get

    # Imported here to avoid circular imports
    from zato.common.util.api import wait_for_predicate

    # Full URL to check a Zato server under
    url = address + url_path

    def _predicate_zato_ping(*ignored_args:'any_', **ignored_kwargs:'any_') -> 'bool':
        try:
            _ = requests_get(url, timeout=interval)
        except Exception as e:

            # Each attempt that fails is retried until the timeout, which wait_for_predicate reports if it is exceeded
            if needs_log:
                logger.info('Waiting for `%s` (%s)', url, e)

            out = False
        else:
            out = True

        return out

    out = wait_for_predicate(_predicate_zato_ping, timeout, interval, address, needs_log=needs_log)
    return out

# ################################################################################################################################

def wait_for_zato_ping(address, timeout=60, interval=0.1, needs_log=True):
    """ Waits for timeout seconds until address replies to a request sent to /zato/ping.
    Returns whether the address replied within the timeout.
    """
    out = wait_for_zato(address, '/zato/ping', timeout, interval, needs_log)
    return out

# ################################################################################################################################

def wait_until_port_taken(port, timeout=2, interval=0.1):
    """ Waits until a given TCP port becomes taken, i.e. a process binds to a TCP socket.
    """
    return _wait_for_port(port, timeout, interval, True)

# ################################################################################################################################

def wait_until_port_free(port, timeout=2, interval=0.1):
    """ Waits until a given TCP port becomes free, i.e. a process releases a TCP socket.
    """
    return _wait_for_port(port, timeout, interval, False)

# ################################################################################################################################

def get_fqdn_by_ip(ip_address, default, log_msg_prefix):
    # type: (str, str) -> str
    try:
        host = socket.gethostbyaddr(ip_address)[0]
        return socket.getfqdn(host)
    except Exception:
        logger.warning('%s exception in FQDN lookup `%s`', log_msg_prefix, format_exc())
        return '(unknown-{}-fqdn)'.format(default)

# ################################################################################################################################

def read_from_socket(
    ctx:'SocketReaderCtx',
    _utcnow=datetime.utcnow,
    _timedelta=timedelta
) -> 'bytes':
    """ Reads data from an already connected TCP socket.
    """
    # Local aliases
    _should_log_messages = ctx.should_log_messages

    _log_info = logger.warning
    _log_debug = logger.warning

    _conn_id          = ctx.conn_id
    _max_msg_size     = ctx.max_msg_size
    _read_buffer_size = ctx.read_buffer_size
    _recv_timeout     = ctx.recv_timeout

    _socket_recv       = ctx.socket.recv
    _socket_settimeout = ctx.socket.settimeout

    # Wait for that many seconds
    wait_until = _utcnow() + timedelta(seconds=ctx.max_wait_time)

    # How many bytes have we read so far
    msg_size = 0

    # Buffer to accumulate data in
    buffer = []

    # No data received yet
    data = '<initial-no-data>'

    # Run the main loop
    while _utcnow() < wait_until:

        # Check whether reading the data would not exceed our message size limit
        new_size = msg_size + _read_buffer_size
        if new_size > _max_msg_size:
            reason = 'Message would exceed max. size allowed `{}` > `{}`'.format(new_size, _max_msg_size)
            raise ValueError(reason)

        try:

            _socket_settimeout(_recv_timeout)
            data = _socket_recv(_read_buffer_size)

            if _should_log_messages:
                _log_debug('Data received by `%s` (%d) -> `%s`', _conn_id, len(data), data)

        except SocketTimeoutException:
            # This is fine, we just iterate until wait_until time.
            pass
        else:
            # Some data was received ..
            if data:
                buffer.append(data)

            # .. otherwise, the remote end disconnected so we can end.
            break

    # If we are here, it means that we have all the data needed so we can just return it now
    result = b''.join(buffer)

    if _should_log_messages:
        _log_info('Returning result from `%s` (%d) -> `%s`', _conn_id, len(result), result)

    return result

# ################################################################################################################################

def parse_address(address):
    # type: (str) -> (str, int)

    # First, let's reverse it in case input contains an IPv6 address ..
    address: 'str' = address[::-1]

    # .. now, split on the first colon to give the information we seek ..
    port, host = address.split(':', 1)

    # .. reverse the values back
    host = host[::-1]
    port = port[::-1]

    # .. port needs to be an integer ..
    port = int(port)

    # .. and now we can return the result.
    return host, port

# ################################################################################################################################

def get_current_ip():

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0)

    try:
        s.connect(('192.0.2.0', 1))
        out = s.getsockname()[0]
    except Exception:
        out = 'noip-' + uuid4().hex
    finally:
        s.close()
    return out

# ################################################################################################################################
# ################################################################################################################################

class ZatoStreamServer(StreamServer):

# ################################################################################################################################

    def shutdown(self):
        self.close()

# ################################################################################################################################

    # These two methods are reimplemented from gevent.server to make it possible to use SO_REUSEPORT.

    @classmethod
    def get_listener(self, address, backlog=None, family=None):
        if backlog is None:
            backlog = self.backlog
        return ZatoStreamServer._make_socket(address, backlog=backlog, reuse_addr=self.reuse_addr, family=family)

    @staticmethod
    def _make_socket(address, backlog=50, reuse_addr=None, family=socket.AF_INET):
        sock = socket.socket(family=family)
        if reuse_addr is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, reuse_addr)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        try:
            sock.bind(address)
        except socket.error as e:
            strerror = getattr(e, 'strerror', None)
            if strerror is not None:
                e.strerror = strerror + ': ' + repr(address)
            raise
        sock.listen(backlog)
        sock.setblocking(0)
        return sock

# ################################################################################################################################
# ################################################################################################################################
