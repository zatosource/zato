# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import socket
from binascii import hexlify
from logging import getLogger
from shutil import rmtree
from tempfile import mkdtemp
from threading import current_thread, Lock, Thread
from time import sleep

# impacket
from impacket.ntlm import compute_lmhash, compute_nthash
from impacket.smbserver import SimpleSMBServer

# Zato
from zato.common.test.reservation import find_free_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# How long to wait for the server to start accepting connections, in seconds
_start_timeout = 10.0

# How long to sleep between connection attempts while waiting for the server, in seconds
_start_sleep_time = 0.1

# Credentials for the test user
Default_Username = 'zato_test_user'
Default_Password = 'Test.SMB.Password.1'

# The name of the only share the server exposes
Default_Share_Name = 'zato_test_share'

# The logger of the server, which reports as errors of its own the operations that tests make fail deliberately
Server_Logger_Name = 'impacket.smbserver'

# ################################################################################################################################
# ################################################################################################################################

class SMBTestServer:
    """ Starts a private, non-root SMB server (impacket's SimpleSMBServer) on a random port for use in tests.
    """
    def __init__(self) -> 'None':

        # A directory for the remote files that tests operate on - it backs the server's only share
        self.files_dir = mkdtemp(prefix='zato-test-smb-')

        # Connection details for clients
        self.host = '127.0.0.1'
        self.port = find_free_port()
        self.username = Default_Username
        self.password = Default_Password
        self.share_name = Default_Share_Name

        # The server object and its thread, both populated in .start
        self.server = None # type: SimpleSMBServer | None
        self.server_thread = None # type: Thread | None

        # The thread and the socket of each client connection, closed when the server stops
        self.connections = [] # type: list[tuple[Thread, socket.socket]]
        self.connections_lock = Lock()

        # The DCE/RPC servers of the named pipes of the server, stopped along with it
        self.rpc_servers = [] # type: list[any_]

# ################################################################################################################################

    def _wait_until_accepting_connections(self) -> 'None':

        # Keep trying until the server accepts connections or we run out of time
        attempts = int(_start_timeout / _start_sleep_time)

        for _ in range(attempts):
            try:
                with socket.create_connection((self.host, self.port), timeout=1.0):
                    return
            except OSError:
                sleep(_start_sleep_time)

        # If we are here, the server never came up
        raise Exception('SMB server did not start within {}s on {}:{}'.format(_start_timeout, self.host, self.port))

# ################################################################################################################################

    def _start_server(self) -> 'None':

        # Build the server object ..
        self.server = SimpleSMBServer(listenAddress=self.host, listenPort=self.port)

        # .. expose one share backed by our temporary directory ..
        self.server.addShare(self.share_name, self.files_dir, 'Zato test share')

        # .. modern clients speak SMB2 or newer only ..
        self.server.setSMB2Support(True)

        # .. per-connection threads must not block the server's shutdown if a client
        # .. still has a session open when the test suite finishes ..
        self.server.getServer().daemon_threads = True

        # .. each connection is recorded, so that stopping the server ends the sessions of clients as well ..
        smb_server:'any_' = self.server.getServer()
        process_request_thread = smb_server.process_request_thread

        def _process_request_thread(request:'socket.socket', client_address:'tuple[str, int]') -> 'None':
            with self.connections_lock:
                self.connections.append((current_thread(), request))
            process_request_thread(request, client_address)

        smb_server.process_request_thread = _process_request_thread

        # .. the threads of the srvsvc and wkssvc named pipes, which SimpleSMBServer starts but never stops,
        # .. end when _stop_server shuts down their listening sockets ..
        simple_server:'any_' = self.server
        srvs_server = simple_server._SimpleSMBServer__srvsServer
        wkst_server = simple_server._SimpleSMBServer__wkstServer
        self.rpc_servers = [srvs_server, wkst_server]

        # .. which carry the same names after each restart, so that a server restarted by a test
        # .. is not reported as a thread that the test left behind ..
        srvs_server.name = f'zato-test-smb-srvsvc-{self.port}'
        wkst_server.name = f'zato-test-smb-wkssvc-{self.port}'

        for rpc_server in self.rpc_servers:
            self._run_until_closed(rpc_server)

        # .. the server authenticates users against LM and NT hashes rather than plain-text passwords ..
        lmhash = hexlify(compute_lmhash(self.password)).decode('ascii')
        nthash = hexlify(compute_nthash(self.password)).decode('ascii')
        self.server.addCredential(self.username, 0, lmhash, nthash)

        # .. serve_forever blocks, hence the server runs in its own thread ..
        self.server_thread = Thread(target=self.server.start, name='zato-test-smb-server', daemon=True)
        self.server_thread.start()

        # .. and wait until it accepts connections.
        self._wait_until_accepting_connections()

# ################################################################################################################################

    def _stop_server(self) -> 'None':

        # Shutdown ends the serve_forever loop and stop closes the listening socket ..
        if self.server:
            self.server.getServer().shutdown()
            self.server.stop()
            self.server = None

        # .. then its thread has nothing left to do ..
        if self.server_thread:
            self.server_thread.join(timeout=_start_timeout)
            self.server_thread = None

        # .. and closing the socket of each connection ends the thread that serves it.
        with self.connections_lock:
            connections = self.connections
            self.connections = []

        for thread, request in connections:
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            request.close()
            thread.join(timeout=_start_timeout)

        # .. and shutting down the sockets of each named pipe ends the thread that serves it.
        for rpc_server in self.rpc_servers:
            for rpc_socket in (rpc_server._clientSock, rpc_server._sock):
                if rpc_socket is not None:
                    try:
                        rpc_socket.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    rpc_socket.close()
            rpc_server.join(timeout=_start_timeout)

        self.rpc_servers = []

# ################################################################################################################################

    def _run_until_closed(self, rpc_server:'any_') -> 'None':
        """ Makes the thread of a named pipe end once its listening socket is shut down, which otherwise
        raises out of its accept loop.
        """
        run = rpc_server.run

        def _run() -> 'None':
            try:
                run()
            except OSError:
                pass

        rpc_server.run = _run

# ################################################################################################################################

    def start(self) -> 'None':

        self._start_server()

        logger.info('Test SMB server started on %s:%s (%s)', self.host, self.port, self.files_dir)

# ################################################################################################################################

    def restart(self) -> 'None':
        """ Stops the server and starts it again on the same port, keeping the files of its share
        and dropping every session a client had open.
        """
        self._stop_server()
        self._start_server()

        logger.info('Test SMB server restarted on %s:%s (%s)', self.host, self.port, self.files_dir)

# ################################################################################################################################

    def pause(self) -> 'None':
        """ Takes the server away without touching the directory backing its share, which is how a test
        asks for a server that cannot be reached for a while. Resume brings it back exactly as it was.
        """
        self._stop_server()

        logger.info('Test SMB server paused on %s:%s (%s)', self.host, self.port, self.files_dir)

# ################################################################################################################################

    def resume(self) -> 'None':
        """ Brings a paused server back on the same port, with the files of its share as they were.
        """
        self._start_server()

        logger.info('Test SMB server resumed on %s:%s (%s)', self.host, self.port, self.files_dir)

# ################################################################################################################################

    def stop(self) -> 'None':

        # Stop the server first ..
        self._stop_server()

        # .. and only then delete everything it used.
        rmtree(self.files_dir, ignore_errors=True)

        logger.info('Test SMB server stopped (%s)', self.files_dir)

# ################################################################################################################################
# ################################################################################################################################
