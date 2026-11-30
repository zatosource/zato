# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The keepalive of a session saves the session, which extends its expiry, at most once per refresh interval.
# Each other keepalive only reads the session, so that the keepalive of each page view does not commit
# to the database of the Dashboard.

# stdlib
from datetime import timedelta
from http import HTTPStatus

# Django
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.test import RequestFactory
from django.utils import timezone

# Zato
from zato.admin.web.views.main import ModuleCtx, session_keepalive

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

class _AuthenticatedUser:
    is_authenticated = True

# ################################################################################################################################
# ################################################################################################################################

def _new_session(saved_seconds_ago:'float') -> 'SessionStore':
    """ Returns a session that was last saved the given number of seconds ago.
    """
    session = SessionStore()
    session['user_id'] = 1
    session.save()

    expire_date = timezone.now() + timedelta(seconds=settings.SESSION_COOKIE_AGE - saved_seconds_ago)
    _ = Session.objects.filter(session_key=session.session_key).update(expire_date=expire_date)

    out = SessionStore(session_key=session.session_key)
    return out

# ################################################################################################################################

def _keepalive(session:'SessionStore') -> 'any_':
    """ Invokes the keepalive view with the given session of a signed-in user.
    """
    req:'any_' = RequestFactory().get('/zato/session-keepalive/')
    req.session = session
    req.user = _AuthenticatedUser()

    response = session_keepalive(req)
    assert response.status_code == HTTPStatus.NO_CONTENT

    return req

# ################################################################################################################################
# ################################################################################################################################

def test_recently_saved_session_is_not_saved_again() -> 'None':
    """ A keepalive within the refresh interval of the last save leaves the session unmodified.
    """
    session = _new_session(saved_seconds_ago=ModuleCtx.Session_Refresh_Interval / 2)

    req = _keepalive(session)

    assert not req.session.modified

# ################################################################################################################################

def test_session_is_saved_after_refresh_interval() -> 'None':
    """ A keepalive once the refresh interval has passed since the last save marks the session for saving.
    """
    session = _new_session(saved_seconds_ago=ModuleCtx.Session_Refresh_Interval + 1)

    req = _keepalive(session)

    assert req.session.modified

# ################################################################################################################################
# ################################################################################################################################
