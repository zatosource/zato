# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.util.gevent_patch import patch_process

# The patches are applied before Django, requests, redis or SQLAlchemy are imported.
patch_process()

# stdlib
import fcntl # noqa: E402
import logging # noqa: E402
import os # noqa: E402
import sys # noqa: E402

# Zato
from zato.admin.wsgi import application, base_dir_abs, config # noqa: E402
from zato.common.api import MISC # noqa: E402
from zato.common.util.api import store_pidfile # noqa: E402
from zato.common.util.open_ import open_w # noqa: E402
from zato.common.webapp.server import serve_wsgi # noqa: E402

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The name of the application in the log of the server module
    App_Name = 'Dashboard'

    # The value of the Server header of responses that do not set one
    Server_Software = 'Apache'

    # The files of the process, relative to the directory of the Dashboard
    Logs_Dir        = 'logs'
    Log_File        = 'web-admin.log'
    Lock_File       = 'web-admin.lock'
    Access_Log_File = 'web-admin-access.log'

    # The logger of the server module, whose records the log of the process receives
    Server_Logger_Name = 'zato.common.webapp.server'
    Log_Format = '%(asctime)s - %(levelname)s - %(process)d - %(name)s - %(message)s'

    # The exit code of a process that finds another Dashboard running in the same directory
    Exit_Code_Already_Running = 1

# ################################################################################################################################
# ################################################################################################################################

def _add_process_log(logs_dir:'str') -> 'None':
    """ Directs the records of this module and of the server module to the log of the process.
    """
    log_path = os.path.join(logs_dir, ModuleCtx.Log_File)

    handler = logging.FileHandler(log_path)
    formatter = logging.Formatter(ModuleCtx.Log_Format)
    handler.setFormatter(formatter)

    server_logger = logging.getLogger(ModuleCtx.Server_Logger_Name)
    server_logger.addHandler(handler)
    logger.addHandler(handler)

# ################################################################################################################################
# ################################################################################################################################

def main() -> 'None':
    """ The entry point - serves the Dashboard until zato stop or an interrupt.
    """
    logs_dir = os.path.join(base_dir_abs, ModuleCtx.Logs_Dir)

    # Only one Dashboard runs in a directory, which the lock of the process ensures ..
    lock_path = os.path.join(logs_dir, ModuleCtx.Lock_File)
    lock_file = open_w(lock_path)
    lock_flags = fcntl.LOCK_EX | fcntl.LOCK_NB

    try:
        fcntl.flock(lock_file, lock_flags)
    except BlockingIOError:
        logger.error('Another Dashboard is running in `%s`', base_dir_abs)
        sys.exit(ModuleCtx.Exit_Code_Already_Running)

    # .. the process keeps its log and its lock, by which zato start recognizes a Dashboard that is running ..
    _add_process_log(logs_dir)

    # .. the pid file names this process to zato stop ..
    store_pidfile(base_dir_abs)
    pidfile_path = os.path.join(base_dir_abs, MISC.PIDFILE)

    host = config['host']
    port = config['port']
    access_log_path = os.path.join(logs_dir, ModuleCtx.Access_Log_File)

    try:
        serve_wsgi(
            application,
            app_name=ModuleCtx.App_Name,
            host=host,
            port=port,
            server_software=ModuleCtx.Server_Software,
            access_log_path=access_log_path,
        )

    # .. and the pid file is deleted once the server stopped, unless zato stop deleted it already.
    finally:
        if os.path.exists(pidfile_path):
            os.remove(pidfile_path)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
