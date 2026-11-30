# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The SQLite database of Dashboard, which contains the tables of Django - the users of Dashboard, their sessions
# and their preferences. Each Dashboard keeps the file in its own configuration directory.

# stdlib
import os

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, stranydict

    # Dummy assignments to satisfy type checkers
    any_ = any_
    stranydict = stranydict

# ################################################################################################################################
# ################################################################################################################################

# The Django backend of the database of Dashboard
Django_Engine = 'django.db.backends.sqlite3'

# The name of the database file of Dashboard
DB_File_Name = 'zato.db'

# The name of the directory of Dashboard in an environment, next to the directories of its servers
Dashboard_Dir_Name = 'web-admin'

# How long a connection waits for a lock that another process has on the database file, in seconds
Busy_Timeout_Seconds = 5.0

# The vendor name of the Django backend of the database of Dashboard
Django_Vendor = 'sqlite'

# The journal mode of the database of Dashboard, in which a commit flushes one file and does not block reads
Journal_Mode_Query = 'PRAGMA journal_mode=WAL'

# ################################################################################################################################
# ################################################################################################################################

def get_dashboard_db_path(dashboard_dir:'str') -> 'str':
    """ Returns the path to the database file of the Dashboard in the given directory.
    """
    out = os.path.join(dashboard_dir, 'config', 'repo', DB_File_Name)
    return out

# ################################################################################################################################

def get_environment_dashboard_db_path(server_dir:'str') -> 'str':
    """ Returns the path to the database file of the Dashboard of the environment
    that the given server directory belongs to.
    """
    dashboard_dir = os.path.join(server_dir, '..', Dashboard_Dir_Name)
    dashboard_dir = os.path.normpath(dashboard_dir)

    out = get_dashboard_db_path(dashboard_dir)
    return out

# ################################################################################################################################

def get_django_database(dashboard_dir:'str') -> 'stranydict':
    """ Returns the entry of Django's DATABASES setting for the database of the Dashboard in the given directory.
    """
    out:'stranydict' = {
        'ENGINE': Django_Engine,
        'NAME': get_dashboard_db_path(dashboard_dir),
        'OPTIONS': {'timeout': Busy_Timeout_Seconds},
    }

    return out

# ################################################################################################################################

def on_connection_created(sender:'any_', connection:'any_', **kwargs:'any_') -> 'None':
    """ Puts the database of the Dashboard in the write-ahead log mode, in which a commit does not block the reads
    of the other requests. The mode is stored in the file, so only the first connection to a new database changes it.
    """
    if connection.vendor == Django_Vendor:
        with connection.cursor() as cursor:
            _ = cursor.execute(Journal_Mode_Query)

# ################################################################################################################################
# ################################################################################################################################
