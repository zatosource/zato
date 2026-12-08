# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import threading
from importlib import metadata

# gevent
from gevent.monkey import patch_builtins, patch_thread, patch_time, patch_os, patch_queue, patch_select, \
     patch_selectors, patch_signal, patch_socket, patch_ssl, patch_subprocess, patch_sys

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

def patch_process() -> 'None':
    """ Applies the gevent patches of the Zato server to the current process. A process calls it before it imports
    any module that opens sockets, starts threads or sleeps, so that blocking calls yield to other greenlets.
    """

    # gevent looks up the entry points of its plugins before and after each patch, and each lookup reads
    # the metadata of every installed distribution, so the patches select them from a single reading ..
    all_entry_points = metadata.entry_points()
    read_entry_points = metadata.entry_points

    # .. the declared type of a function of the module does not admit a replacement,
    # so the function is replaced through a name of the module typed as any_ ..
    patched_metadata: 'any_' = metadata

    def select_entry_points(**params:'any_') -> 'metadata.EntryPoints':
        out = all_entry_points.select(**params)
        return out

    patched_metadata.entry_points = select_entry_points

    # .. the patches are applied in the order that patch_all applies them ..
    patch_os()
    patch_time()
    patch_thread()
    patch_sys()
    patch_socket()
    patch_select()
    patch_selectors()
    patch_ssl()
    patch_subprocess()
    patch_builtins()
    patch_signal()
    patch_queue()

    # .. a patched thread is a greenlet in the main thread of the process, so the name that each started thread
    # .. would give to the operating system thread it runs in would replace the name of the process ..
    patched_threading: 'any_' = threading
    patched_threading._set_name = None

    # .. and anything that looks up entry points later reads the distributions installed at that time.
    patched_metadata.entry_points = read_entry_points

# ################################################################################################################################
# ################################################################################################################################
