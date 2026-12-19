# -*- coding: utf-8 -*-

"""
Copyright (C) 2021, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from datetime import timedelta
from http import HTTPStatus
from logging import getLogger

# Django
from django.contrib.auth import authenticate, login as django_login, logout as django_logout
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import resolve_url
from django.template.response import TemplateResponse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme as is_safe_url

# Zato
from zato.admin.settings import LOGIN_REDIRECT_URL
from zato.admin.web.forms.main import AuthenticationForm
from zato.admin.web.util import get_user_profile
from zato.admin.web.views import method_allowed

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

    # Dummy assignments to satisfy type checkers
    any_ = any_

# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################

class ModuleCtx:

    # The minimum interval between two saves of a session by its keepalive, in seconds, equal to the keepalive interval
    # of a page. Each page sends its first keepalive on the first move of the mouse, and the save of a session commits
    # to the SQLite database of the Dashboard, which blocks the other requests of the process until the commit completes.
    Session_Refresh_Interval = 60

# ################################################################################################################################

@method_allowed('GET')
def index_redirect(req:'any_') -> 'any_':
    return HttpResponseRedirect('/zato')

# ################################################################################################################################

@method_allowed('GET')
def index(req:'any_') -> 'any_':
    return TemplateResponse(req, 'zato/index.html')

# ################################################################################################################################

def get_login_response(req:'any_', needs_post_form_data:'bool', has_errors:'any_') -> 'any_':

    form = AuthenticationForm(req.POST if needs_post_form_data else None)

    return TemplateResponse(req, 'zato/login.html', {
        'form': form,
        'next': req.GET.get('next', ''),
        'has_errors': has_errors or form.errors
    })

# ################################################################################################################################

def _get_client_address(req:'any_') -> 'str':
    """ Returns the address of the client, as forwarded by the load balancer if there is one.
    """
    if out := req.META.get('HTTP_X_FORWARDED_FOR'):
        pass
    else:
        out = req.META['REMOTE_ADDR']

    return out

# ################################################################################################################################

def login(req:'any_') -> 'any_':

    logger.info('Login request received')

    if req.user.is_authenticated:

        redirect_to = req.POST.get('next', '') or req.GET.get('next', '')
        if not is_safe_url(url=redirect_to, allowed_hosts=req.get_host()):
            redirect_to = resolve_url(LOGIN_REDIRECT_URL)

        logger.info('User `%s` is already logged in, redirecting to `%s`', req.user.username, redirect_to)
        return HttpResponseRedirect(redirect_to)

    # By default, assume the credentials are invalid unless proved otherwise
    has_errors = True

    # If it is a GET request, we only return the form to display
    if req.method == 'GET':
        needs_post_form_data = False
        logger.info('Login request -> GET')

        # No data was POST-ed so there cannot be any errors yet
        has_errors = False
    else:

        logger.info('Login request -> POST')

        client_address = _get_client_address(req)
        form = AuthenticationForm(req.POST)

        # A request without a user name or a password is rejected as invalid credentials ..
        if not form.is_valid():
            logger.warning('Login request without credentials from `%s`', client_address)
            response = get_login_response(req, True, has_errors)
            return response

        # .. otherwise, the credentials are taken from the form.
        username = form.cleaned_data['username']
        password = form.cleaned_data['password']

        logger.info('Login username -> `%s`', username)

        # Check if basic credentials are valid
        user = authenticate(username=username, password=password)

        # If they are ..
        if user is not None:

            # Log in the user to site because we need the Django user object
            django_login(req, user)

            logger.info('User password confirmed `%s`', username)

            # Make sure the redirect-to address is valid
            redirect_to = req.POST.get('next', '') or req.GET.get('next', '')
            if not is_safe_url(url=redirect_to, allowed_hosts=req.get_host()):
                redirect_to = resolve_url(LOGIN_REDIRECT_URL)

            # Set timezone from browser if not already set
            browser_timezone = req.POST.get('browser_timezone', '').strip()
            logger.info('Browser timezone received: %r for user %s', browser_timezone, username)
            if browser_timezone:
                user_profile = get_user_profile(req.user)
                logger.info('Current user_profile.timezone: %r for user %s', user_profile.timezone, username)
                if user_profile.timezone in (None, ''):
                    logger.info('Timezone is None or empty, setting to %s for user %s', browser_timezone, username)
                    user_profile.timezone = browser_timezone
                    _ = user_profile.save()
                    logger.info('Timezone saved to database: %s for user %s', browser_timezone, username)
                else:
                    logger.info('Timezone already set to %r, not overwriting for user %s', user_profile.timezone, username)
            else:
                logger.info('No browser timezone received for user %s', username)

            # At this point we know that all the possible credentials are valid
            # so we can log the user in and redirect the person further.
            logger.info('User credentials are valid, redirecting `%s` to `%s`', username, redirect_to)
            return HttpResponseRedirect(redirect_to)

        else:
            logger.warning('User password validation error `%s` from `%s`', username, client_address)
            needs_post_form_data = True

    # Here, we know that we need to return the form, either because it is a GET request
    # or because it was POST but credentials were invalid
    return get_login_response(req, needs_post_form_data, has_errors)

# ################################################################################################################################

@login_required
@method_allowed('GET')
def session_keepalive(req:'any_') -> 'any_':

    # The session was last saved one full expiry age before its expiry date ..
    session = Session.objects.get(session_key=req.session.session_key)
    saved_at = session.expire_date - timedelta(seconds=req.session.get_expiry_age())
    since_saved = timezone.now() - saved_at

    # .. and it is saved again, which extends its expiry, only once the refresh interval has passed since then.
    if since_saved.total_seconds() >= ModuleCtx.Session_Refresh_Interval:
        req.session.modified = True

    return HttpResponse(status=HTTPStatus.NO_CONTENT)

# ################################################################################################################################

@method_allowed('POST')
def logout(req:'any_') -> 'any_':
    django_logout(req)
    return index_redirect(req)

# ################################################################################################################################
