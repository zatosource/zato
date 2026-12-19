# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Silence warnings before any imports
import warnings
warnings.filterwarnings('ignore', category=DeprecationWarning, message='.*multi-threaded.*fork.*')
warnings.filterwarnings('ignore', category=UserWarning, message='.*pkg_resources is deprecated.*')
warnings.filterwarnings('ignore', category=SyntaxWarning, message='.*invalid escape sequence.*', module='.*pytds.*')

import gc
import os
import threading
from importlib import metadata
from typing import cast as typing_cast

# A started server creates only long-lived objects until its arbiter forks the processes,
# and the arbiter enables the cyclic garbage collector again once it froze them.
if __name__ == '__main__':
    gc.disable()

# Monkey-patching modules individually can be about 20% faster,
# or, in absolute terms, instead of 275 ms it may take 220 ms.
from gevent.monkey import patch_builtins, patch_thread, patch_time, patch_os, patch_queue, patch_select, \
     patch_selectors, patch_signal, patch_socket, patch_ssl, patch_subprocess, patch_sys

# gevent looks up the entry points of its plugins before and after each patch, and each lookup reads
# the metadata of every installed distribution, so the patches select them from a single reading instead.
_all_entry_points = metadata.entry_points()
_read_entry_points = metadata.entry_points

def _select_entry_points(**params:'any_') -> 'metadata.EntryPoints':
    out = _all_entry_points.select(**params)
    return out

metadata.entry_points = typing_cast('any_', _select_entry_points)

# Note that the order of patching matters, just like in patch_all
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

# A patched thread is a greenlet in the main thread of the process, so the name that each started thread would give
# to the operating system thread it runs in would replace the name of the process.
typing_cast('any_', threading)._set_name = None

# Anything that looks up entry points later reads the distributions installed at that time.
metadata.entry_points = _read_entry_points

# Every process of the server runs the gevent integration of gRPC the moment it imports grpc.
from zato.server.grpc_import_hook import install_grpc_import_hook
install_grpc_import_hook()

# The TLS verification that each requests session is configured with uses whatever CA bundle the environment names.
from zato.common.util.tls_verify import patch_requests_session_verify
patch_requests_session_verify()

# stdlib
import logging
import locale
import sys
from logging.config import dictConfig

# Update logging.Logger._log to make it a bit faster
from zato.common.microopt import logging_Logger_log
from logging import Logger
Logger._log = logging_Logger_log

# YAML
import yaml

# Zato
from zato.common.api import SERVER_STARTUP, TRACE1, ZATO_CRYPTO_WELL_KNOWN_DATA
from zato.common.crypto.api import ServerCryptoManager
from zato.common.ext.configobj_ import ConfigObj
from zato.common.odb.api import ODBManager, PoolStore
from zato.common.repo import RepoManager
from zato.common.typing_ import cast_
from zato.common.ext.bunch import Bunch
from zato.common.db_env.management import set_environment_generation_file
from zato.common.defaults import secret_fields_exact, secret_fields_prefix, secret_fields_suffix
from zato.common.management.node import ActivationError, ModuleCtx as HACtx, wait_for_activation
from zato.common.util.api import asbool, get_config, is_encrypted, new_cid_server, parse_cmd_line_options, \
     register_diag_handlers, store_pidfile
from zato.common.util.env import populate_environment_from_file
from zato.common.util.platform_ import is_linux, is_mac, is_windows
from zato.common.util.open_ import open_r
from zato.server.arbiter_start import import_internal_service_modules, run_arbiter
from zato.server.base.parallel import ParallelServer
from zato.server.service.store import ServiceStore
from zato.server.startup_callable import StartupCallableTool

# Rust core
from zato_server_core.zato_server_core import HTTPServer, handle_http_request, init_rest_log, init_access_log

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from datetime import timedelta
    from zato.common.ext.bunch import Bunch
    from zato.common.typing_ import any_, anydict, anytuple, callable_, dictnone, strintnone, strlist
    from zato.server.config_runtime import ConfigRuntime
    from zato.server.worker_runtime import WorkerRuntime
    anydict = anydict
    anytuple = anytuple
    callable_ = callable_

# ################################################################################################################################
# ################################################################################################################################

# Silence out SQLAlchemy warnings
from sqlalchemy import exc as sa_exc
warnings.filterwarnings('ignore',  category=sa_exc.SAWarning, message='.*')

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    bind_host     = 'bind_host'
    bind_port     = 'bind_port'

    Env_Bind_Host = 'Zato_Config_Bind_Host'
    Env_Bind_Port = 'Zato_Config_Bind_Port'

    # The path of the Unix domain socket that the worker listens on in addition to its TCP port
    Env_Unix_Socket = 'Zato_Server_Unix_Socket'

    Env_Map = {
        bind_host:   Env_Bind_Host,
        bind_port:   Env_Bind_Port,
    }

    # The files of zato_server_core that every process of the server appends to
    REST_Log_Name   = 'rest.log'
    Access_Log_Name = 'access.log'

    # The option of the logging stanza of server.conf that turns those files off, and its value if absent
    Native_Log_Files_Key     = 'access_and_rest_log_files'
    Native_Log_Files_Default = True

    # The size limit of those files in a process that rotates them itself, and in a worker, whose arbiter rotates them
    Log_Max_Bytes   = 10 * 1024 * 1024
    Log_No_Rotation = 0

# ################################################################################################################################
# ################################################################################################################################

# The default upper bound on the size of a single incoming message, in megabytes
_default_max_msg_size_mb = 8

# How many bytes there are in one megabyte
_megabyte = 1024 * 1024

# ################################################################################################################################
# ################################################################################################################################

class ZatoApplication:

    def __init__(
        self,
        zato_server:'ParallelServer',
        repo_location:'str',
        config_main:'Bunch',
        crypto_config:'Bunch',
    ) -> 'None':
        self.zato_server = zato_server
        self.repo_location = repo_location
        self.config_main = config_main
        self.crypto_config = crypto_config
        self.zato_host = ''
        self.zato_port = -1
        self.zato_config = {}
        self._init_config()

# ################################################################################################################################

    def _get_config_value(self, config_key:'str') -> 'strintnone':

        # First, map the config key to its corresponding environment variable
        env_key = ModuleCtx.Env_Map[config_key]

        # First, check if we have such a value among environment variables ..
        if value := os.environ.get(env_key):
            return value

        # .. we are here if there was no such environment variable ..
        # .. but maybe there is a config key on its own ..
        if value := self.config_main.get(config_key):
            return value

        return None

# ################################################################################################################################

    def _init_config(self) -> 'None':

        for k, v in self.config_main.items():
            if k == 'bind' and v:
                if ':' not in v:
                    raise ValueError('No port found in main.bind')
                else:
                    host, port = v.split(':')
                    self.zato_host = host
                    self.zato_port = int(port)
            else:
                if 'deployment_lock' in k:
                    v = int(v)
                self.zato_config[k] = v

        # .. what interface to bind to ..
        if bind_host := self._get_config_value('bind_host'):
            self.zato_host = str(bind_host)

        # .. what is our main TCP port ..
        if bind_port := self._get_config_value('bind_port'):
            self.zato_port = int(bind_port)

        for name in('deployment_lock_expires', 'deployment_lock_timeout'):
            setattr(self.zato_server, name, self.zato_config[name])

# ################################################################################################################################

    def run_config_process(self, runtime:'ConfigRuntime') -> 'None':
        """ Runs the server in the config process that the arbiter forked, until the process is drained.
        """
        server = self.zato_server

        # The process is bound to its arbiter and to the region of its server ..
        runtime.bind(server)

        # .. the outgoing REST calls of the services that it runs append to the files that the arbiter rotates ..
        _init_native_logs(server, ModuleCtx.Log_No_Rotation, False)

        # .. it loads the configuration and reports ready, after which the arbiter starts the worker ..
        ParallelServer.start_server_process(server)
        runtime.on_started()

        # .. and it runs the changes of configuration until it is drained.
        runtime.serve()

# ################################################################################################################################

    def run_worker(self, worker:'WorkerRuntime') -> 'None':
        """ Runs the server in the worker process that the arbiter forked, until the worker is drained.
        """

        # stdlib
        from datetime import datetime, timezone

        # tzlocal
        from tzlocal import get_localzone

        server = self.zato_server

        # Build the request handler for the Rust HTTP server, which counts the requests in progress for a drain ..
        local_tz = get_localzone()
        now_utc = datetime.now(timezone.utc)
        local_offset = local_tz.utcoffset(now_utc)
        utc_offset:'timedelta' = cast_('timedelta', local_offset)
        local_tz_offset_secs = int(utc_offset.total_seconds())

        def request_handler(request_ctx:'anydict') -> 'anytuple':
            worker.in_flight += 1
            try:
                out = handle_http_request(server, request_ctx, new_cid_server, local_tz_offset_secs)
            finally:
                worker.in_flight -= 1
            return out

        # .. which the API portal relays its requests through as well, once the server process has started ..
        server.http_request_handler = request_handler

        # .. the worker is bound to its arbiter and to the region of its server ..
        worker.bind(server)

        # .. the REST and access logs of the worker append to the files that the arbiter rotates ..
        _init_native_logs(server, ModuleCtx.Log_No_Rotation, True)

        # .. the worker loads its configuration between two changes of the config process, after which it reports ready ..
        load_cid = worker.request_load()
        ParallelServer.start_server_process(server)
        worker.on_started(load_cid)

        # Build server software header
        server_software = server.fs_server_config.misc.get('http_server_header', 'Apache')

        host = str(self.zato_host)
        port = int(self.zato_port)

        # The maximum size of a single incoming message, given in megabytes ..
        if max_msg_size := os.environ.get('Zato_TCP_Max_Msg_Size'):
            max_msg_size = int(max_msg_size)
        else:
            max_msg_size = _default_max_msg_size_mb

        # .. which we convert to bytes for the HTTP server.
        max_msg_size = max_msg_size * _megabyte

        # The Unix domain socket is configured only in containers, other installations listen on TCP only.
        unix_socket_path = os.environ.get(ModuleCtx.Env_Unix_Socket)

        # The worker binds the port, and the Unix domain socket if there is one, and serves until it is drained.
        # Its connections wait for their clients without a time limit.
        bind_address = (host, port)
        idle_timeout = None
        read_timeout = None
        http_server = HTTPServer(
            bind_address, request_handler, server_software, max_msg_size, unix_socket_path, idle_timeout, read_timeout)
        worker.serve(http_server)

# ################################################################################################################################

def _get_native_log_files(server_config:'Bunch', logs_dir:'str') -> 'strlist':
    """ Returns the files of zato_server_core that the processes of a server append to, the REST log first
    and the access log second, or no files if the logging stanza of server.conf turns them off.
    """
    is_enabled = ModuleCtx.Native_Log_Files_Default

    # Installations created before the option existed have no such key
    if 'logging' in server_config:
        logging_stanza = server_config.logging
        if ModuleCtx.Native_Log_Files_Key in logging_stanza:
            is_enabled = asbool(logging_stanza[ModuleCtx.Native_Log_Files_Key])

    if is_enabled:
        out = [
            os.path.join(logs_dir, ModuleCtx.REST_Log_Name),
            os.path.join(logs_dir, ModuleCtx.Access_Log_Name),
        ]
    else:
        out = []

    return out

# ################################################################################################################################

def _init_native_logs(server:'ParallelServer', max_bytes:'int', needs_access_log:'bool') -> 'None':
    """ Opens the files of zato_server_core that the current process appends to, the access log only if it needs it,
    unless the server writes no such files.
    """
    if server.native_log_files:
        rest_log_path, access_log_path = server.native_log_files
        init_rest_log(rest_log_path, max_bytes)

        if needs_access_log:
            init_access_log(access_log_path, max_bytes)

# ################################################################################################################################

def get_bin_dir() -> 'str':

    # This is where the py or python.exe command is
    bin_dir = os.path.dirname(sys.executable)

    return bin_dir

# ################################################################################################################################

def get_code_dir(bin_dir:'str') -> 'str':

    # Now, built the path up to the code_dir, which is is the directory with our code, not the directory where the server is.
    if is_linux or is_mac:
        levels = ['..']
    else:
        levels = ['..', '..', '..']

    code_dir = os.path.join(bin_dir, *levels)
    code_dir = os.path.abspath(code_dir)

    return code_dir

# ################################################################################################################################

def get_util_dir(code_dir:'str') -> 'str':
    util_dir = os.path.join(code_dir, 'util')
    return util_dir

# ################################################################################################################################

def _wait_for_activation(activation_path:'str', logger:'Logger') -> 'None':
    """ Imports the modules of the internal services and waits until the node delivers its generation through
    the activation path. The server runs no startup hook, opens no database and binds no port before that.
    A delivery without a valid generation ends the process.
    """

    # The modules that the arbiter would import are imported while the server waits ..
    import_internal_service_modules()

    logger.info('Waiting for activation through `%s`', activation_path)

    # .. the node delivers its generation once its host becomes the active one ..
    try:
        generation = wait_for_activation(activation_path)

    # .. a delivery without one ends the process before any connection to a database ..
    except ActivationError as e:
        logger.error('Activation failed -> %s', e)
        sys.exit(HACtx.Activation_Error_Exit_Code)

    # .. and the server starts under the generation delivered.
    logger.info('Activated under generation %s', generation)

# ################################################################################################################################

def get_env_manager_base_dir(code_dir:'str') -> 'str':
    if is_windows:
        base_dir = os.path.join(code_dir, 'bundle-ext', 'python-windows')
        return base_dir
    else:
        return code_dir

# ################################################################################################################################

def run(base_dir:'str', start_server:'bool'=True, options:'dictnone'=None) -> 'ParallelServer | None':

    # Zato
    from zato.common.util.cli import read_stdin_data

    options = options or {}

    # Store a pidfile before doing anything else
    store_pidfile(base_dir)

    # Now, import environment variables and store the variable for later use.
    # Without an explicit env file, an env file previously saved under the config repo,
    # e.g. by the Config DB screens, is loaded instead so its values survive restarts.
    env_file = options.get('env_file', '')

    if not env_file:
        from zato.common.config_db import get_default_env_file_path
        default_env_file = get_default_env_file_path(os.path.join(base_dir, 'config', 'repo'))
        if os.path.exists(default_env_file):
            env_file = default_env_file

    if env_file:
        initial_env_variables = populate_environment_from_file(env_file)
    else:
        initial_env_variables = []

    # The server records its generation in the directory of its environment
    set_environment_generation_file(base_dir)

    # For dumping stacktraces
    if is_linux:
        register_diag_handlers()

    # Capture warnings to log files
    logging.captureWarnings(True)

    #
    # Look up the standalone zato_environment.py module to import its manager object.
    # The module needs to be standalone because it runs when install.sh does,
    # that is, before the entire codebase is compiled, which is why we, in runtime,
    # need to add its path here explicitly.
    #

    bin_dir  = get_bin_dir()
    code_dir = get_code_dir(bin_dir)
    util_dir = get_util_dir(code_dir)
    env_manager_base_dir = get_env_manager_base_dir(code_dir)

    # .. make it importable ..
    sys.path.insert(0, util_dir)

    # .. now, we can import the environment manager class ..
    from zato_environment import EnvironmentManager # type: ignore

    # .. build the object that we now have access to ..
    env_manager:'any_' = EnvironmentManager(env_manager_base_dir, bin_dir)

    # .. and run the initial runtime setup, based on environment variables.
    env_manager.runtime_setup_with_env_variables()

    # Start initializing the server now
    os.chdir(base_dir)

    # We know we don't need warnings because users may explicitly configure no certificate validation.
    # We don't want for urllib3 to warn us about it.
    import requests as _r
    _r.packages.urllib3.disable_warnings() # type: ignore

    repo_location = os.path.join(base_dir, 'config', 'repo')

    # Configure the logging first, before configuring the actual server.
    logging.addLevelName('TRACE1', TRACE1) # type: ignore
    logging_conf_path = os.path.join(repo_location, 'logging.conf')

    from zato.common.util.logging_ import apply_logging_env_overrides, attach_service_context_filter

    with open_r(logging_conf_path) as f:
        _logging_config:'str' = f.read()

        logging_config = yaml.safe_load(_logging_config)
        logging_config = apply_logging_env_overrides(logging_config)
        dictConfig(logging_config)

    attach_service_context_filter()

    logger = logging.getLogger(__name__)

    crypto_manager = ServerCryptoManager(repo_location, secret_key=options['secret_key'], stdin_data=read_stdin_data())
    secrets_config = ConfigObj(os.path.join(repo_location, 'secrets.conf'), use_zato=False)
    server_config = get_config(repo_location, 'server.conf', crypto_manager=crypto_manager, secrets_conf=secrets_config)
    pickup_config = get_config(repo_location, 'pickup.conf')

    io_config = Bunch()
    io_config.secret = Bunch()
    io_config.secret.exact = secret_fields_exact
    io_config.secret.prefix = secret_fields_prefix
    io_config.secret.suffix = secret_fields_suffix

    server_config.main.token = server_config.main.token.encode('utf8')

    # A server that a node keeps warm waits here until the node activates it
    if activation_path := os.environ.get(HACtx.Env_Activation_Path):
        _wait_for_activation(activation_path, logger)

    # Create the startup callable tool as soon as practical
    startup_callable_tool = StartupCallableTool(server_config)

    # Run the hook before there is any server object created
    startup_callable_tool.invoke(SERVER_STARTUP.PHASE.FS_CONFIG_ONLY, kwargs={
        'server_config': server_config,
        'pickup_config': pickup_config,
        'io_config': io_config,
        'base_dir': base_dir,
    })

    user_locale = server_config.misc.get('locale', None)
    if user_locale:
        _ = locale.setlocale(locale.LC_ALL, user_locale)
        value = 12345
        logger.info('Locale is `%s`, amount of %s -> `%s`', user_locale, value, locale.currency(
            value, grouping=True))

    if server_config.misc.http_proxy:
        os.environ['http_proxy'] = server_config.misc.http_proxy

    # Basic components needed for the server to boot up
    odb_manager = ODBManager()
    odb_manager.well_known_data = ZATO_CRYPTO_WELL_KNOWN_DATA
    sql_pool_store = PoolStore()

    # Create it upfront here
    server = ParallelServer()

    service_store = ServiceStore(
        services={},
        odb=odb_manager,
        server=server,
        is_testing=False
    )

    server.odb = odb_manager
    server.service_store = service_store
    server.service_store.server = server
    server.sql_pool_store = sql_pool_store
    server.stderr_path = options.get('stderr_path') or ''

    # Assigned here because it is a circular dependency
    odb_manager.parallel_server = server

    stop_after = options.get('stop_after') or os.environ.get('Zato_Stop_After')  or os.environ.get('ZATO_STOP_AFTER')
    if stop_after:
        stop_after = int(stop_after)

    zato_app = ZatoApplication(server, repo_location, server_config.main, server_config.crypto)

    server.has_fg = options.get('fg') or False
    server.env_file = env_file
    server.env_variables_from_files[:] = initial_env_variables
    server.deploy_auto_from = options.get('deploy_auto_from') or ''
    server.crypto_manager = crypto_manager
    server.host = zato_app.zato_host
    server.port = zato_app.zato_port
    server.use_tls = server_config.crypto.use_tls
    server.repo_location = repo_location
    server.pickup_config = pickup_config
    server.base_dir = base_dir
    server.user_conf_location = server.set_up_user_config_location()
    server.logs_dir = os.path.join(server.base_dir, 'logs')
    server.native_log_files = _get_native_log_files(server_config, server.logs_dir)
    server.tls_dir = os.path.join(server.base_dir, 'config', 'repo', 'tls')
    server.static_dir = os.path.join(server.base_dir, 'config', 'repo', 'static')
    server.fs_server_config = server_config
    server.fs_sql_config = get_config(repo_location, 'sql.conf', needs_user_config=False)
    server.logging_conf_path = logging_conf_path
    server.io_config = io_config
    server.user_config.update(server_config.user_config_items)
    server.sync_internal = options['sync_internal']
    server.env_manager = env_manager
    server.startup_callable_tool = startup_callable_tool
    server.stop_after = stop_after # type: ignore

    server.env_name = os.environ.get('Zato_Env_Name', '')

    if scheduler_api_password := server.fs_server_config.scheduler.get('scheduler_api_password'):
        if is_encrypted(scheduler_api_password):
            server.fs_server_config.scheduler.scheduler_api_password = crypto_manager.decrypt(scheduler_api_password)

    server.return_tracebacks = asbool(server_config.misc.get('return_tracebacks', True))
    server.default_error_message = server_config.misc.get('default_error_message', 'An error has occurred')

    # Turn the repo dir into an actual repository and commit any new/modified files
    RepoManager(repo_location).ensure_repo_consistency()

    os_environ = server_config.get('os_environ') or {}
    for key, value in os_environ.items():
        os.environ[key] = value

    # Run the hook right before the server actually starts
    startup_callable_tool.invoke(SERVER_STARTUP.PHASE.IMPL_BEFORE_RUN, kwargs={
        'zato_app': zato_app,
    })

    # A server that is not started runs in this process, which rotates its own files of zato_server_core ..
    if not start_server:
        _init_native_logs(server, ModuleCtx.Log_Max_Bytes, True)
        return server

    # .. while a started server runs as an arbiter that forks its worker and returns its exit code once it stopped.
    exit_code = run_arbiter(zato_app)
    sys.exit(exit_code)

# ################################################################################################################################

if __name__ == '__main__':

    env_key_name = 'ZATO_SERVER_BASE_DIR'
    env_server_base_dir = os.environ.get(env_key_name)

    if env_server_base_dir:

        logging.info('Using environment key %s -> %s', env_key_name, env_server_base_dir)

        server_base_dir = env_server_base_dir
        cmd_line_options = {
            'fg': True,
            'sync_internal': True,
            'secret_key': '',
            'stderr_path': None,
            'env_file': '',
            'stop_after': None,
            'deploy_auto_from': ''
        }
    else:
        server_base_dir = sys.argv[1]
        cmd_line_options = sys.argv[2]
        cmd_line_options = parse_cmd_line_options(cmd_line_options)

    if not os.path.isabs(server_base_dir):
        server_base_dir = os.path.abspath(os.path.join(os.getcwd(), server_base_dir))

    _ = run(server_base_dir, options=cmd_line_options)

# ################################################################################################################################
# ################################################################################################################################
