# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The sessions of Dashboard, stored in its SQLite database. Dashboard serves all its requests in the greenlets
# of one thread, and a commit to SQLite waits for the drive to flush the file, so each write of a session runs
# in the thread pool of gevent, which lets the other requests of the process continue during the commit.

# Django
from django.contrib.sessions.backends.db import SessionStore as DBSessionStore
from django.db import connections

# gevent
from gevent import get_hub

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import strnone

# ################################################################################################################################
# ################################################################################################################################

class SessionStore(DBSessionStore):
    """ A database session store whose writes run in the thread pool of gevent.
    """

    def save(self, must_create:'bool'=False) -> 'None':
        get_hub().threadpool.apply(self._save_in_thread, (must_create,))

    def delete(self, session_key:'strnone'=None) -> 'None':
        get_hub().threadpool.apply(self._delete_in_thread, (session_key,))

# ################################################################################################################################

    def _save_in_thread(self, must_create:'bool') -> 'None':

        # The thread of the pool has its own connection to the database, which is closed once the write completes.
        try:
            super().save(must_create)
        finally:
            connections.close_all()

    def _delete_in_thread(self, session_key:'strnone') -> 'None':
        try:
            super().delete(session_key)
        finally:
            connections.close_all()

# ################################################################################################################################
# ################################################################################################################################
