# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import socket
import ssl
from logging import getLogger
from time import monotonic

# Zato
from zato.common.hl7.exception import HL7Exception
from zato.common.hl7.mllp.ack import AckResult, validate_ack
from zato.common.hl7.mllp.codec import FrameDecoder, frame_encode

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_Default_Connect_Timeout_Seconds   = 5
_Default_Receive_Timeout_Seconds   = 30.0
_Default_Max_Message_Size          = 2_000_000
_Default_Read_Buffer_Size          = 4096

# ################################################################################################################################
# ################################################################################################################################

class HL7MLLPClient:
    """ An HL7 MLLP client for sending framed messages to remote endpoints
    and receiving validated ACK responses.
    """

    def __init__(
        self,
        host:'str',
        port:'int',
        start_sequence:'bytes',
        end_sequence:'bytes',
        *,
        connect_timeout:'int' = _Default_Connect_Timeout_Seconds,
        receive_timeout:'float' = _Default_Receive_Timeout_Seconds,
        max_message_size:'int' = _Default_Max_Message_Size,
        read_buffer_size:'int' = _Default_Read_Buffer_Size,
        should_log_messages:'bool' = False,
        ssl_context:'ssl.SSLContext | None' = None,
        server_hostname:'str' = '',
        ) -> 'None':

        self.host = host
        self.port = port
        self.start_sequence = start_sequence
        self.end_sequence   = end_sequence

        self.connect_timeout   = connect_timeout
        self.receive_timeout   = receive_timeout
        self.max_message_size  = max_message_size
        self.read_buffer_size  = read_buffer_size
        self.should_log_messages = should_log_messages

        self.ssl_context     = ssl_context
        self.server_hostname = server_hostname

# ################################################################################################################################

    def ping(self) -> 'None':
        """ Opens a connection to the endpoint, with the TLS handshake if TLS is configured, and closes it
        again without sending anything - which is all it takes to know whether the endpoint is there,
        and nothing a receiving system would act on.
        """
        raw_socket = socket.create_connection(
            (self.host, self.port),
            timeout=self.connect_timeout,
        )

        try:
            if self.ssl_context:
                hostname = self.server_hostname if self.server_hostname else self.host
                active_socket = self.ssl_context.wrap_socket(raw_socket, server_hostname=hostname)
                active_socket.close()

        finally:
            raw_socket.close()

# ################################################################################################################################

    def send(self, data:'bytes', control_id:'str' = '', receive_timeout:'float | None' = None) -> 'AckResult':
        """ Sends a framed HL7 message and returns a validated AckResult. The acknowledgment is held to the control
        id given, so a message with no MSH-10 is answered correctly only by an acknowledgment with an empty MSA-2,
        and it is waited for the connection's receive timeout unless the caller sets one of its own.
        """

        # The deadline is the connection's unless the caller brought one, as a test message from the Invoke screen does
        if receive_timeout is None:
            receive_timeout = self.receive_timeout

        # A message over the size this connection was configured for is turned away here rather
        # than put on the wire. The receiving side enforces a bound of its own on its senders and
        # answers one that crosses it by dropping the connection part-way through the frame,
        # which the sender can only report as the connection having failed.
        if len(data) > self.max_message_size:
            raise HL7Exception(
                f'Message is {len(data)} bytes, over the maximum of {self.max_message_size} for {self.host}:{self.port}')

        # Frame the outbound message ..
        framed_message = frame_encode(data, self.start_sequence, self.end_sequence)

        # .. the switch logs the message in full, as the connection's description says it does ..
        if self.should_log_messages:
            logger.info('Sending %d bytes to %s:%d -> %r', len(framed_message), self.host, self.port, framed_message)

        # .. open a TCP connection with a connect timeout ..
        raw_socket = socket.create_connection(
            (self.host, self.port),
            timeout=self.connect_timeout,
        )

        try:

            # .. disable Nagle to avoid 200-500ms phantom latency ..
            raw_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            # .. wrap with TLS if configured ..
            if self.ssl_context:
                hostname = self.server_hostname if self.server_hostname else self.host
                active_socket = self.ssl_context.wrap_socket(raw_socket, server_hostname=hostname)
            else:
                active_socket = raw_socket

            # .. set the receive timeout for reading the ACK ..
            active_socket.settimeout(receive_timeout)

            # .. send the full framed message (sendall prevents silent truncation) ..
            active_socket.sendall(framed_message)

            # .. read the ACK response using FrameDecoder to handle TCP fragmentation ..
            ack_bytes = self._receive_ack(active_socket, receive_timeout)

            if self.should_log_messages:
                logger.info('Received ACK: %d bytes -> %r', len(ack_bytes), ack_bytes)

            # .. decode and validate the ACK.
            ack_string = ack_bytes.decode('utf-8', errors='replace')

            out = validate_ack(ack_string, control_id)
            return out

        finally:
            raw_socket.close()

# ################################################################################################################################

    def _receive_ack(self, active_socket:'socket.socket', receive_timeout:'float') -> 'bytes':
        """ Reads from the socket until a complete MLLP-framed ACK is received. The receive timeout is one deadline
        for the whole acknowledgment, however many reads it arrives in.
        """

        decoder = FrameDecoder(self.start_sequence, self.end_sequence, self.max_message_size)
        deadline = monotonic() + receive_timeout

        while True:

            # Each read is given what remains of the deadline ..
            remaining = deadline - monotonic()

            if remaining <= 0:
                raise HL7Exception('Timed out waiting for ACK response')

            active_socket.settimeout(remaining)

            # .. and a read that returns nothing within it is the deadline passing ..
            try:
                chunk = active_socket.recv(self.read_buffer_size)
            except socket.timeout:
                raise HL7Exception('Timed out waiting for ACK response')

            # .. remote closed the connection without sending a complete ACK ..
            if not chunk:
                raise HL7Exception('Connection closed before receiving a complete ACK')

            decoder.feed(chunk)
            message = decoder.next_message()

            if message is not None:
                return message

# ################################################################################################################################
# ################################################################################################################################
