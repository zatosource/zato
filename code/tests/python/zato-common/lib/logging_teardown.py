# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging

# Zato
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

    any_ = any_

# ################################################################################################################################
# ################################################################################################################################

def silence_logging_teardown() -> 'None':
    """ Runs at exit, before the interpreter's final garbage collection. That collection
    destroys the log handlers, whose weakref cleanup callback takes the logging module
    lock - and under gevent that lock needs the hub, which is already gone by then,
    so every run ends with a spurious 'greenlet is being finalized' traceback.
    Flushing the handlers now and dropping their weak references makes the late cleanup a no-op.
    The lock itself stays in place, because exit handlers that run after this one may still fork
    and the logging module reinitializes the lock in each child process.
    """
    logging.shutdown()

    # The list of weak references to the handlers is private to the logging module and has no type stub.
    logging_module = cast_('any_', logging)
    del logging_module._handlerList[:]

# ################################################################################################################################
# ################################################################################################################################
