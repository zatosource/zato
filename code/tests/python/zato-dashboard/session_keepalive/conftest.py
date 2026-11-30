# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import atexit
import os
from shutil import rmtree
from tempfile import mkdtemp

# Django
import django
from django.conf import settings
from django.core.management import call_command
from django.db.backends.signals import connection_created

# Zato
from zato.common.webapp.dashboard_db import DB_File_Name, on_connection_created

# The keepalive view and the session store read and save sessions through the database backend of Django sessions,
# so Django is configured with the sessions application on an SQLite database in a file, which the threads
# that the session store writes in share with the thread of the test, before anything imports the view.
if not settings.configured:
    db_dir = mkdtemp(prefix='zato-session-keepalive-')
    db_path = os.path.join(db_dir, DB_File_Name)
    _ = atexit.register(rmtree, db_dir)
    settings.configure(
        DEBUG=False,
        DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': db_path}},
        INSTALLED_APPS=['django.contrib.contenttypes', 'django.contrib.auth', 'django.contrib.sessions'],
        USE_TZ=True,
        DEFAULT_CHARSET='utf-8',
        SECRET_KEY='session-keepalive-tests',
        SESSION_ENGINE='zato.admin.web.session_store',
    )
    connection_created.connect(on_connection_created)
    django.setup()
    _ = call_command('migrate', 'sessions', verbosity=0)

# ################################################################################################################################
# ################################################################################################################################
