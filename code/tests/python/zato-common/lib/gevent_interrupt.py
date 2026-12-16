# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The interrupt of a run that gevent patched. Python raises KeyboardInterrupt in whichever greenlet runs when SIGINT
# arrives, and a greenlet of a patched thread, such as the one that relays the output of a server, ends on it without
# passing it on, so the tests never learn of the interrupt. The handler below raises it in the main greenlet instead.

# stdlib
import signal
import sys

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from types import FrameType

# ################################################################################################################################
# ################################################################################################################################

def route_interrupt_to_main() -> 'None':
    """ Makes SIGINT raise KeyboardInterrupt in the main greenlet, if gevent patched the threads of this process,
    which must be called from the main greenlet.
    """
    gevent_monkey = sys.modules.get('gevent.monkey')

    if gevent_monkey is None:
        return

    if not gevent_monkey.is_module_patched('threading'):
        return

    from gevent import get_hub, getcurrent

    main = getcurrent()

    def _on_interrupt(signum:'int', frame:'FrameType | None') -> 'None':

        # The main greenlet is the one that runs, so the interrupt is raised where it is ..
        if getcurrent() is main:
            raise KeyboardInterrupt()

        # .. and otherwise the hub raises it in the main greenlet once the current one yields.
        _ = get_hub().loop.run_callback(main.throw, KeyboardInterrupt)

    _ = signal.signal(signal.SIGINT, _on_interrupt)

# ################################################################################################################################
# ################################################################################################################################
