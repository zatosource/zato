# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
import os
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
from json import dumps as json_dumps, loads as json_loads
from logging import INFO, WARN
from pathlib import Path
from platform import system as platform_system
from time import monotonic
from traceback import format_exc
from uuid import uuid4

# gevent
from gevent import sleep, spawn
from gevent.lock import RLock

# Redis
from redis.exceptions import RedisError

# Zato
from zato.common.config_dispatcher import ConfigDispatchReceiver, ConfigDispatcher
from zato.common.ext.bunch import Bunch, bunchify
from zato.common.api import API_Key, DATA_FORMAT, EnvFile, EnvVariable, GENERIC, Groups, HotDeploy, KAFKA, \
    OAuth, On_Prem_Gateway, PubSub, SCHEDULER, SEC_DEF_TYPE, SERVER_STARTUP, ZATO_ODB_POOL_NAME
from zato.common.audit_log.api import AuditLog
from zato.common.audit_log.scheduler import record_job_complete, record_job_start, record_job_timeout
from zato.common.bearer_token import BearerTokenManager, normalize_scopes
from zato.common.broker_message import HOT_DEPLOY, PUBSUB, SCHEDULER as SCHEDULER_MSG, Server as BrokerMessageServer
from zato.common.common_db.store import SharedObjectStore
from zato.common.const import SECRETS
from zato.common.db_env.outage import call_until_available
from zato.common.exception import JobRunFailed, Reportable
from zato.common.facade import SecurityFacade
from zato.common.json_internal import loads
from zato.common.log_streaming import LogStreamingManager
from zato.common.marshal_.api import MarshalAPI
from zato.common.odb.api import PoolStore
from zato.common.odb.model import Job, PubSubPermission, PubSubSubscription, SecurityBase
from zato.common.odb.query.generic import connection_list
from zato.common.pubsub.matcher import PatternMatcher
from zato.common.pubsub.sql.backend import SQLPubSubBackend
from zato.common.pubsub.subscriptions_store import SubscriptionsStore
from zato.common.rate_limiting.common import client_address_headers
from zato.common.rate_limiting.manager import RateLimitingManager
from zato.common.rule_engine.api import RulesManager
from zato.common.typing_ import cast_, intnone, optional, tuple_
from zato.common.user_config import UserConfig, UserConfigFile
from zato.common.util.api import absolutize, as_bool, get_config_from_file, get_user_config_name, \
    fs_safe_name, invoke_startup_services as _invoke_startup_services, make_list_from_string_list, new_cid_server, \
    parse_job_extra, register_diag_handlers, spawn_greenlet, StaticConfig, utcnow
from zato.common.util.channel import ensure_openapi_channel_exists
from zato.common.util.env import populate_environment_from_file
from zato.common.util.file_transfer import path_string_list_to_list
from zato.common.util.file_system import get_file_digest, get_python_files
from zato.common.util.gateway import ensure_mcp_gateway_exists, ensure_mcp_oauth_metadata_channel_exists
from zato.common.util.hot_deploy_ import extract_pickup_from_items
from zato.common.util.json_ import BasicParser
from zato.common.util.log_destinations import delete_log_destination, get_log_destinations, ping_log_destination, \
    set_log_destination
from zato.common.util.logging_ import get_logging_levels, set_logging_levels, test_logging_levels
from zato.common.util.platform_ import is_posix
from zato.common.util.scheduler import ensure_alerting_job_exists, ensure_cert_check_job_exists, ensure_dlq_rule_job_exists, \
    ensure_ms_health_job_exists, ensure_test_transfer_job_exists
from zato.common.util.time_ import TimeUtil
from zato.common.util.url_dispatcher import build_methods_allowed_re
from zato.common.worker_slot import is_config_owner, is_config_process, is_first_start
from zato.hl7.common import add_config_location as hl7_add_config_location
from zato.distlock import LockManager
from zato.server.base.parallel.config import ConfigLoader
from zato.server.base.parallel.delivery import PushDelivery
from zato.server.base.parallel.stream_consumer import claim_own_pending, get_consumer_name, spawn_then_ack
from zato.server.base.config_manager import ConfigManager
from zato.server.config import ConfigStore
from zato.server.connection.ccda import log_converter_status
from zato.server.connection.mcp.session import MCPSessionReaper
from zato.server.connection.outgoing_delivery import register_delivery_handlers
from zato.server.generic.connection import GenericConnection
from zato.server.groups.base import GroupsManager
from zato.server.groups.ctx import SecurityGroupsCtxBuilder
from zato.server.queue_bridge.client import ModuleCtx as QueueBridgeStreamCtx, QueueBridgeClient, QueueBridgeNotConfigured
from zato.server.queue_bridge.recv import ChannelListeners
from zato.server.quota_tiers import QuotaTiersManager
from zato.server.rule_engine_api import start_rule_engine_change_listener
from zato.server.scheduler_.adapter import SchedulerODBAdapter
from zato.server.scheduler_.client import ModuleCtx as SchedulerStreamCtx, SchedulerClient
from zato.server.scheduler_.run_state import SchedulerRunState

# Zato - Rust
from zato_common_core.zato_common_core import SubscriptionList

# ################################################################################################################################
# ################################################################################################################################

if 0:

    from zato.common.ext.bunch import Bunch as bunch_
    from zato.common.crypto.api import ServerCryptoManager
    from zato.common.odb.api import ODBManager
    from zato.common.typing_ import any_, anydict, anylist, anyset, callable_, intset, list_, strdict, strbytes, \
        strlist, strorlistnone, strnone, strorlist, strset, strstrdict, strtuple
    from zato.server.connection.http_soap.url_data import URLData
    from zato.server.scheduler_.run_state import ClaimResult
    from zato.server.service.store import ServiceStore
    from zato.input_output import IOProcessor  # type: ignore[attr-defined]
    from zato.server.startup_callable import StartupCallableTool
    from zato.server.worker_runtime import WorkerRuntime
    from zato.server.config_runtime import ConfigRuntime

    bunch_ = bunch_
    ClaimResult = ClaimResult
    ConfigRuntime = ConfigRuntime
    ODBManager = ODBManager
    ServerCryptoManager = ServerCryptoManager
    ServiceStore = ServiceStore
    URLData = URLData
    IOProcessor = IOProcessor
    StartupCallableTool = StartupCallableTool
    WorkerRuntime = WorkerRuntime

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)
redis_logger = logging.getLogger('zato_redis')


# ################################################################################################################################
# ################################################################################################################################

megabyte = 10 ** 6

floatpair = tuple_[float, float]

# The default hot-deployment batch size, in kilobytes.
_default_max_batch_size = 1000

# How many bytes one kilobyte has.
_bytes_per_kilobyte = 1000

# ################################################################################################################################
# ################################################################################################################################

_needs_details = as_bool(os.environ.get('Zato_Needs_Details', False))

# How often, at most, a still-failing Redis stream listener logs a reminder (in seconds).
_listener_error_log_interval = 60.0

# How long a worker waits before it connects to the scheduler again after Redis refused the connection (in seconds).
_scheduler_start_retry_interval = 1.0

# The consumer group in which the workers read the fire and timeout streams of the scheduler.
_scheduler_fire_group = 'server-fire'

# The prefixes of an encrypted secret
_secret_prefixes = (SECRETS.Encrypted_Indicator, SECRETS.PREFIX)

# The OAuth scope sent to the token endpoint when the definition has none.
_default_kafka_oauth_scope = ''

# ################################################################################################################################
# ################################################################################################################################

def _enrich_kafka_basic_auth(config_manager:'ConfigManager', config:'anydict', security_id:'int') -> 'None':
    """ Fills in the SASL username and password from a Basic Auth definition.
    """
    sec_def = config_manager.basic_auth_get_by_id(security_id)
    config['username'] = sec_def['username']
    config['password'] = sec_def['password']

# ################################################################################################################################

def _enrich_kafka_oauth(config_manager:'ConfigManager', config:'anydict', security_id:'int') -> 'None':
    """ Fills in the OAuth client credentials and token endpoint from a Bearer token definition.
    """
    sec_def = config_manager.oauth_get_by_id(security_id)

    # Kafka clients authenticate with a client secret only, so a definition that signs assertions cannot be used here
    if sec_def.get('client_auth_method') == OAuth.Client_Auth_Method.Private_Key_JWT:
        raise Exception(f'Kafka connection `{config["name"]}` cannot use bearer token definition `{sec_def["name"]}` ' + \
            'because it authenticates with a private key JWT and Kafka supports client secrets only')

    if scopes := sec_def.get('scopes'):
        scopes = normalize_scopes(scopes)
    else:
        scopes = _default_kafka_oauth_scope

    config['oauth_token_url'] = sec_def['auth_server_url']
    config['oauth_client_id'] = sec_def['username']
    config['oauth_client_secret'] = sec_def['password']
    config['oauth_scope'] = scopes

# ################################################################################################################################

_kafka_enrich_by_auth_type = {
    SEC_DEF_TYPE.BASIC_AUTH: _enrich_kafka_basic_auth,
    SEC_DEF_TYPE.OAUTH: _enrich_kafka_oauth,
}

# ################################################################################################################################
# ################################################################################################################################

class ParallelServer(ConfigDispatchReceiver, ConfigLoader):
    """ Main server process.
    """
    odb: 'ODBManager'
    config: 'ConfigStore'
    crypto_manager: 'ServerCryptoManager'
    sql_pool_store: 'PoolStore'

    config_manager: 'ConfigManager'
    service_store: 'ServiceStore'
    service_audit_log: 'AuditLog'

    config_dispatcher: 'ConfigDispatcher'
    zato_lock_manager: 'LockManager'
    startup_callable_tool: 'StartupCallableTool'
    bearer_token_manager: 'BearerTokenManager'
    security_facade: 'SecurityFacade'

    stop_after: 'intnone'
    deploy_auto_from: 'str' = ''

    env_name: 'str'

    groups_manager: 'GroupsManager'
    security_groups_ctx_builder: 'SecurityGroupsCtxBuilder'
    rate_limiting_manager: 'RateLimitingManager'
    quota_tiers_manager: 'QuotaTiersManager'

    # The binding of this process to its arbiter and to the region of the server
    worker: 'WorkerRuntime | ConfigRuntime'

    pubsub_backend: 'SQLPubSubBackend'
    pubsub_subscription_list: 'SubscriptionList'
    shared_objects: 'SharedObjectStore'
    _scheduler_run_state: 'SchedulerRunState'
    pubsub_push_delivery: 'PushDelivery'
    pubsub_pattern_matcher: 'PatternMatcher'
    pubsub_subscriptions: 'SubscriptionsStore'

    work_dir:'str'
    encrypt_at_rest: 'bool'

# ################################################################################################################################

    @property
    def url_data(self) -> 'URLData':
        return self.config_manager.request_dispatcher.url_data

# ################################################################################################################################

    def __init__(self) -> 'None':
        self.logger = logger
        self.host = ''
        self.port = -1
        self.use_tls = False
        self.repo_location = ''
        self.user_conf_location:'strlist' = []
        self.user_conf_location_extra:'strset' = set()
        self.soap11_content_type = ''
        self.soap12_content_type = ''
        self.plain_xml_content_type = ''
        self.json_content_type = ''
        self.service_modules = []
        self.service_sources = []   # Set in a config file
        self.base_dir = ''
        self.logs_dir = ''
        self.native_log_files:'strlist' = []
        self.tls_dir = ''
        self.static_dir = ''
        self.hot_deploy_config = Bunch()

        # The digest of the contents of each file this process deployed, by its full path
        self.deployed_file_digests:'strstrdict' = {}

        self.fs_server_config:'any_' = None
        self.fs_sql_config = Bunch()
        self.pickup_config = Bunch()
        self.logging_conf_path = 'server-'
        self.io_config = cast_('any_', None)
        self.connector_server_grace_time = None
        self.id = -1
        self.name = ''
        self.process_cid = new_cid_server()
        self.startup_jobs = {}

        # The configuration each MCP gateway's wrapper was last built from, keyed by gateway name -
        # a config reload compares against these to leave unchanged gateways untouched.
        self._mcp_gateway_source_configs:'anydict' = {}

        self.deployment_lock_expires = -1
        self.deployment_lock_timeout = -1
        self.deployment_key = ''
        self.static_config = Bunch()
        self.component_enabled = Bunch()
        self.client_address_headers = client_address_headers
        self.return_tracebacks = False
        self.default_error_message = ''
        self.time_util = TimeUtil()
        self.pid = -1
        self.sync_internal = False
        self.shmem_size = -1.0
        self.has_fg = False
        self.env_file = ''
        self.env_variables_from_files:'strlist' = []
        self._hash_secret_method = ''
        self._hash_secret_rounds = -1
        self._hash_secret_salt_size = -1
        self.platform_system = platform_system().lower()
        self.user_config = UserConfig()
        self.stderr_path = ''
        self.marshal_api = MarshalAPI()
        self.env_manager = None # This is taken from util/zato_environment.py:EnvironmentManager
        self.enforce_service_invokes = False
        self.json_parser = BasicParser()
        self.api_key_header = 'Zato-Default-Not-Set-API-Key-Header'
        self.api_key_header_key = 'HTTP_' + self.api_key_header.upper().replace('-', '_')
        self.needs_x_zato_cid = False

        # The handler that every HTTP request goes through, assigned before the server process starts
        self.http_request_handler = cast_('callable_', None)

        self._queue_bridge = cast_('QueueBridgeClient', None)
        self._queue_bridge_started = False
        self._channel_listeners = cast_('ChannelListeners', None)
        self._scheduler_started = False
        self.rate_limiting_manager = RateLimitingManager()

        # The cleanup procedure may be called more than once during a shutdown
        # and this will be set to True the first time around.
        self._is_process_closing = False

        # Internal caches - not to be used by user services
        self.internal_cache_patterns = {}
        self.internal_cache_lock_patterns = RLock()

        # Gateway services allowed per channel (by channel ID)
        self.gateway_services_allowed = {}
        self.gateway_services_allowed_lock = RLock()

        # Allows users store arbitrary data across service invocations
        self.user_ctx = Bunch()
        self.user_ctx_lock = RLock()

        # HTTP methods allowed as a Python list
        self.http_methods_allowed = []

        # As above, but as a regular expression pattern
        self.http_methods_allowed_re = ''

        self.access_logger = logging.getLogger('zato_access_log')
        self.access_logger_log = self.access_logger._log
        self.needs_access_log = self.access_logger.isEnabledFor(INFO)
        self.needs_all_access_log = True
        self.access_log_ignore = set()
        self.rest_log_ignore   = set()
        self.has_prometheus = True
        self.is_enabled_for_warn = logging.getLogger('zato').isEnabledFor(WARN)
        self.is_admin_enabled_for_info = logging.getLogger('zato_admin').isEnabledFor(INFO)

        # Rule engine
        self.rules = RulesManager()

        # The main config store
        self.config = ConfigStore()

        # Log streaming manager
        self.log_streaming_manager = LogStreamingManager()

# ################################################################################################################################

    def redeploy_services_on_startup(self, server:'ParallelServer') -> 'anyset':
        """ Removes the deployed service rows of this server from the ODB and deploys
        the internal and user-defined services again.
        """
        def import_initial_services_jobs() -> 'anyset':

            # Zato
            from zato.common.util.api import find_internal_modules
            from zato.server.service import internal

            # All non-internal services that we have deployed
            locally_deployed = []

            # Internal modules with that are potentially to be deployed
            deploy_internal = find_internal_modules(internal)
            internal_service_modules = []

            # All internal modules were found, now we can build a list of what is to be enabled.
            if deploy_internal:
                for module_name in deploy_internal:
                    internal_service_modules.append(module_name)
            else:
                raise Exception('No internal modules found to be imported')

            # The audit log for invocations of user-defined services.
            self.service_audit_log = AuditLog(self.name)

            # Whether C-CDA documents can be converted on this server
            log_converter_status()

            internal = self.service_store.import_internal_services(internal_service_modules, self.base_dir, self.sync_internal)
            locally_deployed.extend(internal)

            logger.info('Deploying user-defined services (%s) (%s)', self.name, self.service_sources)

            user_defined_deployed:'anylist' = self.service_store.import_services_from_anywhere(
                self.service_modules + self.service_sources, self.base_dir).to_process

            locally_deployed.extend(user_defined_deployed)
            len_user_defined_deployed = len(user_defined_deployed)

            suffix = '' if len_user_defined_deployed == 1 else 's'

            # This will be always logged ..
            logger.info('Deployed %d user-defined service%s (%s)', len_user_defined_deployed, suffix, self.name)

            # .. whereas details are optional.
            if as_bool(os.environ.get('Zato_Log_User_Services_Deployed', False)):
                for item in sorted(elem.name for elem in user_defined_deployed):
                    logger.info('Deployed user service: %s', item)

            return set(locally_deployed)

        # Remove all the deployed services from the DB ..
        self.odb.drop_deployed_services(server.id)

        # .. and deploy them back.
        locally_deployed = import_initial_services_jobs()

        return locally_deployed

# ################################################################################################################################

    def add_pickup_conf_from_env(self) -> 'None':

        # These exact names may exist in the environment ..
        name_list = ['Zato_Project_Root', 'Zato_Hot_Deploy_Dir', 'ZATO_HOT_DEPLOY_DIR']

        # .. same for these prefixes ..
        prefix_list = ['Zato_Project_Root_', 'Zato_Hot_Deploy_Dir_']

        # .. go through the specific names and add any matching ..
        for name in name_list:
            if path := os.environ.get(name, ''):
                self.add_pickup_conf_from_local_path(path, name)

        # .. go through the list of prefixes and add any matching too.
        for prefix in prefix_list:
            for name, path in os.environ.items():
                if name.startswith(prefix):
                    self.add_pickup_conf_from_local_path(path, name)

# ################################################################################################################################

    def add_pickup_conf_from_auto_deploy(self) -> 'None':

        # Look up Python hot-deployment directories ..
        path = os.path.join(self.deploy_auto_from, 'code')

        # .. and make it possible to deploy from them.
        self.add_pickup_conf_from_local_path(path, 'AutoDeploy')

# ################################################################################################################################

    def add_pickup_conf_from_local_path(self, paths:'str', source:'str', path_patterns:'strorlistnone'=None) -> 'None':

        # Bunchz
        from zato.common.ext.bunch import bunchify

        # Local variables
        path_patterns = path_patterns or HotDeploy.Default_Patterns
        path_patterns = path_patterns if isinstance(path_patterns, list) else [path_patterns]

        # We have hot-deployment configuration to process ..
        if paths:

            # .. log what we are about to do ..
            msg = f'Processing hot-deployment configuration paths `{paths!r}` (source -> {source})'
            logger.info(msg)

            # .. support multiple entries ..
            path_list = make_list_from_string_list(paths, ':')

            # .. add  the actual configuration ..
            for path in path_list:

                # .. make sure the path is actually given on input, e.g. it is not None or '' ..
                if not path:
                    msg = f'Ignoring empty hot-deployment configuration path `{path}` (source -> {source})'
                    logger.info(msg)
                    continue

                # .. log what we are about to do ..
                msg = f'Adding hot-deployment configuration from `{path}` (source -> {source})'
                logger.info(msg)

                # .. stay on the safe side because, here, we do not know where it will be used ..
                _fs_safe_name = fs_safe_name(path)

                # .. use this prefix to indicate that it is a directory to hot-deploy from ..
                key_name = '{}.{}'.format(HotDeploy.UserPrefix, _fs_safe_name)

                # .. store the configuration for later use now ..
                pickup_from = {
                    'pickup_from': path
                }
                self.pickup_config[key_name] = bunchify(pickup_from)

                # .. go through all the path patterns that point to user configuration (including enmasse) ..
                for path_pattern in path_patterns:

                    # .. get a list of matching paths ..
                    user_conf_paths = Path(path).rglob(path_pattern)
                    user_conf_paths = list(user_conf_paths)

                    # .. go through all the paths that matched ..
                    for user_conf_path in user_conf_paths:

                        # .. and add each of them to hot-deployment.
                        self._add_user_conf_from_path(str(user_conf_path), source)

# ################################################################################################################################

    def add_user_conf_from_env(self) -> 'None':

        # Local variables
        env_keys = ['Zato_User_Conf_Dir', 'ZATO_USER_CONF_DIR']

        # Look up user-defined configuration directories ..
        paths = os.environ.get('ZATO_USER_CONF_DIR', '')

        # .. try the other name too ..
        if not paths:
            paths = os.environ.get('Zato_User_Conf_Dir', '')

        # Go through all the possible environment keys ..
        for key in env_keys:

            # .. if we have user-config details to process ..
            if paths := os.environ.get(key, ''):

                # .. support multiple entries ..
                paths = paths.split(':')
                paths = [elem.strip() for elem in paths]

                # .. and the actual configuration.
                for path in paths:
                    source = f'env. variable found -> {key}'
                    self._add_user_conf_from_path(path, source)

# ################################################################################################################################

    def _add_user_conf_from_path(self, path:'str', source:'str') -> 'None':

        # Bunch
        from zato.common.ext.bunch import bunchify

        # Ignore files other than the below ones
        suffixes = ['ini', 'conf', 'yaml', 'yml']
        patterns = ['*.' + elem for elem in suffixes]
        patterns_str = ', '.join(patterns)

        # Log what we are about to do ..
        msg = f'Adding user-config from `{path}` ({source})'
        logger.info(msg)

        # .. look up files inside the directory and add the path to each
        # .. to a list of what should be loaded on startup ..
        if os.path.exists(path) and os.path.isdir(path):
            file_item_list = os.listdir(path)
            for file_item in file_item_list:
                for suffix in suffixes:
                    if file_item.endswith(suffix):
                        self.user_conf_location_extra.add(path)

        # .. stay on the safe side because, here, we do not know where it will be used ..
        _fs_safe_name = fs_safe_name(path)

        # .. use this prefix to indicate that it is a directory to deploy user configuration from  ..
        key_name = '{}.{}'.format(HotDeploy.UserConfPrefix, _fs_safe_name)

        # .. use a specific service if it is an enmasse file ..
        if 'enmasse' in path:
            service = 'zato.pickup.update-enmasse'

        # .. or default to the one for user config if it is not ..
        else:
            service= 'zato.pickup.update-user-conf'

        # .. and store the configuration for later use now.
        pickup_from = {
            'pickup_from': path,
            'patterns': patterns_str,
            'parse_on_pickup': False,
            'delete_after_pickup': False,
            'services': service,
        }

        self.pickup_config[key_name] = bunchify(pickup_from)

# ################################################################################################################################

    def add_pickup_conf_from_env_variables(self) -> 'None':

        # Code hot-deployment
        self.add_pickup_conf_from_env()

        # User configuration
        self.add_user_conf_from_env()

# ################################################################################################################################

    def add_pickup_conf_for_env_file(self) -> 'None':

        # If we have a file with environment variables, we want to listed to the changes to its contents ..
        if self.env_file:

            # .. but we need to have an absolute path ..
            if not os.path.isabs(self.env_file):
                logger.info(f'Env. file is not an absolute path, hot-deployment will not be enabled -> `{self.env_file}')
                return

            else:
                # .. extract the directory the file is in ..
                parent_dir = os.path.dirname(self.env_file)
                parent_dir = Path(parent_dir)
                parent_dir_name = parent_dir.name

                # .. and extract its own parent as well because this is needed in the call below ..
                grand_parent_dir = os.path.dirname(parent_dir)

                # .. and add it to hot-deployment.
                self.add_pickup_conf_from_local_path(grand_parent_dir, 'EnvFile', parent_dir_name)

# ################################################################################################################################

    def update_environment_variables_from_file(self, file_path:'str') -> 'None':

        # Prepare information about the variables that are to be deleted ..
        to_delete = deepcopy(self.env_variables_from_files)

        # .. load new variables, deleting the old ones along the way ..
        new_variables = populate_environment_from_file(file_path, to_delete=to_delete, use_print=False)

        # .. and populate the list for later use.
        self.env_variables_from_files = new_variables

# ################################################################################################################################

    def _after_init_common(self, server:'ParallelServer') -> 'anyset':
        """ Initializes the parts of the server that are common to every start.
        """

        # Static config files
        self.static_config = StaticConfig(self.static_dir)

        # Whether to add X-Zato-CID to outgoing responses
        needs_x_zato_cid = self.fs_server_config.misc.get('needs_x_zato_cid') or False
        self.needs_x_zato_cid = needs_x_zato_cid

        # Look up pickup configuration among environment variables
        # and add anything found to self.pickup_config.
        self.add_pickup_conf_from_env_variables()

        # Look up pickup configuration based on what should be auto-deployed on startup.
        if self.deploy_auto_from:
            self.add_pickup_conf_from_auto_deploy()

        # If we have a file with environment variables on input,
        # pick up changes to this file too.
        if self.env_file:
            self.add_pickup_conf_for_env_file()

        if _needs_details:
            logger.info('*' * 60)
            logger.info('Checking pickup self.base_dir `%s`', self.base_dir)
            logger.info('Checking pickup self.pickup_config `%s`', self.pickup_config)
            logger.info('Checking pickup Source_Directory `%s`', HotDeploy.Source_Directory)

        # Service sources from user-defined hot-deployment configuration ..
        for pickup_from in extract_pickup_from_items(self.base_dir, self.pickup_config, HotDeploy.Source_Directory):

            # .. log what we are about to do ..
            if isinstance(pickup_from, list):
                for project in pickup_from:
                    for item in project.pickup_from_path:
                        if _needs_details:
                            logger.info('Adding hot-deployment directory `%s` (HotDeploy.UserPrefix->Project)', item)
            else:
                if _needs_details:
                    logger.info('Adding hot-deployment directory `%s` (HotDeploy.UserPrefix->Path)', pickup_from)

            # .. and do append it for later use ..
            self.service_sources.append(pickup_from)

        # Read all the user config files that are already available on startup
        self.read_user_config()

        locally_deployed = self.redeploy_services_on_startup(server)

        return locally_deployed

# ################################################################################################################################

    def _read_user_config_from_directory(self, dir_name:'str') -> 'None':

        # Let HL7-FHIR mapping configs resolve their names against this directory too
        hl7_add_config_location(dir_name)

        # The store keeps every directory it was read from
        self.user_config.zato_dir_names.append(dir_name)

        # We assume that it will be always one of these file name suffixes,
        # note that we are not reading enmasse (.yaml and .yml) files here,
        # even though directories with enmasse files may be among what we have in self.user_conf_location_extra.
        suffixes_supported = ('.ini', '.conf', '.zrules')

        # User-config from ./config/repo/user-config
        for file_name in os.listdir(dir_name):

            # Reusable
            file_name = file_name.lower()

            # Reject files that actually contain environment variables
            if file_name == EnvFile.Default:
                continue

            # Reject files with suffixes that we do not recognize
            if not file_name.endswith(suffixes_supported):
                continue

            # Load rules ..
            if file_name.endswith('.zrules'):
                _ = self.rules.load_rules_from_file(os.path.join(dir_name, file_name))
                logger.info('Read rules from `%s` (dir:%s)', file_name, dir_name)

            # .. load a config file ..
            else:

                user_conf_full_path = os.path.join(dir_name, file_name)
                user_config_name = get_user_config_name(file_name)
                conf = get_config_from_file(user_conf_full_path, file_name)

                # Not used at all in this type of configuration
                _:'any_' = conf.pop('user_config_items', None)

                # The file reads as it always did, with translate and validate on top of it
                self.user_config[user_config_name] = UserConfigFile(file_name, self.user_config, conf)

                logger.info('Read user config `%s` from `%s` (dir:%s)', user_config_name, file_name, dir_name)

# ################################################################################################################################

    def read_user_config(self):

        # Type hints
        dir_name:'str'

        # Reads config files from the default directory
        for dir_name in self.user_conf_location:
            self._read_user_config_from_directory(dir_name)

        # Reads config files from extra directories pointed to by ZATO_USER_CONF_DIR
        for dir_name in self.user_conf_location_extra:
            self._read_user_config_from_directory(dir_name)

# ################################################################################################################################

    def set_up_user_config_location(self) -> 'strlist':

        user_conf_location:'str' = self.pickup_config.get('user_conf', {}).get('pickup_from', '')
        return path_string_list_to_list(self.base_dir, user_conf_location)

# ################################################################################################################################

    def set_up_odb(self) -> 'None':
        # This is the call that creates an SQLAlchemy connection
        self.config.odb_data['fs_sql_config'] = self.fs_sql_config
        self.sql_pool_store[ZATO_ODB_POOL_NAME] = self.config.odb_data
        self.odb.pool = self.sql_pool_store[ZATO_ODB_POOL_NAME].pool
        self.odb.token = self.config.odb_data.token.decode('utf8')
        self.odb.decrypt_func = self.decrypt

# ################################################################################################################################

    def handle_enmasse_auto_from(self) -> 'None':

        # Zato
        from zato.server.commands import CommandsFacade

        # Local aliases
        commands = CommandsFacade()
        commands.init(self)

        # Full path to a directory with enmasse files ..
        path = os.path.join(self.deploy_auto_from, 'enmasse')
        path = Path(path)

        # enmasse --import --input ./zato-export.yml /path/to/server/

        # .. find all the enmasse files in this directory ..
        for file_path in sorted(path.iterdir()):

            # .. and run enmasse with each of them.
            _ = commands.run_enmasse_async_import(file_path)

# ################################################################################################################################

    def log_environment_details(self):

        # First, we need to have the correct variable set ..
        if log_details := os.environ.get(EnvVariable.Log_Env_Details):

            # .. now, make sure it is set to True ..
            if as_bool(log_details):

                # .. now, we need to have the correct file available ..
                path = ['~', 'env', 'details', 'all-zato-env-details.txt']
                path = os.path.join(*path)
                path = os.path.expanduser(path)

                if os.path.exists(path):
                    with open(path) as f:
                        data = f.read()
                    self.logger.info(f'Environment details:\n{data}')

# ################################################################################################################################

    @staticmethod
    def start_server(parallel_server:'ParallelServer') -> 'None':
        """ Starts the server, one stage after another.
        """

        # Easier to type
        self = parallel_server

        # The process, its directories and the server's row in the ODB come first ..
        self._start_process()
        server = self._start_odb()

        # .. the OTLP export of the audit log, on only if an endpoint is configured ..
        self._start_audit_export()

        # .. things like initializing SQL data on demand ..
        self._pre_initialize()

        # .. the HTTP methods allowed, the configuration from the ODB and that of hot-deployment ..
        self._start_http_methods()
        self._start_config(server)
        self._start_hot_deploy_config()

        # .. API keys configuration ..
        self.set_up_api_key_config()

        # .. deploys services ..
        locally_deployed = self._after_init_common(server)

        # .. the config manager with its connectors, the hot-deployment directories and the config dispatcher ..
        self._start_config_manager()
        self._start_hot_deploy_directories()
        self._start_config_dispatcher()

        self._after_init_accepted(locally_deployed)

        # .. startup services, the files of the pickup directory and the documents built from the services ..
        self._start_startup_services()
        self._start_deployment()

        # .. pub/sub, the scheduler and the listeners ..
        self._start_pubsub_backend()
        self._start_scheduler()
        self._start_listeners()

        self.log_environment_details()

        # .. and what a server runs once after it starts.
        self._start_first_start_duties()

        logger.info('Started `%s` (pid: %s)', server.name, self.pid)

# ################################################################################################################################

    def _start_process(self) -> 'None':
        """ Records the process, creates the directories of events and generates the deployment key of this run.
        """

        # The PID of the process that actually runs the server
        self.pid = os.getpid()

        # This changed in 3.2 so we need to take both into account
        self.work_dir = self.fs_server_config.main.get('work_dir') or self.fs_server_config.hot_deploy.get('work_dir')
        self.work_dir = os.path.normpath(os.path.join(self.repo_location, self.work_dir))

        self.encrypt_at_rest = False

        for name in 'v1', 'v2':
            full_path = os.path.join(self.work_dir, 'events', name)
            if not os.path.exists(full_path):
                os.makedirs(full_path, mode=0o770, exist_ok=True)

        # Each time a server starts a new deployment key is generated to uniquely
        # identify this particular time the server is running.
        started_at = datetime.now(timezone.utc).isoformat()
        self.deployment_key = '{}.{}'.format(started_at, uuid4().hex)

        # This is to handle SIGURG signals.
        if is_posix:
            register_diag_handlers()

# ################################################################################################################################

    def _start_odb(self) -> 'any_':
        """ Connects to the ODB and returns the row of this server in it.
        """

        # Store the ODB configuration, create an ODB connection pool and have self.odb use it
        self.config.odb_data = self.get_config_odb_data(self)
        self.set_up_odb()

        # Now try grabbing the basic server's data from the ODB. No point
        # in doing anything else if we can't get past this point.
        server:'any_' = self.odb.fetch_server(self.config.odb_data)

        if not server:
            raise Exception('Server does not exist in the ODB')

        # Set up the server-wide default lock manager
        if is_posix:
            backend_type:'str' = 'fcntl'
        else:
            backend_type = 'zato-pass-through'

        self.zato_lock_manager = LockManager(backend_type, 'zato')

        # Just to make sure distributed locking is configured correctly
        with self.zato_lock_manager(uuid4().hex):
            pass

        # Basic metadata
        self.id = server.id
        self.name = server.name

        from zato.server.metrics import set_server_info
        set_server_info(self.name)

        return server

# ################################################################################################################################

    def _start_http_methods(self) -> 'None':
        """ Logs the address the server binds to and builds the HTTP methods that channels can be invoked with.
        """
        use_tls = as_bool(self.fs_server_config.crypto.use_tls)

        logger.info(
            'Server `%s` (pid: %s) binds to `http%s://%s:%s`',
            self.name, self.pid, 's' if use_tls else '', self.host, self.port)

        # Configure which HTTP methods can be invoked via REST or SOAP channels
        methods_allowed = self.fs_server_config.http.methods_allowed
        methods_allowed:'strorlist' = methods_allowed if isinstance(methods_allowed, list) else [methods_allowed]
        self.http_methods_allowed.extend(methods_allowed)

        # As above, as a regular expression to be used in pattern matching
        self.http_methods_allowed_re = build_methods_allowed_re(self.http_methods_allowed)

# ################################################################################################################################

    def _start_config(self, server:'any_') -> 'None':
        """ Reads in the configuration of the server from the ODB.
        """

        # Build the object responsible for quota tiers - it must exist before the config is set up
        # because tier references are resolved to concrete rules at config-build time.
        self.quota_tiers_manager = QuotaTiersManager(self)

        # Reads in all configuration from ODB
        self.config_manager = ConfigManager(self.config, self)
        self.set_up_config(server)

# ################################################################################################################################

    def _start_hot_deploy_config(self) -> 'None':
        """ Builds the configuration of hot-deployment.
        """

        # Normalize hot-deploy configuration
        self.hot_deploy_config = Bunch()
        self.hot_deploy_config.pickup_dir = absolutize(self.fs_server_config.hot_deploy.pickup_dir, self.repo_location)
        self.hot_deploy_config.work_dir = self.work_dir
        self.hot_deploy_config.backup_history = int(self.fs_server_config.hot_deploy.backup_history)
        self.hot_deploy_config.backup_format = self.fs_server_config.hot_deploy.backup_format

        # Both spellings are accepted, note pick_up vs. pickup, and the older one wins when present.
        fs_hot_deploy_config = self.fs_server_config.hot_deploy

        if 'delete_after_pick_up' in fs_hot_deploy_config:
            delete_after_pickup = fs_hot_deploy_config['delete_after_pick_up']
        elif 'delete_after_pickup' in fs_hot_deploy_config:
            delete_after_pickup = fs_hot_deploy_config['delete_after_pickup']
        else:
            delete_after_pickup = None

        self.hot_deploy_config.delete_after_pickup = delete_after_pickup

        # How big one hot-deployment batch may be ..
        if max_batch_size := fs_hot_deploy_config.get('max_batch_size'):
            max_batch_size = int(max_batch_size)
        else:
            max_batch_size = _default_max_batch_size

        # .. the size is configured in kilobytes and used in bytes ..
        max_batch_size = max_batch_size * _bytes_per_kilobyte

        # .. and it belongs to the service store.
        self.service_store.max_batch_size = max_batch_size

# ################################################################################################################################

    def _start_config_manager(self) -> 'None':
        """ Initializes the config manager, including connectors, and the objects of security built on top of it.
        """

        # Build objects responsible for groups
        self.groups_manager = GroupsManager(self)
        self.security_groups_ctx_builder = SecurityGroupsCtxBuilder(self)

        # Initializes config manager, including connectors
        self.config_manager.init()

        # Security facade wrapper
        self.security_facade = SecurityFacade(self)

        # Bearer tokens (OAuth)
        self.bearer_token_manager = BearerTokenManager(self)

# ################################################################################################################################

    def _start_hot_deploy_directories(self) -> 'None':
        """ Resolves the working directories of hot-deployment.
        """

        # Hot-deployment directories.
        for name in('current_work_dir', 'backup_work_dir', 'last_backup_work_dir', 'delete_after_pickup'):

            if name == 'delete_after_pickup':

                # Both names are accepted and the older one wins when present.
                old_name = 'delete_after_pick_up'

                if old_name in self.fs_server_config.hot_deploy:
                    _name = old_name
                else:
                    _name = name

                value = as_bool(self.fs_server_config.hot_deploy.get(_name, True))
                self.hot_deploy_config[name] = value
            else:
                self.hot_deploy_config[name] = os.path.normpath(os.path.join(
                    self.hot_deploy_config.work_dir, self.fs_server_config.hot_deploy[name]))

# ################################################################################################################################

    def _start_config_dispatcher(self) -> 'None':
        """ Builds the config dispatcher and the pub/sub permissions of the server.
        """

        # Set up the broker client
        self.config_dispatcher = ConfigDispatcher(server=self)

        self.pubsub_pattern_matcher = PatternMatcher()
        self.pubsub_subscriptions = SubscriptionsStore()

        # Load pub/sub permissions from database into pattern matcher
        self._load_pubsub_permissions()

        # Let the config manager know the broker client is ready
        self.config_manager.set_config_dispatcher(self.config_dispatcher)

# ################################################################################################################################

    def _start_startup_services(self) -> 'None':
        """ Invokes the startup services and applies the local configuration.
        """
        self.startup_callable_tool.invoke(SERVER_STARTUP.PHASE.BEFORE_STARTUP_SERVICES, kwargs={
            'server': self,
        })

        # Startup services
        self.invoke_startup_services()

        # Local file-based configuration to apply
        try:
            self.apply_local_config()
        except Exception as e:
            logger.info('Exception while applying local config -> %s', e)

        # Stops the environment after N seconds
        if self.stop_after:
            _ = spawn_greenlet(self._stop_after_timeout)

# ################################################################################################################################

    def _start_deployment(self) -> 'None':
        """ Deploys the files of the pickup directory and builds what depends on all the services being deployed.
        """

        # Invoke startup callables
        self.startup_callable_tool.invoke(SERVER_STARTUP.PHASE.AFTER_STARTED, kwargs={
            'server': self,
        })

        # Touch all the hot-directory files to trigger their deployment
        self.deploy_pickup_dir(is_relayed=False)

        # All services are deployed, build MCP tool registries now ..
        self._build_mcp_tool_registries()

        # All services are deployed, so the OpenAPI document can be built now.
        from zato.server.api_portal.cache import rebuild_spec_cache
        rebuild_spec_cache(self)

        # The server is started so we can deploy what we were told to handle on startup, once per server start,
        # because a replacement worker that imported the file again would overwrite the changes made since then.
        if self.deploy_auto_from:
            if is_first_start():
                self.handle_enmasse_auto_from()

# ################################################################################################################################

    def _start_listeners(self) -> 'None':
        """ Starts the listeners of the queue bridge, of the API portal and of the rule engine.
        """

        # The config process processes no messages, so it starts no listener of the queue bridge,
        # of the API portal or of the rule engine.
        if not is_config_process():
            self._start_queue_bridge()
            self._start_api_portal_listener()
            self._start_rule_engine_change_listener()

# ################################################################################################################################

    def _start_first_start_duties(self) -> 'None':
        """ Starts what a fresh environment and the file transfer demo need after the server starts.
        """

        # A fresh environment - one with no user services to deploy and no user-defined
        # objects - receives the configured demo config sets on its first start. The pass
        # runs in the background so startup never waits for it, in one process of the server.
        if is_first_start():
            _ = spawn_greenlet(self._import_demo_config_on_first_start)

        # The file transfer demo, if it is on, needs its local servers back after a restart, which one process runs
        if is_config_owner():
            _ = spawn_greenlet(self.resume_demo_file_transfer)

# ################################################################################################################################

    def _create_mcp_gateways(self) -> 'None':
        """ Creates wrappers for all the MCP gateways found in the configuration store.
        MCP gateways are skipped in init_generic_connections because their tool registries
        can only resolve services once all of them are deployed, which is why the wrappers
        are built here instead - after deployment at startup and on each config reload.
        A gateway whose configuration has not changed since its wrapper was built keeps
        that wrapper - and with it, its live sessions.
        """

        # Names of the MCP gateways that exist in the configuration store ..
        config_gateway_names = set()

        # .. create or recreate a wrapper for each MCP gateway found there ..
        for config_dict in self.config_manager.config_store.generic_connection.values():

            config = config_dict['config']
            config_type = config['type_']

            if config_type == GENERIC.CONNECTION.TYPE.GATEWAY_MCP:

                gateway_name = config['name']
                config_gateway_names.add(gateway_name)

                # An unchanged gateway keeps the wrapper it already has.
                previous_config = self._mcp_gateway_source_configs.get(gateway_name)

                if previous_config == config:
                    continue

                # The snapshot is a copy, independent of the store's dict.
                self._mcp_gateway_source_configs[gateway_name] = deepcopy(config)

                config_as_bunch = bunchify(config)
                self.config_manager._create_generic_connection(config_as_bunch)

        # .. and drop the wrappers of gateways that no longer exist in the configuration store.
        gateway_mcp = self.config_manager.gateway_mcp
        removed_names = set(gateway_mcp) - config_gateway_names

        for name in removed_names:
            gateway_config = gateway_mcp.pop(name)
            gateway_config.conn.delete()
            _ = self._mcp_gateway_source_configs.pop(name, None)

# ################################################################################################################################

    def _build_mcp_tool_registries(self) -> 'None':
        """ Creates MCP gateway wrappers and builds their tool registries.
        Called after all services (internal and user-defined) are deployed,
        so rebuild() can resolve every service on the allow list.
        """

        # Create the MCP gateway wrappers that were skipped during init_generic_connections ..
        self._create_mcp_gateways()

        # .. the sessions are in the memory of the process that serves the gateways, which the config process does not ..
        if is_config_process():
            return

        # .. now all wrappers exist with their registries populated,
        # spawn a single reaper greenlet to periodically clean up expired sessions -
        # the sweep interval may come from the environment ..
        gateway_mcp_dict = self.config_manager.gateway_mcp

        if reaper_interval := os.environ.get('Zato_MCP_Session_Reaper_Interval'):
            self._mcp_session_reaper = MCPSessionReaper(gateway_mcp_dict, interval=int(reaper_interval))
        else:
            self._mcp_session_reaper = MCPSessionReaper(gateway_mcp_dict)

        _ = spawn(self._mcp_session_reaper.run)

# ################################################################################################################################

    def _start_scheduler(self) -> 'None':
        """ Connect to the standalone scheduler binary via Redis Streams and HTTP.
        """
        logger.info('Connecting to scheduler')

        scheduler_adapter = SchedulerODBAdapter(self.odb)

        # Job runs are recorded in the audit log the same way any other source's events are.
        self._scheduler_audit_log = AuditLog(self.name)

        # Each run of a job is claimed in the Zato database first, so a slot runs once across all servers.
        self._scheduler_run_state = SchedulerRunState(self.shared_objects)

        # A worker that starts while Redis is unavailable keeps connecting in the background, so that it consumes
        # the fire events, including the ones its predecessor left pending, once Redis accepts connections.
        try:
            self._connect_scheduler(scheduler_adapter)
        except (OSError, RedisError):
            logger.warning('Scheduler could not be started: %s', format_exc())
            _ = spawn(self._retry_scheduler_start, scheduler_adapter)

# ################################################################################################################################

    def _retry_scheduler_start(self, scheduler_adapter:'any_') -> 'None':
        """ Connects to the scheduler until Redis accepts the connection.
        """
        while True:
            sleep(_scheduler_start_retry_interval)

            try:
                self._connect_scheduler(scheduler_adapter)
                return
            except (OSError, RedisError) as e:
                logger.info('Scheduler not started yet: %s', e)

# ################################################################################################################################

    def _connect_scheduler(self, scheduler_adapter:'any_') -> 'None':
        """ Connects to the scheduler and starts its listeners, which start only once every step that uses Redis
        succeeded, so that a repeated attempt starts no listener twice.
        """
        self._scheduler = SchedulerClient()

        # The consumer groups of the fire and timeout streams exist before the reload, because the scheduler fires
        # the jobs that are due at once, and a group created afterwards would not receive these events.
        # The config process sends the first reload, so it creates the groups too ..
        for stream in (SchedulerStreamCtx.Fire_Stream, SchedulerStreamCtx.Timeout_Stream):
            self._ensure_stream_group(self._scheduler.redis, stream, _scheduler_fire_group)

        # .. but it runs no jobs, so it consumes no fire events, which remain for the worker.
        listener_loops:'list_[callable_]' = []

        if not is_config_process():
            listener_loops.append(self._new_scheduler_fire_listener())

        listener_loops.append(self._new_scheduler_request_listener(scheduler_adapter))

        # The scheduler applies the commands of its stream in order, so the start does not wait for the reply to the reload.
        self._scheduler.reload(scheduler_adapter, self._scheduler_run_state, needs_reply=False)
        self._scheduler_started = True

        for listener_loop in listener_loops:
            _ = spawn(listener_loop)

        logger.info('Scheduler client connected, fire and request listeners started')

# ################################################################################################################################

    def _new_scheduler_fire_listener(self) -> 'callable_':
        """ Returns the loop that consumes the events of the fire and timeout streams of the scheduler
        in a greenlet of its own.
        """
        fire_redis = self._scheduler.new_redis_conn()

        fire_stream = SchedulerStreamCtx.Fire_Stream
        timeout_stream = SchedulerStreamCtx.Timeout_Stream
        group_name = _scheduler_fire_group
        consumer_name = get_consumer_name(group_name)

        def _dispatch(stream_name:'str', msg_id:'str', fields:'anydict') -> 'None':
            """ Runs the handler of one entry in a greenlet that acknowledges the entry when the handler returns.
            """
            if stream_name == fire_stream:
                handler = partial(self._handle_fire_event, msg_id)
            elif stream_name == timeout_stream:
                handler = self._handle_timeout_event
            else:
                logger.warning('Fire event: UNMATCHED stream_name=%r (type=%s) fire_stream=%r (type=%s)',
                    stream_name, type(stream_name).__name__,
                    fire_stream, type(fire_stream).__name__)
                _ = fire_redis.xack(stream_name, group_name, msg_id)
                return

            _ = spawn_then_ack(fire_redis, stream_name, group_name, msg_id, handler, fields)

        def _fire_listener_loop() -> 'None':
            logger.debug('Scheduler fire listener loop entering')

            error_since = 0.0
            last_logged = 0.0

            # The entries that a terminated worker read and never acknowledged are handled first
            needs_pending = True

            while True:
                try:
                    if needs_pending:
                        for stream in (fire_stream, timeout_stream):
                            pending = claim_own_pending(fire_redis, stream, group_name, consumer_name)

                            for msg_id, fields in pending:
                                _dispatch(stream, msg_id, fields)

                        needs_pending = False

                    result = cast_('anylist', fire_redis.xreadgroup(
                        groupname=group_name,
                        consumername=consumer_name,
                        streams={fire_stream: '>', timeout_stream: '>'},
                        count=10,
                        block=1000,
                    ))

                    # We are able to read from the streams again, so the error condition, if any, has cleared.
                    if error_since:
                        logger.info('Scheduler fire listener recovered')
                        error_since = 0.0

                    if not result:
                        continue

                    len_result = len(result)
                    logger.debug('Fire event: got %d %s in batch', len_result, 'stream' if len_result == 1 else 'streams')

                    for stream_name, messages in result:

                        len_messages = len(messages)
                        logger.debug('Fire event: stream=%r %d %s stream_type=%s',
                            stream_name, len_messages, 'message' if len_messages == 1 else 'messages',
                            type(stream_name).__name__)

                        for msg_id, fields in messages:

                            logger.debug('Fire event: msg_id=%s stream=%r matched_fire=%s matched_timeout=%s fields_keys=%s',
                                msg_id, stream_name,
                                stream_name == fire_stream,
                                stream_name == timeout_stream,
                                list(fields.keys()))

                            _dispatch(stream_name, msg_id, fields)

                except Exception as exc:
                    error_since, last_logged = self._handle_stream_listener_error(
                        'scheduler fire', exc, fire_redis, (fire_stream, timeout_stream), group_name,
                        error_since, last_logged)
                    sleep(1)

        return _fire_listener_loop

# ################################################################################################################################

    def _new_scheduler_request_listener(self, scheduler_adapter:'any_') -> 'callable_':
        """ Creates the consumer group of the request stream of the scheduler and returns the loop that answers
        each request_jobs message with a reload.
        """
        req_redis = self._scheduler.new_redis_conn()

        request_stream = SchedulerStreamCtx.Request_Stream
        group_name = 'server-request'
        consumer_name = get_consumer_name(group_name)

        self._ensure_stream_group(req_redis, request_stream, group_name)

        def _handle_request(msg_id:'str', fields:'anydict') -> 'None':
            command = fields['command']
            if command == 'request_jobs':
                logger.info('Scheduler requested jobs, sending reload')
                self._scheduler.reload(scheduler_adapter, self._scheduler_run_state, needs_reply=True)
            _ = req_redis.xack(request_stream, group_name, msg_id)

        def _request_listener_loop() -> 'None':
            logger.debug('Scheduler request listener loop entering')

            error_since = 0.0
            last_logged = 0.0

            # The requests that a terminated worker read and never acknowledged are handled first
            needs_pending = True

            while True:
                try:
                    if needs_pending:
                        pending = claim_own_pending(req_redis, request_stream, group_name, consumer_name)

                        for msg_id, fields in pending:
                            _handle_request(msg_id, fields)

                        needs_pending = False

                    result = cast_('anylist', req_redis.xreadgroup(
                        groupname=group_name,
                        consumername=consumer_name,
                        streams={request_stream: '>'},
                        count=10,
                        block=5000,
                    ))

                    # We are able to read from the stream again, so the error condition, if any, has cleared.
                    if error_since:
                        logger.info('Scheduler request listener recovered')
                        error_since = 0.0

                    if not result:
                        continue

                    for _stream_name, messages in result:
                        for msg_id, fields in messages:
                            _handle_request(msg_id, fields)

                except Exception as exc:
                    error_since, last_logged = self._handle_stream_listener_error(
                        'scheduler request', exc, req_redis, (request_stream,), group_name, error_since, last_logged)
                    sleep(1)

        return _request_listener_loop

# ################################################################################################################################

    def _handle_fire_event(self, entry_id:'str', fields:'dict') -> 'None':
        """ Processes a fire event from the scheduler, delivered by the fire stream entry of the given ID,
        and invokes the target service.
        """
        logger.debug('Fire event: handler entered, fields_keys=%s', list(fields.keys()))

        payload_json = fields['payload']
        ctx = json_loads(payload_json)

        job_id = ctx['job_id']
        job_name = ctx['name']
        current_run = ctx['current_run']
        planned_fire_time_iso = ctx['planned_fire_time_iso']

        on_success_service = ctx.get('on_success_service')
        on_success_job = ctx.get('on_success_job')
        on_error_service = ctx.get('on_error_service')
        on_error_job = ctx.get('on_error_job')

        logger.debug('Invoking service for job: id=%s name=%s run=%s', job_id, job_name, current_run)

        extra = parse_job_extra(ctx.get('extra'))

        # The run's record opens now, with the actual fire time being the moment this server
        # picked the message up and the delay measured against the planned fire time ..
        planned_fire_dt = datetime.fromisoformat(planned_fire_time_iso)
        delay_ms = int((datetime.now(timezone.utc) - planned_fire_dt).total_seconds() * 1000)

        if delay_ms < 0:
            delay_ms = 0

        # .. the cid the record has is the very cid the service runs under, so everything
        # the service touches downstream shares it and the run seeds the message flow ..
        cid = new_cid_server()

        # .. the run is claimed in the Zato database first, so a slot that another server ran already,
        # or a firing on a server that is no longer the active one, does not run here.
        claim = self._scheduler_run_state.claim(job_name, ctx['nominal_fire_time_iso'], entry_id)

        if not claim.is_claimed:
            self._skip_fire_event(ctx, claim, cid, planned_fire_dt, delay_ms)
            return

        # .. the record of the run opens in the audit log, which a run does not depend on,
        # because the claim committed above counts the run whether the record opens or not ..
        try:
            audit_event_id = record_job_start(
                self._scheduler_audit_log,
                job_name,
                cid=cid,
                job_id=job_id,
                current_run=current_run,
                planned_fire_time=planned_fire_dt,
                delay_ms=delay_ms,
                service=ctx['service'],
            )
        except Exception:
            logger.warning('Fire event: run not recorded job_id=%s name=%s traceback=%s', job_id, job_name, format_exc())
            audit_event_id = None

        msg = Bunch({
            'action': SCHEDULER_MSG.JOB_EXECUTED.value,
            'name': ctx['name'],
            'service': ctx['service'],
            'payload': extra,
            'cid': cid,
            'job_type': ctx['job_type'],
            'zato_ctx': {
                'scheduler_job_id': job_id,
                'scheduler_current_run': current_run,
                'scheduler_nominal_fire_time': ctx['nominal_fire_time_iso'],
                'scheduler_audit_event_id': audit_event_id,
            },
        })

        # .. a server frozen since its claim may have been replaced, so the claim is confirmed again before the run ..
        confirmation = self._scheduler_run_state.confirm_active(job_name)

        if not confirmation.is_claimed:
            self._abandon_fire_event(ctx, confirmation, audit_event_id)
            return

        # Run the main service and capture the outcome ..
        outcome = SCHEDULER.OUTCOME.OK
        error_traceback = ''
        invocation_start = monotonic()

        try:
            self.config_manager.on_message_invoke_service(msg, 'scheduler', 'SCHEDULER_JOB_EXECUTED')

        # A service that logged and recorded its failure itself needs no traceback from the scheduler ..
        except JobRunFailed as e:
            outcome = SCHEDULER.OUTCOME.ERROR
            error_traceback = str(e)
            logger.info('Fire event: run failed job_id=%s name=%s error=%s', job_id, job_name, error_traceback)

        # .. unlike any other exception.
        except Exception:
            outcome = SCHEDULER.OUTCOME.ERROR
            error_traceback = format_exc()
            logger.warning('Fire event: service exception job_id=%s name=%s traceback=%s', job_id, job_name, error_traceback)

        duration_ms = int((monotonic() - invocation_start) * 1000)

        # .. the run state records that the run of this entry returned, so that a delivery of the entry again is skipped.
        # A server that terminates after the service returns and before this record runs the slot again
        # on the next delivery, so the record precedes every other write that follows the run ..
        _ = self._scheduler_run_state.release(job_name, entry_id)

        logger.info('Fire event: before mark_complete job_id=%s name=%s outcome=%s duration_ms=%s run=%s error_tb_len=%s',
            job_id, job_name, outcome, duration_ms, current_run, len(error_traceback))

        # .. the run's record closes with its outcome, duration and error, and the scheduler is told of the completion
        # even if the audit log cannot record it ..
        if audit_event_id:
            try:
                record_job_complete(audit_event_id, outcome=outcome, duration_ms=duration_ms, error=error_traceback)
            except Exception:
                logger.warning('Fire event: run completion not recorded job_id=%s name=%s traceback=%s',
                    job_id, job_name, format_exc())

        # .. report the completion to the Rust scheduler so its in-flight state clears ..
        try:
            self._scheduler.mark_complete(job_id, outcome, duration_ms, current_run, error_traceback)
            logger.info('Fire event: mark_complete sent job_id=%s run=%s outcome=%s', job_id, current_run, outcome)
        except Exception:
            logger.warning('Fire event: mark_complete failed job_id=%s name=%s traceback=%s', job_id, job_name, format_exc())

        # .. and spawn callback greenlets based on the outcome.
        callback_context = {
            'job_id': job_id,
            'job_name': job_name,
            'outcome': outcome,
            'duration_ms': duration_ms,
            'error_traceback': error_traceback,
            'current_run': current_run,
            'audit_event_id': audit_event_id,
        }

        if outcome == SCHEDULER.OUTCOME.OK:
            on_callback_service = on_success_service
            on_callback_job = on_success_job
        else:
            on_callback_service = on_error_service
            on_callback_job = on_error_job

        event_label = 'success' if outcome == SCHEDULER.OUTCOME.OK else 'error'

        if on_callback_service:
            _ = spawn(self._invoke_callback_service, on_callback_service, callback_context, event_label)

        if on_callback_job:
            _ = spawn(self._invoke_callback_job, on_callback_job, callback_context, event_label)

# ################################################################################################################################

    def _abandon_fire_event(self, ctx:'anydict', confirmation:'ClaimResult', audit_event_id:'intnone') -> 'None':
        """ Concludes a claimed firing whose run this server does not begin, because it could not confirm
        that it is still the active one, without invoking the job's service.
        """
        job_id = ctx['job_id']
        job_name = ctx['name']
        current_run = ctx['current_run']

        logger.warning('Fire event: claimed run abandoned job_id=%s name=%s run=%s slot=%s outcome=%s reason=%s',
            job_id, job_name, current_run, ctx['nominal_fire_time_iso'], confirmation.outcome, confirmation.reason)

        # The scheduler clears the run from in-flight first, so the next firing of the job is not held back ..
        try:
            self._scheduler.mark_complete(job_id, confirmation.outcome, 0, current_run, confirmation.reason)
        except Exception:
            logger.warning('Fire event: mark_complete failed job_id=%s name=%s traceback=%s', job_id, job_name, format_exc())

        # .. and the record of the run that was opened closes with the same outcome, if the audit log is reachable.
        if audit_event_id:
            try:
                record_job_complete(audit_event_id, outcome=confirmation.outcome, duration_ms=0, error=confirmation.reason)
            except Exception:
                logger.warning('Fire event: abandoned run not recorded job_id=%s name=%s traceback=%s',
                    job_id, job_name, format_exc())

# ################################################################################################################################

    def _skip_fire_event(
        self,
        ctx:'anydict',
        claim:'ClaimResult',
        cid:'str',
        planned_fire_dt:'datetime',
        delay_ms:'int',
        ) -> 'None':
        """ Concludes a firing that this server does not run, without invoking the job's service.
        """
        job_id = ctx['job_id']
        job_name = ctx['name']
        current_run = ctx['current_run']

        logger.info('Fire event: run skipped job_id=%s name=%s run=%s slot=%s outcome=%s reason=%s',
            job_id, job_name, current_run, ctx['nominal_fire_time_iso'], claim.outcome, claim.reason)

        # The scheduler clears the run from in-flight first, so the next firing of the job is not held back ..
        try:
            self._scheduler.mark_complete(job_id, claim.outcome, 0, current_run, claim.reason)
        except Exception:
            logger.warning('Fire event: mark_complete failed job_id=%s name=%s traceback=%s', job_id, job_name, format_exc())

        # .. and the skipped run is recorded in the audit log, which may be unreachable for the same reason
        # that the claim could not be made.
        try:
            audit_event_id = record_job_start(
                self._scheduler_audit_log,
                job_name,
                cid=cid,
                job_id=job_id,
                current_run=current_run,
                planned_fire_time=planned_fire_dt,
                delay_ms=delay_ms,
                service=ctx['service'],
            )
            if audit_event_id:
                record_job_complete(audit_event_id, outcome=claim.outcome, duration_ms=0, error=claim.reason)
        except Exception:
            logger.warning('Fire event: skipped run not recorded job_id=%s name=%s traceback=%s', job_id, job_name, format_exc())

# ################################################################################################################################

    def _invoke_callback_service(self, service_name:'str', callback_context:'dict', event_label:'str') -> 'None':
        """ Invokes a Zato service as a scheduler job callback, passing the original job's context.
        """
        job_id = callback_context['job_id']
        job_name = callback_context['job_name']

        logger.debug('Invoking %s callback service=%s for job_id=%s name=%s', event_label, service_name, job_id, job_name)

        payload = json_dumps(callback_context)

        message = Bunch({
            'action': SCHEDULER_MSG.JOB_EXECUTED.value,
            'name': f'callback:{job_name}',
            'service': service_name,
            'payload': payload,
            'cid': new_cid_server(),
            'job_type': 'interval_based',
            'zato_ctx': {
                'scheduler_job_id': job_id,
                'scheduler_current_run': callback_context['current_run'],
                'scheduler_audit_event_id': callback_context['audit_event_id'],
                'is_scheduler_callback': True,
            },
        })

        try:
            self.config_manager.on_message_invoke_service(message, 'scheduler', 'SCHEDULER_JOB_EXECUTED')
        except Exception:
            logger.warning('Callback service=%s failed for job_id=%s; traceback=%s', service_name, job_id, format_exc())

# ################################################################################################################################

    def _invoke_callback_job(self, target_job_name:'str', callback_context:'dict', event_label:'str') -> 'None':
        """ Executes another scheduler job as a callback by looking up its ID and triggering it.
        """
        source_job_id = callback_context['job_id']
        source_job_name = callback_context['job_name']

        try:
            with closing(self.odb.session()) as session:
                target_job = session.query(Job).filter_by(name=target_job_name).first()

            if target_job is None:
                logger.warning(
                    'Callback job=%s not found for source job_id=%s name=%s', target_job_name, source_job_id, source_job_name)
                return

            if not target_job.is_active:
                logger.debug(
                    'Skipping inactive callback job=%s for source job_id=%s name=%s', target_job_name, source_job_id, source_job_name)
                return

            logger.debug(
                'Triggering %s callback job=%s for source job_id=%s name=%s', event_label, target_job_name, source_job_id, source_job_name)

            target_job_id = target_job.id
            self._scheduler.execute_job(target_job_id, target_job_name)

        except Exception:
            logger.warning(
                'Callback job=%s failed for source job_id=%s; traceback=%s', target_job_name, source_job_id, format_exc())

# ################################################################################################################################

    def _handle_timeout_event(self, fields:'dict') -> 'None':
        """ Processes a timeout event from the scheduler - marks the run as timed out
        in the audit log.
        """

        # Redis stream fields arrive as strings
        job_id = int(fields['job_id'])
        current_run = int(fields['current_run'])
        elapsed_ms = int(fields['elapsed_ms'])
        error = fields['error']

        logger.warning('Scheduler timeout: job_id=%s run=%s elapsed_ms=%s error=%s', job_id, current_run, elapsed_ms, error)

        record_job_timeout(job_id, current_run, elapsed_ms=elapsed_ms, error=error)

# ################################################################################################################################

    def _enrich_queue_bridge_config(self, config:'anydict') -> 'None':
        """ Resolves the connection's secret and its security definition into the credential fields the bridge expects.
        """
        if secret := config.get('secret'):

            # A secret stored encrypted is decrypted before the bridge sees it.
            if secret.startswith(_secret_prefixes):
                secret = self.decrypt(secret)

            config['password'] = secret

        # The TLS key's password is stored encrypted, IBM MQ connections do not have it.
        if key_password := config.get(KAFKA.Field_SSL_Key_Password):
            if key_password.startswith(_secret_prefixes):
                config[KAFKA.Field_SSL_Key_Password] = self.decrypt(key_password)

        # Connections without a security definition have no such key.
        security_id = config.get('security_id')
        if not security_id:
            return

        auth_type = config['auth_type']
        enrich_func = _kafka_enrich_by_auth_type[auth_type]
        enrich_func(self.config_manager, config, security_id)

# ################################################################################################################################

    def _start_queue_bridge(self) -> 'None':
        """ Connect to the standalone queue bridge binary via Redis Streams and HTTP.
        """
        try:
            logger.info('Connecting to queue bridge')

            channels = []
            outgoing = []

            channel_types = (GENERIC.CONNECTION.TYPE.CHANNEL_KAFKA, GENERIC.CONNECTION.TYPE.CHANNEL_IBM_MQ)
            outgoing_types = (GENERIC.CONNECTION.TYPE.OUTCONN_KAFKA, GENERIC.CONNECTION.TYPE.OUTCONN_IBM_MQ)

            with closing(self.odb.session()) as session:
                for type_ in channel_types + outgoing_types:
                    items = connection_list(session, type_, False)
                    for item in items:
                        conn = GenericConnection.from_model(item)
                        config = conn.to_dict()
                        self._enrich_queue_bridge_config(config)
                        logger.info('Queue bridge loading %s', type_)

                        if type_ in channel_types:
                            channels.append(config)
                        else:
                            outgoing.append(config)

            self._queue_bridge = QueueBridgeClient()
            self._channel_listeners = ChannelListeners(self)
            self._start_channel_listeners(channel_types)

            channel_noun = 'channel' if len(channels) == 1 else 'channels'
            outgoing_noun = 'outgoing connection' if len(outgoing) == 1 else 'outgoing connections'
            logger.info('Sending reload to queue bridge with %d %s and %d %s',
                len(channels), channel_noun, len(outgoing), outgoing_noun)
            # The queue bridge applies the commands of its stream in order, so the start does not wait for the reply.
            self._queue_bridge.reload(channels=channels, outgoing=outgoing, needs_reply=False)
            self._queue_bridge_started = True

            self._start_queue_bridge_request_listener()

            logger.info('Queue bridge client connected, channel listeners started')

        # A server without the configuration of the queue bridge says what is missing, without a traceback ..
        except QueueBridgeNotConfigured as e:
            logger.warning('Queue bridge could not be started -> %s', e)

        # .. whereas any other exception is a failure of the start.
        except Exception:
            logger.warning('Queue bridge could not be started: %s', format_exc())

# ################################################################################################################################

    def _reload_queue_bridge(self) -> 'None':

        channels = []
        outgoing = []

        channel_types = (GENERIC.CONNECTION.TYPE.CHANNEL_KAFKA, GENERIC.CONNECTION.TYPE.CHANNEL_IBM_MQ)
        outgoing_types = (GENERIC.CONNECTION.TYPE.OUTCONN_KAFKA, GENERIC.CONNECTION.TYPE.OUTCONN_IBM_MQ)

        with closing(self.odb.session()) as session:
            for type_ in channel_types + outgoing_types:
                items = connection_list(session, type_, False)
                for item in items:
                    conn = GenericConnection.from_model(item)
                    config = conn.to_dict()
                    self._enrich_queue_bridge_config(config)
                    if type_ in channel_types:
                        channels.append(config)
                    else:
                        outgoing.append(config)

        channel_noun = 'channel' if len(channels) == 1 else 'channels'
        outgoing_noun = 'outgoing connection' if len(outgoing) == 1 else 'outgoing connections'
        logger.info('Reloading queue bridge with %d %s and %d %s', len(channels), channel_noun, len(outgoing), outgoing_noun)
        self._queue_bridge.reload(channels=channels, outgoing=outgoing, needs_reply=True)

        # The listeners follow the channels the config manager has now - the normalized configurations, not the raw rows.
        if self._channel_listeners:
            listener_configs = []
            for type_ in channel_types:
                listener_configs.extend(self.config_manager.generic_conn_api[type_].values())
            self._channel_listeners.sync(listener_configs)

# ################################################################################################################################

    def _ensure_stream_group(self, redis_conn:'any_', stream:'str', group_name:'str') -> 'None':
        """ Creates a Redis stream and its consumer group idempotently - the scheduler's streams come up
        before the queue bridge does, so this cannot go through the bridge client.
        """
        try:
            _ = redis_conn.xgroup_create(stream, group_name, id='$', mkstream=True)
        except Exception as exc:

            # The group already exists, which is fine - anything else is a real error.
            if 'BUSYGROUP' not in str(exc):
                raise

# ################################################################################################################################

    def _handle_stream_listener_error(
        self,
        listener_name:'str',
        exception:'Exception',
        redis_conn:'any_',
        streams:'strtuple',
        group_name:'str',
        error_since:'float',
        last_logged:'float',
        ) -> 'floatpair':
        """ Handles an error from a Redis stream listener loop. A missing stream or consumer group, e.g. one deleted
        by another process that cleared this Redis database, is logged as a single concise line and recreated
        so the listener heals itself. Any other error logs the full traceback when the condition starts,
        then only a one-line reminder at most once a minute.
        """
        now = monotonic()
        error_text = str(exception)
        is_missing_group = 'NOGROUP' in error_text

        # Log when the condition starts - a missing stream or group gets one concise line,
        # anything else gets the full traceback ..
        if not error_since:
            error_since = now
            last_logged = now
            if is_missing_group:
                logger.warning('Recreating stream and group in %s listener: %s', listener_name, error_text)
            else:
                logger.warning('Error in %s listener: %s', listener_name, format_exc())

        # .. and only a one-line reminder at most once a minute afterwards ..
        elif now - last_logged >= _listener_error_log_interval:
            last_logged = now
            elapsed = int(now - error_since)
            logger.warning('Listener %s still failing after %ss: %s', listener_name, elapsed, exception)

        # .. if the stream or group no longer exists, recreate it so the listener heals itself.
        if is_missing_group:
            try:
                for stream in streams:
                    self._ensure_stream_group(redis_conn, stream, group_name)
            except Exception:
                # Redis may be temporarily unavailable - the next loop iteration will try again.
                pass

        return error_since, last_logged

# ################################################################################################################################

    def _start_queue_bridge_request_listener(self) -> 'None':
        """ Listens for request_config messages from the queue bridge and responds with a reload.
        The bridge sends them when it starts after this server is already up, e.g. when it is restarted.
        """
        request_redis = self._queue_bridge.new_redis_conn()

        request_stream = QueueBridgeStreamCtx.Request_Stream
        group_name = 'server-request'
        consumer_name = get_consumer_name(group_name)

        self._ensure_stream_group(request_redis, request_stream, group_name)

        def _handle_request(msg_id:'str', fields:'anydict') -> 'None':
            command = fields['command']
            if command == 'request_config':
                logger.info('Queue bridge requested config, sending reload')
                self._reload_queue_bridge()
            _ = request_redis.xack(request_stream, group_name, msg_id)

        def _request_listener_loop() -> 'None':
            logger.info('Queue bridge request listener loop entering')

            error_since = 0.0
            last_logged = 0.0

            # The requests that a terminated worker read and never acknowledged are handled first
            needs_pending = True

            while True:
                try:
                    if needs_pending:
                        pending = claim_own_pending(request_redis, request_stream, group_name, consumer_name)

                        for msg_id, fields in pending:
                            _handle_request(msg_id, fields)

                        needs_pending = False

                    result = cast_('anylist', request_redis.xreadgroup(
                        groupname=group_name,
                        consumername=consumer_name,
                        streams={request_stream: '>'},
                        count=10,
                        block=5000,
                    ))

                    # We are able to read from the stream again, so the error condition, if any, has cleared.
                    if error_since:
                        logger.info('Queue bridge request listener recovered')
                        error_since = 0.0

                    if not result:
                        continue

                    for _stream_name, messages in result:
                        for msg_id, fields in messages:
                            _handle_request(msg_id, fields)

                except Exception as exc:
                    error_since, last_logged = self._handle_stream_listener_error(
                        'queue bridge request', exc, request_redis, (request_stream,), group_name, error_since, last_logged)
                    sleep(1)

        _ = spawn(_request_listener_loop)
        logger.info('Queue bridge request listener greenlet started')

# ################################################################################################################################

    def _start_channel_listeners(self, channel_types:'strtuple') -> 'None':
        """ Starts one listener per channel the queue bridge consumes, out of the channels the config manager knows.
        """
        for type_ in channel_types:
            for config in self.config_manager.generic_conn_api[type_].values():
                try:
                    self._channel_listeners.start(config)
                except Exception:
                    logger.warning('Channel listener could not be started for `%s`: %s', config['name'], format_exc())

# ################################################################################################################################

    def on_queue_bridge_channel_created(self, config:'anydict') -> 'None':
        """ Starts the listener of a channel the bridge consumes.
        """
        if self._channel_listeners:
            self._channel_listeners.start(config)

# ################################################################################################################################

    def on_queue_bridge_channel_edited(self, config:'anydict') -> 'None':
        """ Updates the listener of a channel the bridge consumes.
        """
        if self._channel_listeners:
            self._channel_listeners.update(config)

# ################################################################################################################################

    def on_queue_bridge_channel_deleted(self, channel_id:'int') -> 'None':
        """ Stops the listener of a channel the bridge consumes and deletes its stream.
        """
        if self._channel_listeners:
            self._channel_listeners.stop(channel_id, needs_stream_delete=True)

# ################################################################################################################################

    def _start_api_portal_listener(self) -> 'None':
        """ Starts the greenlet that answers API portal requests arriving via Redis Streams.
        """
        try:
            from zato.server.api_portal.listener import start_api_portal_listener
            start_api_portal_listener(self)
        except Exception:
            logger.warning('API portal listener could not be started: %s', format_exc())

# ################################################################################################################################

    def _start_rule_engine_change_listener(self) -> 'None':
        """ Starts the greenlet that consumes rule engine change announcements arriving via Redis Streams
        and keeps this process's invocation caches correct.
        """
        try:
            start_rule_engine_change_listener(self)
        except Exception:
            logger.warning('Rule engine change listener could not be started: %s', format_exc())

# ################################################################################################################################

    def _start_pubsub_backend(self):

        # Messages, queues and delivery state are in the Zato database that the Zato_Database_* variables select.
        audit_log = AuditLog(self.name)

        # The subscriber and topic pairs of the configuration database, which the first synchronization below builds,
        # and which publications and fetches read from then on.
        self.pubsub_subscription_list = SubscriptionList()

        # The names of the topics of the configuration database that are inactive, which publications refuse
        self.pubsub_inactive_topics = set()

        self.pubsub_backend = SQLPubSubBackend(
            audit_log=audit_log,
            crypto_manager=self.crypto_manager,
            encrypt_at_rest=self.encrypt_at_rest,
            subscription_list=self.pubsub_subscription_list,
            inactive_topics=self.pubsub_inactive_topics,
        )

        # On PostgreSQL, this server becomes the active one before it reads any pub/sub state, so that it starts
        # .. from everything the server it replaces committed, and that server changes nothing from now on ..
        self.pubsub_backend.take_over()

        # .. the shared objects are in the same database, whose every transaction confirms the generation ..
        self.shared_objects = SharedObjectStore()

        # .. and only now is the state read. Each step that writes to the database may run again as a whole,
        # .. so it waits for the database through an outage or a failover that begins after the takeover.
        call_until_available('Pub/sub subscriptions sync', self.config_manager._sync_pubsub_subscriptions)
        self.config_manager._sync_pubsub_topics()

        # All delivery greenlets share the backend - its per-subscriber events
        # wake their blocking fetches up, so no dedicated connections are needed.
        self.pubsub_push_delivery = PushDelivery(self, self.pubsub_backend)

        # Publishing to an outgoing connection is only possible once its type knows how to be delivered to ..
        register_delivery_handlers()

        # .. the queues of the connections published to before this server started come back here ..
        call_until_available('Outgoing queues restore', self.config_manager.restore_outgoing_subscriptions)

        # .. and so do the topics of the services published to before this process started.
        call_until_available('Service topics restore', self.config_manager.restore_service_topics)

        for sub_key in self.config_manager._push_subs:
            self.pubsub_push_delivery.start_sub_key(sub_key)

        # The reconciler commits the difference between the subscription list and the rows
        from zato.server.base.config_manager.pubsub_reconciler import start_subscription_reconciler
        start_subscription_reconciler(self.config_manager)

        logger.info('PubSub SQL backend started')

# ################################################################################################################################

    def _start_audit_export(self) -> 'None':
        """ Starts the OTLP export of the audit log if an endpoint is configured. A configuration that cannot
        be read is logged and leaves the export off, the server itself starts regardless.
        """
        from zato.common.audit_log.export.state import ModuleCtx as ExportCtx, start_audit_export
        from zato.common.version import get_version

        # The version is reported without the product name in front of it
        version = get_version().replace('Zato ', '', 1)

        _ = start_audit_export(
            service_name=ExportCtx.Service_Server,
            server_name=self.name,
            instance_id=self.deployment_key,
            version=version,
        )

# ################################################################################################################################

    def _pre_initialize(self) -> 'None':

        with closing(self.odb.session()) as session:

            # The built-in channels and gateways ..
            openapi_created = ensure_openapi_channel_exists(session)
            mcp_created = ensure_mcp_gateway_exists(session)
            mcp_oauth_metadata_created = ensure_mcp_oauth_metadata_channel_exists(session)

            # .. the alerting sweep ..
            alerting_job_created = ensure_alerting_job_exists(session)

            # .. and the alerting probes, of which the test transfer one is created inactive.
            cert_check_job_created = ensure_cert_check_job_exists(session)
            ms_health_job_created = ensure_ms_health_job_exists(session)
            test_transfer_job_created = ensure_test_transfer_job_exists(session)

            # .. and the DLQ rule of outgoing connections.
            dlq_rule_job_created = ensure_dlq_rule_job_exists(session)

            created_flags = [
                openapi_created,
                mcp_created,
                mcp_oauth_metadata_created,
                alerting_job_created,
                cert_check_job_created,
                ms_health_job_created,
                test_transfer_job_created,
                dlq_rule_job_created,
            ]

            needs_commit = any(created_flags)

            if needs_commit:
                session.commit()

            if openapi_created:
                logger.info('Created OpenAPI handler channel')

            if mcp_created:
                logger.info('Created MCP gateway')

            if mcp_oauth_metadata_created:
                logger.info('Created MCP OAuth protected resource metadata channel')

            if alerting_job_created:
                logger.info('Created alerting sweep job')

            if cert_check_job_created:
                logger.info('Created certificate check job')

            if ms_health_job_created:
                logger.info('Created Microsoft health probe job')

            if test_transfer_job_created:
                logger.info('Created test transfer job (inactive)')

            if dlq_rule_job_created:
                logger.info('Created DLQ rule job')

# ################################################################################################################################

    def _load_pubsub_permissions(self) -> 'None':
        """ Load pub/sub permissions from database into the pattern matcher.
        """
        with closing(self.odb.session()) as session:

            permissions = session.query(
                PubSubPermission.pattern,
                PubSubPermission.access_type,
                SecurityBase.username,
                SecurityBase.name
            ).join(
                SecurityBase, PubSubPermission.sec_base_id == SecurityBase.id
            ).filter(
            ).filter(
                SecurityBase.is_active == True  # noqa: E712
            ).all()



            client_permissions = {}
            username_to_sec_name = {}

            for pattern_str, _access_type, username, sec_name in permissions:

                # Publish/subscribe identifies its clients by the username of their security definitions.
                username = cast_('str', username)

                if username not in client_permissions:
                    client_permissions[username] = []
                    username_to_sec_name[username] = sec_name

                # Parse the combined pattern string (e.g. "pub=demo.*\nsub=orders.*")
                for line in pattern_str.split('\n'):
                    line = line.strip()
                    if line.startswith('pub='):
                        client_permissions[username].append({
                            'pattern': line[4:],
                            'access_type': PubSub.API_Client.Publisher
                        })
                    elif line.startswith('sub='):
                        client_permissions[username].append({
                            'pattern': line[4:],
                            'access_type': PubSub.API_Client.Subscriber
                        })

            for username, perms in client_permissions.items():
                self.pubsub_pattern_matcher.add_client(username, perms)

                sec_name = username_to_sec_name.get(username)
                if sec_name:
                    _ = self.pubsub_subscriptions.register_user(username, sec_name)

            # Load subscriptions with sub_keys and their topics
            subscriptions = session.query(
                PubSubSubscription.sub_key,
                SecurityBase.username,
                SecurityBase.name
            ).join(
                SecurityBase, PubSubSubscription.sec_base_id == SecurityBase.id
            ).filter(
            ).filter(
                SecurityBase.is_active == True  # noqa: E712
            ).all()

            for sub_key, username, sec_name in subscriptions:
                username = cast_('str', username)
                _ = self.pubsub_subscriptions.register_user(username, sec_name, sub_key)

# ################################################################################################################################

    def deploy_pickup_dir(self, *, is_relayed:'bool') -> 'None':
        """ Deploys each Python file of the pickup directory that this process has not deployed with its current contents.
        A relayed deployment sends no event to the other processes.
        """
        py_files = get_python_files(self.hot_deploy_config.pickup_dir)
        for item in py_files:

            full_path = os.path.normpath(item['full_path'])

            # A file deployed again would import its module anew and discard the state that its services keep in it ..
            if full_path in self.deployed_file_digests:
                if self.deployed_file_digests[full_path] == get_file_digest(full_path):
                    continue

            # .. so only a file that is new to this process or that changed since is deployed,
            # and a file that the server refuses does not stop the deployment of the files after it.
            try:
                _ = self.invoke('zato.hot-deploy.create', {
                    'payload': item['data'],
                    'payload_name': full_path,
                    'is_relayed': is_relayed,
                })
            except Reportable as e:
                logger.info('File `%s` not deployed from the pickup directory -> %s', full_path, e.msg)

# ################################################################################################################################

    def reload_config(self):

        # Optionally, log what we're doing ..
        if _needs_details:
            logger.debug('Config reloading')

        # .. actually set up the configuration ..
        self.set_up_config(self)

        # .. the AMQP connectors are built anew below, so the ones running now stop first,
        # or their consumers would keep reading from the queues alongside the new ones ..
        self.config_manager.amqp_stop_all()

        # .. now reload it ..
        self.config_manager.init()
        self.config_manager.init_pubsub()

        # .. MCP gateways are skipped in init_generic_connections, and by the time
        # a config reload runs, all services are already deployed, so their wrappers
        # and tool registries can be rebuilt here ..
        self._create_mcp_gateways()

        # .. the reloaded configuration may hold channels the cached OpenAPI document predates,
        # e.g. ones an enmasse import wrote straight to the ODB, so the document is rebuilt from it now ..
        from zato.server.api_portal.cache import rebuild_spec_cache
        rebuild_spec_cache(self)

        # .. reload pub/sub permissions from database ..
        self._load_pubsub_permissions()

        # .. notify the pub/sub server too ..
        pubsub_msg = Bunch()
        pubsub_msg.cid = new_cid_server()
        pubsub_msg.action = PUBSUB.RELOAD_CONFIG.value

        # .. reload the scheduler if it was started ..
        if self._scheduler_started:
            scheduler_adapter = SchedulerODBAdapter(self.odb)
            self._scheduler.reload(scheduler_adapter, self._scheduler_run_state, needs_reply=True)

        # .. reload the queue bridge if it was started ..
        if self._queue_bridge_started:
            self._reload_queue_bridge()

        # .. finally, log what happened.
        logger.info('Config loaded OK')

# ################################################################################################################################

    def get_logging(self) -> 'strdict':
        out = get_logging_levels()
        return out

# ################################################################################################################################

    def test_logging(self, text:'str') -> 'strdict':
        out = test_logging_levels(text)
        return out

# ################################################################################################################################

    def set_logging(self, text:'str') -> 'strdict':
        out = set_logging_levels(text)

        # The other process of the server sets the same levels
        self.config_dispatcher.relay_only({
            'action': BrokerMessageServer.Logging_Set.value,
            'text': text,
        })

        return out

# ################################################################################################################################

    def get_log_destinations(self) -> 'strdict':
        out = get_log_destinations(self.repo_location)
        return out

# ################################################################################################################################

    def set_log_destination(self, vendor:'str', destination:'strdict') -> 'strdict':
        out = set_log_destination(self.repo_location, vendor, destination)
        return out

# ################################################################################################################################

    def delete_log_destination(self, vendor:'str', destination_id:'int') -> 'strdict':
        out = delete_log_destination(self.repo_location, vendor, destination_id)
        return out

# ################################################################################################################################

    def ping_log_destination(self, vendor:'str', destination_id:'int') -> 'strdict':
        out = ping_log_destination(self.repo_location, vendor, destination_id)
        return out

# ################################################################################################################################

    def get_env_repo_dir(self) -> 'anydict':
        """ Returns where the dashboard keeps checkouts of repositories for this server.
        """
        # Zato
        from zato.server.env_repo import get_repo_dir

        out = {'repo_dir': get_repo_dir(self)}
        return out

# ################################################################################################################################

    def deploy_env_repo(self, path:'str', files:'strlist', is_full:'bool') -> 'anydict':
        """ Deploys a checkout of a repository the dashboard pulled, see zato.server.env_repo.deploy.
        """
        # Zato
        from zato.server.env_repo import deploy

        out = deploy(self, path, files, is_full)
        return out

# ################################################################################################################################

    def import_enmasse(self, file_content:'str', file_name:'str') -> 'str':

        # stdlib
        import json
        import tempfile

        # Zato
        from zato.server.commands import CommandsFacade

        # Local aliases
        commands = CommandsFacade()
        commands.init(self)

        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as temp_file:
            _ = temp_file.write(file_content)
            temp_file_path = temp_file.name

        try:
            result = commands.run_enmasse_sync_import(temp_file_path)

            response = {
                'is_ok': result.is_ok,
                'exit_code': result.exit_code,
                'stdout': result.stdout,
                'stderr': result.stderr,
                'is_timeout': result.is_timeout,
                'timeout_msg': result.timeout_msg if result.is_timeout else '',
                'total_time': result.total_time,
                'len_stdout_human': result.len_stdout_human,
                'len_stderr_human': result.len_stderr_human,
            }

            return json.dumps(response)

        except Exception:
            exc = format_exc()
            logger.warning('Could not import enmasse: %s', exc)
            return json.dumps({
                'is_ok': False,
                'exit_code': -1,
                'stdout': '',
                'stderr': exc,
                'is_timeout': False,
                'timeout_msg': '',
                'total_time': '',
                'len_stdout_human': '',
                'len_stderr_human': '',
            })
        finally:
            os.unlink(temp_file_path)

# ################################################################################################################################

    def export_enmasse(self):

        # Zato
        from zato.server.commands import CommandsFacade

        facade = CommandsFacade()
        facade.init(self)

        result = facade.run_enmasse_sync_export()

        # A completed export returns the file the command wrote ..
        if result.is_ok:
            with open('/tmp/enmasse-export.yaml') as f:
                data = f.read()
            return data

        # .. while a failed one is reported as an error, never as the content of the file.
        else:
            message = f'Enmasse export failed, exit code: `{result.exit_code}`, timeout: `{result.timeout_msg}`, ' + \
                f'stdout: `{result.stdout}`, stderr: `{result.stderr}`'
            raise Exception(message)

# ################################################################################################################################

    def import_demo_scheduler(self):

        import zato.server.service.internal.scheduler
        from zato.server.commands import CommandsFacade

        config_path = os.path.join(os.path.dirname(zato.server.service.internal.scheduler.__file__), 'demo-enmasse.yaml')

        facade = CommandsFacade()
        facade.init(self)

        result = facade.run_enmasse_sync_import(config_path)
        return result.is_ok

# ################################################################################################################################

    def import_demo_hl7(self):

        from zato.server.demo import import_demo_data

        result = import_demo_data(self)
        return result

# ################################################################################################################################

    def import_demo_tutorial(self):

        from zato.server.demo_tutorial import import_demo_tutorial

        result = import_demo_tutorial(self)
        return result

# ################################################################################################################################

    def get_hl7_mllp_port(self):
        """ Returns the port the shared HL7 MLLP listener accepts connections on in this process -
        zero when no listener is running, i.e. when there are no MLLP channels.
        """
        from zato.server.generic.api.channel_hl7_mllp import get_internal_port

        result = get_internal_port()
        return result

# ################################################################################################################################

    def get_hl7_mllp_listener_bounds(self):
        """ Returns the bounds the shared HL7 MLLP listener of this process enforces on every channel -
        the largest message in bytes and the idle timeout in seconds. Invoked by the Dashboard and by
        enmasse, which judge a channel being saved against them.
        """
        from zato.server.generic.api.channel_hl7_mllp import get_listener_bounds

        result = get_listener_bounds()
        return result

# ################################################################################################################################

    def import_demo_ibm_mq(self):

        import zato.server.service.internal.ibm_mq
        from zato.server.commands import CommandsFacade

        config_path = os.path.join(os.path.dirname(zato.server.service.internal.ibm_mq.__file__), 'demo-enmasse.yaml')

        facade = CommandsFacade()
        facade.init(self)

        result = facade.run_enmasse_sync_import(config_path)
        return result.is_ok

# ################################################################################################################################

    def import_demo_kafka(self):

        import zato.server.service.internal.kafka
        from zato.server.commands import CommandsFacade

        config_path = os.path.join(os.path.dirname(zato.server.service.internal.kafka.__file__), 'demo-enmasse.yaml')

        facade = CommandsFacade()
        facade.init(self)

        result = facade.run_enmasse_sync_import(config_path)
        return result.is_ok

# ################################################################################################################################

    def import_demo_file_transfer(self):

        from zato.server.demo_file_transfer import import_demo_file_transfer

        result = import_demo_file_transfer(self)
        return result

# ################################################################################################################################

    def resume_demo_file_transfer(self) -> 'None':

        from zato.server.demo_file_transfer import resume_demo_file_transfer

        try:
            resume_demo_file_transfer(self)
        except Exception:
            logger.warning('Could not resume the file transfer demo -> %s', format_exc())

# ################################################################################################################################

    def import_demo_pubsub(self):

        import zato.server.service.internal.pubsub
        from zato.common.api import Default_Demo_PubSub_Service_File_Data
        from zato.common.util.open_ import open_w
        from zato.server.commands import CommandsFacade

        pubsub_dir = os.path.dirname(zato.server.service.internal.pubsub.__file__)
        config_path = os.path.join(pubsub_dir, 'demo-enmasse.yaml')

        full_path = os.path.join(self.hot_deploy_config.pickup_dir, 'demo_pubsub_services.py')

        with open_w(full_path) as f:
            f.write(Default_Demo_PubSub_Service_File_Data)

        facade = CommandsFacade()
        facade.init(self)

        result = facade.run_enmasse_sync_import(config_path)

        if not result.is_ok:
            logger.warning('import_demo_pubsub: enmasse failed, stdout=%s, stderr=%s',
                result.stdout.strip(), result.stderr.strip())

        return result.is_ok

# ################################################################################################################################

    def get_demo_config(self) -> 'strdict':

        from zato.server.demo_config import get_demo_config_details

        result = get_demo_config_details(self)
        return result

# ################################################################################################################################

    def save_demo_config(self, states:'strdict') -> 'strdict':

        from zato.server.demo_config import save_demo_config

        result = save_demo_config(self, states)
        return result

# ################################################################################################################################

    def get_sdk_secret_field_names(self, type_:'str') -> 'strdict':
        """ Returns the names of the Secret fields an SDK connector type declares - an empty list
        if the type is not a registered connector type. Invoked by enmasse, which has no access
        to connector classes because they exist only inside a running server.
        """
        from zato.server.generic.api.outconn_sdk import get_secret_field_names

        names = list(get_secret_field_names(self.config_manager, type_))

        out = {'names': names}
        return out

# ################################################################################################################################

    def resolve_on_prem_gateway_remote_address(self, id:'int') -> 'strdict':
        """ Returns the remote address of a connected on-prem gateway and the DNS name that the hub
        resolves it to at the time of the call. Invoked by the Dashboard.
        """
        from zato.server.on_prem_gateway import OnPremGatewayManager

        manager = OnPremGatewayManager(self)
        gateway = manager.get_by_id(id)

        if not gateway:
            raise Exception(f'On-prem gateway with id `{id}` not found')

        response = manager.hub.resolve_remote_address(gateway['name'])

        out = {
            'remote_address': response['remote_address'],
            'dns_name': response['dns_name'],
        }
        return out

# ################################################################################################################################

    def _import_demo_config_on_first_start(self) -> 'None':

        from zato.server.demo_config import import_demo_config_on_first_start

        import_demo_config_on_first_start(self)

# ################################################################################################################################

    def import_test_pubsub_enmasse(self):

        # Zato
        from zato.server.commands import CommandsFacade
        import zato.server.service.internal.pubsub

        config_path = os.path.join(os.path.dirname(zato.server.service.internal.pubsub.__file__), 'enmasse.yaml')

        facade = CommandsFacade()
        facade.init(self)

        result = facade.run_enmasse_sync_import(config_path)
        return result.is_ok

# ################################################################################################################################

    def download_pubsub_openapi(self):

        # Zato
        import zato.server.service.internal.pubsub

        openapi_path = os.path.join(os.path.dirname(zato.server.service.internal.pubsub.__file__), 'openapi.yaml')

        with open(openapi_path) as f:
            data = f.read()

        return data

# ################################################################################################################################

    def set_scheduler_address(self, scheduler_address:'str') -> 'None':
        pass

# ################################################################################################################################

    def _stop_after_timeout(self):

        # psutil
        import psutil

        now = utcnow()
        stop_at = now + timedelta(seconds=cast_('int', self.stop_after))

        while now < stop_at:
            logger.info(f'Now is {now}; waiting to stop until {stop_at}')
            now = utcnow()
            sleep(1)

        logger.info(f'Stopping Zato after {self.stop_after}s')

        # All the pids that we will stop
        to_stop:'intset' = set()

        # Details of each process
        details = {}

        # Our own PID
        our_pid = os.getpid()

        # If a pid has any of these names in its name or command line,
        # we consider it a process that will be stopped.
        to_include = ['zato']

        for proc in list(psutil.process_iter(['pid', 'name'])):
            proc_name = proc.name()
            proc_cmd_line = ' '.join(proc.cmdline())
            for item in to_include:
                if (item in proc_name) or (item in proc_cmd_line):
                    to_stop.add(proc.pid)
                    details[proc.pid] = f'{proc_name}; {proc_cmd_line}'
                    logger.info('Found PID: %s; Name: %s; Cmd. line: %s', proc.pid, proc_name, proc_cmd_line)
                    break

        logger.info('Pids collected: %s; our PID: %s', to_stop, our_pid)

        # Remove our PID so that we do not stop ourselves too early
        to_stop.remove(our_pid)

        # Now, we can stop all the other processes
        for pid in to_stop:
            logger.info('Stopping PID %s (%s)', pid, details[pid])
            os.kill(pid, 9)

        # Finally, we can stop ourselves
        os.kill(our_pid, 9)

# ################################################################################################################################

    def set_up_api_key_config(self):

        # Prefer the value from environment variables ..
        if not (api_key_header := os.environ.get(API_Key.Env_Key)):

            # .. otherwise, use the default one .
            api_key_header = API_Key.Default_Header

        # .. now, we can set it for later use.
        self.api_key_header = api_key_header
        self.api_key_header_key = 'HTTP_' + self.api_key_header.upper().replace('-', '_')

# ################################################################################################################################

    def invoke_startup_services(self) -> 'None':
        stanza = 'startup_services'
        _invoke_startup_services('Parallel', stanza, self.fs_server_config, self.repo_location, self.config_dispatcher, None)

# ################################################################################################################################

    def _set_ide_password(self, ide_username:'str', ide_password:'str') -> 'None':
        service_name = 'zato.security.basic-auth.change-password'
        request = {
            'name': ide_username,
            'is_active': True,
            'type_': SEC_DEF_TYPE.BASIC_AUTH,
            'password': ide_password,
        }
        _ = self.invoke(service_name, request)

# ################################################################################################################################

    def apply_local_config(self) -> 'None':

        # A quickstart environment directory we are potentially in
        env_dir  = os.path.join(self.base_dir, '..')
        env_dir = os.path.abspath(env_dir)

        # A configuration file that may potentially exist
        env_json = os.path.join(env_dir, 'env.json')

        # Proceed only if the config file exists at all
        if os.path.exists(env_json):

            # Log what we are about to do
            self.logger.info('Found local config file -> %s', env_json)

            with open(env_json) as f:
                data = f.read()
                conf = loads(data)

                ide_username = conf.get('ide_username')
                ide_password = conf.get('ide_password')

                if ide_username and ide_password:
                    self.logger.info('Setting password for IDE user `%s`', ide_username)
                    self._set_ide_password(ide_username, ide_password)

# ################################################################################################################################

    def _remove_response_root_elem(self, data:'strdict') -> 'strdict':
        keys = list(data.keys())
        if len(keys) == 1:
            root = keys[0]
            if root.startswith('zato_') or root == 'response':
                data = data[root]

        return data

# ################################################################################################################################

    def _remove_response_elem(self, data:'strdict | anylist') -> 'strdict | anylist':

        if isinstance(data, dict):
            data = self._remove_response_root_elem(data)
        else:
            for idx, item in enumerate(data):
                item = self._remove_response_root_elem(item)
                data[idx] = item

        return data

# ################################################################################################################################

    def invoke(self, service:'str', request:'any_'=None, *args:'any_', **kwargs:'any_') -> 'any_':
        """ Invokes a service in the current process.
        """
        response = self.config_manager.invoke(
            service, request,
            data_format=kwargs.pop('data_format', DATA_FORMAT.DICT),
            serialize=kwargs.pop('serialize', True),
            *args, **kwargs)
        return response

# ################################################################################################################################

    def invoke_async(self, service:'str', request:'any_', callback:'callable_', *args:'any_', **kwargs:'any_') -> 'any_':
        """ Invokes a service in background.
        """
        return self.config_manager.invoke(service, request, is_async=True, callback=callback, *args, **kwargs)

# ################################################################################################################################

    def encrypt(self, data:'any_', prefix:'str'=SECRETS.PREFIX, *, needs_str:'bool'=True) -> 'strnone':
        """ Returns data encrypted using server's CryptoManager.
        """
        if data:
            data = data.encode('utf8') if isinstance(data, str) else data
            encrypted = self.crypto_manager.encrypt(data, needs_str=needs_str)
            return '{}{}'.format(prefix, encrypted)

# ################################################################################################################################

    def hash_secret(self, data:'str', name:'str'='zato.default') -> 'str':
        return self.crypto_manager.hash_secret(data, name)

# ################################################################################################################################

    def verify_hash(self, given:'str', expected:'str', name:'str'='zato.default') -> 'bool':
        return self.crypto_manager.verify_hash(given, expected, name)

# ################################################################################################################################

    def decrypt(self, data:'strbytes', _prefix:'str'=SECRETS.PREFIX, _marker:'str'=SECRETS.Encrypted_Indicator) -> 'str':
        """ Returns data decrypted using server's CryptoManager.
        """

        if isinstance(data, bytes):
            data = data.decode('utf8')

        if data and data.startswith((_prefix, _marker)):
            return self.decrypt_no_prefix(data.replace(_prefix, '', 1))
        else:
            return data # Already decrypted, return as is

# ################################################################################################################################

    def decrypt_no_prefix(self, data:'str') -> 'str':
        return self.crypto_manager.decrypt(data)

# ################################################################################################################################

    @staticmethod
    def start_server_process(server:'ParallelServer') -> 'None':
        """ Initializes the server process.
        """
        server.startup_callable_tool.invoke(SERVER_STARTUP.PHASE.BEFORE_SERVER_START, kwargs={
            'server': server,
        })

        ParallelServer.start_server(server)

# ################################################################################################################################

    def release_resources(self) -> 'bool':
        """ Stops pub/sub delivery, closes the SQL pools, stops the file transfer demo and sends the queued audit events,
        and returns whether this call released them, which only the first call in a started server does.
        """

        # A process that stops before the server started has no resources to release ..
        if not self.odb.session_initialized:
            return False

        # .. and the resources are released once, however many times a shutdown asks for it.
        if self._is_process_closing:
            return False

        self._is_process_closing = True

        # .. stop the pub/sub backend ..
        self.pubsub_push_delivery.stop()
        self.pubsub_backend.close()

        # Close SQL pools
        self.sql_pool_store.cleanup_on_stop()

        # The local servers of the file transfer demo that this process started go away with it
        from zato.server.demo_file_transfer import stop_demo_file_transfer
        stop_demo_file_transfer()

        # Audit events still queued for the collector go out before the process ends
        from zato.common.audit_log.export.state import stop_audit_export
        stop_audit_export()

        logger.info('Stopping server process (%s:%s) (%s)', self.name, self.pid, os.getpid())

        return True

# ################################################################################################################################

    def cleanup_on_stop(self) -> 'None':
        """ A shutdown cleanup procedure.
        """
        if self.release_resources():
            import sys
            sys.exit(0)

# ################################################################################################################################

    def notify_new_package(self, package_id:'int') -> 'None':
        """ Publishes a message on the broker so the server deploys a new package.
        """
        msg = {'action': HOT_DEPLOY.CREATE_SERVICE.value, 'package_id': package_id}
        self.config_dispatcher.publish(msg)

# ################################################################################################################################
# ################################################################################################################################

# Shortcut API methods

    def api_service_store_get_service_name_by_id(self, *args:'any_', **kwargs:'any_') -> 'any_':
        return self.service_store.get_service_name_by_id(*args, **kwargs)

    def api_config_manager_basic_auth_get_by_id(self, *args:'any_', **kwargs:'any_') -> 'any_':
        return self.config_manager.basic_auth_get_by_id(*args, **kwargs)

    def api_config_manager_reconnect_generic(self, *args:'any_', **kwargs:'any_') -> 'any_':
        return self.config_manager.reconnect_generic(*args, **kwargs)

# ################################################################################################################################

    def get_bearer_token(self, security_id:'int | None'=None, raw_params:'any_'=None) -> 'any_':
        return self.bearer_token_manager.get_bearer_token_from_odb(self.odb, security_id, raw_params)

# ################################################################################################################################

    def check_attr_exists(
        self,
        entity_type:'str',
        attr_name:'str',
        value:'any_',
        filter_name:'str'='',
        filter_value:'str'='',
        method:'str'='',
        http_accept:'str'='',
        ) -> 'str':
        import json
        from contextlib import closing
        from sqlalchemy import text

        # Map logical entity types used by the frontend to actual ODB table names ..
        _entity_type_to_table = {
            'security': 'sec_base',
            'generic_connection': 'generic_conn',
            'outgoing_rest': 'http_soap',
            'outgoing_soap': 'http_soap',
            'channel_rest': 'http_soap',
            'channel_soap': 'http_soap',
            'channel_openapi': 'generic_conn',
            'outgoing_amqp': 'out_amqp',
            'outgoing_odoo': 'out_odoo',
            'outgoing_sql': 'sql_pool',
            'groups': 'generic_object',
            'on_prem_gateway': 'generic_object',
            'scheduler': 'job',
            'channel_amqp': 'channel_amqp',
            'email_imap': 'email_imap',
            'email_smtp': 'email_smtp',
            'http_soap': 'http_soap',
            'channel': 'http_soap',
            'pubsub_topic': 'pubsub_topic',
        }

        # The attribute and filter names become column names in the query below, so each entity type accepts only its own ..
        _url_path_attr_names = ('name', 'url_path')
        _entity_type_to_attr_names = {
            'security': ('name', 'username'),
            'outgoing_rest': _url_path_attr_names,
            'outgoing_soap': _url_path_attr_names,
            'channel_rest': _url_path_attr_names,
            'channel_soap': _url_path_attr_names,
            'http_soap': _url_path_attr_names,
            'channel': _url_path_attr_names,
        }

        _entity_type_to_filter_names = {
            'security': ('sec_type',),
            'generic_connection': ('type_',),
        }

        # The http_soap table stores channels and outgoing connections together,
        # so uniqueness must be scoped by the connection direction and transport.
        # Groups are rows in generic_object and OpenAPI channels are rows in generic_conn,
        # so both must be scoped by their respective type_ discriminator columns -
        # the unique index on generic_object is (name, type_), regardless of subtype ..
        _entity_type_to_extra_where = {
            'outgoing_rest': "connection = 'outgoing' AND transport = 'plain_http'",
            'outgoing_soap': "connection = 'outgoing' AND transport = 'soap'",
            'channel_rest':  "connection = 'channel' AND transport = 'plain_http'",
            'channel_soap':  "connection = 'channel' AND transport = 'soap'",
            'channel':       "connection = 'channel'",
            'channel_openapi': "type_ = '{}'".format(GENERIC.CONNECTION.TYPE.CHANNEL_OPENAPI),
            'groups': "type_ = '{}'".format(Groups.Type.Group_Parent),
            'on_prem_gateway': "type_ = '{}'".format(On_Prem_Gateway.Type.On_Prem_Gateway),
        }

        # Every entity type must be mapped explicitly - a silent fall-through to the entity type itself
        # would turn the next unmapped type into a confusing SQL-level error instead of a clear one ..
        table_name = _entity_type_to_table.get(entity_type)
        if not table_name:
            raise Exception(f'Unmapped entity type `{entity_type}` in check_attr_exists')

        if entity_type in _entity_type_to_attr_names:
            attr_names = _entity_type_to_attr_names[entity_type]
        else:
            attr_names = ('name',)

        if attr_name not in attr_names:
            raise Exception(f'Invalid attribute `{attr_name}` for entity type `{entity_type}` in check_attr_exists')

        if filter_name:
            if entity_type in _entity_type_to_filter_names:
                filter_names = _entity_type_to_filter_names[entity_type]
            else:
                filter_names = ()

            if filter_name not in filter_names:
                raise Exception(f'Invalid filter `{filter_name}` for entity type `{entity_type}` in check_attr_exists')

        # A channel's url_path is shared across all transports, so this check must mirror
        # ensure_channel_is_unique from the create service - scoped by connection but not by
        # transport, with a clash reported only when the existing channel also uses
        # the same HTTP method and the same Accept header ..
        if attr_name == 'url_path' and entity_type in ('channel_rest', 'channel_soap'):

            url_path_query = "SELECT method, opaque1 FROM http_soap WHERE url_path = :val "
            url_path_query += "AND connection = 'channel'"
            url_path_params = {'val': value}

            with closing(self.odb.session()) as session:
                result = session.execute(
                    text(url_path_query),  # type: ignore[operator]
                    url_path_params
                )
                rows = result.fetchall()

            exists = False

            for row in rows:

                # .. the opaque JSON column genuinely may be NULL in the database ..
                opaque_raw = row[1]
                if opaque_raw is None:
                    opaque = {}
                else:
                    opaque = json.loads(opaque_raw)

                    # .. the column may be doubly-encoded depending on which code path saved it ..
                    if isinstance(opaque, str):
                        opaque = json.loads(opaque)

                # .. the http_accept key genuinely may be absent from opaque data ..
                row_http_accept = opaque.get('http_accept')

                # .. this is the same rule the create service applies in ensure_channel_is_unique.
                if row[0] == method and row_http_accept == http_accept:
                    exists = True
                    break

            out = json.dumps({'exists': exists})
            return out

        # The value we are checking for is always bound under this key ..
        params = {'val': value}

        # .. start with the primary equality condition ..
        where = f'{attr_name} = :val'

        # .. append any entity-specific scoping conditions ..
        extra_where = _entity_type_to_extra_where.get(entity_type)
        if extra_where:
            where = f'{where} AND {extra_where}'

        # .. and, when a scoping filter is given, narrow the check down further so that
        # .. it matches the real ODB unique constraint (e.g. username is unique per sec_type) ..
        if filter_name:
            where = f'{where} AND {filter_name} = :filter_value'
            params['filter_value'] = filter_value

        with closing(self.odb.session()) as session:
            query = f'SELECT 1 FROM {table_name} WHERE {where} LIMIT 1'

            result = session.execute(
                text(query),  # type: ignore[operator]
                params
            )

            exists = result.fetchone() is not None

        out = json.dumps({'exists': exists})
        return out

# ################################################################################################################################
# ################################################################################################################################

servernone = optional[ParallelServer]

# ################################################################################################################################
# ################################################################################################################################
