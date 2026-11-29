# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
import sys
from socketserver import BaseServer

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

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
