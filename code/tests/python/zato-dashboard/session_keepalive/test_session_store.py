# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The database of Dashboard is in the write-ahead log mode, and the session store writes sessions
# in the thread pool of gevent, so that a commit does not block the other requests of the process.

# stdlib
from threading import get_ident

# Django
from django.contrib.sessions.backends.db import SessionStore as DBSessionStore
from django.contrib.sessions.models import Session
from django.db import connection

# pytest
from pytest import MonkeyPatch

# Zato
from zato.admin.web.session_store import SessionStore

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, intlist

# ################################################################################################################################
# ################################################################################################################################

def _record_threads(monkeypatch:'MonkeyPatch', method_name:'str') -> 'intlist':
    """ Records the thread that each call of a method of the database session store runs in.
    """
    out:'intlist' = []
    original = getattr(DBSessionStore, method_name)

    def _recording(self:'any_', *args:'any_', **kwargs:'any_') -> 'any_':
        out.append(get_ident())
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DBSessionStore, method_name, _recording)
    return out

# ################################################################################################################################
# ################################################################################################################################

def test_database_is_in_wal_mode() -> 'None':
    """ A connection to the database of Dashboard puts it in the write-ahead log mode.
    """
    with connection.cursor() as cursor:
        _ = cursor.execute('PRAGMA journal_mode')
        row = cursor.fetchone()

    assert row[0] == 'wal'

# ################################################################################################################################

def test_save_runs_in_another_thread(monkeypatch:'MonkeyPatch') -> 'None':
    """ A session is saved in a thread of the pool, and the saved session can be read in the thread of the caller.
    """
    threads = _record_threads(monkeypatch, 'save')

    session = SessionStore()
    session['user_id'] = 1
    session.save()

    assert threads
    assert get_ident() not in threads

    stored = Session.objects.get(session_key=session.session_key)
    assert stored.get_decoded()['user_id'] == 1

# ################################################################################################################################

def test_delete_runs_in_another_thread(monkeypatch:'MonkeyPatch') -> 'None':
    """ A session is deleted in a thread of the pool, and the deletion is visible in the thread of the caller.
    """
    session = SessionStore()
    session['user_id'] = 1
    session.save()

    session_key = session.session_key
    threads = _record_threads(monkeypatch, 'delete')

    session.delete()

    assert threads
    assert get_ident() not in threads
    assert not Session.objects.filter(session_key=session_key).exists()

# ################################################################################################################################
# ################################################################################################################################
