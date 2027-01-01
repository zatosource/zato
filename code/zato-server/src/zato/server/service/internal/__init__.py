# -*- coding: utf-8 -*-

"""
Copyright (C) 2022, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging
from contextlib import closing
from copy import deepcopy
from json import loads
from traceback import format_exc
# Zato
from zato.common.api import GENERIC, SECRET_SHADOW, ZATO_NONE
from zato.common.broker_message import MESSAGE_TYPE
from zato.common.const import SECRETS
from zato.common.typing_ import cast_
from zato.common.util.api import get_response_value, make_cid_public
from zato.common.util.sql import search as sql_search
from zato.common.worker_slot import is_config_process
from zato.server.service import AsIs, Int, Service

# ################################################################################################################################

if 0:
    from zato.common.typing_ import anylist
    from zato.server.config_runtime import ConfigRuntime

    ConfigRuntime = ConfigRuntime

# ################################################################################################################################

logger = logging.getLogger('zato_admin')

# ################################################################################################################################

success_code = 0
success = '<error_code>{}</error_code>'.format(success_code)

# The keys a listing never includes - the raw opaque column is among them because its JSON may hold a token of its own.
Listing_Secret_Keys = ('password', 'secret', 'static_token', 'private_key', GENERIC.ATTR_NAME)

# A value starting with either of these is encrypted already and is stored as it is.
Secret_Prefixes = (SECRETS.PREFIX, SECRETS.Encrypted_Indicator)

# The functions of zato.server.invoker that change the configuration of the server
_config_change_funcs = {'reload_config', 'create_event_permission', 'edit_event_permission', 'delete_event_permission'}

# The functions of event permissions, each of which receives the request as its only argument
_event_access_funcs = {
    'create_event_permission',
    'delete_event_permission',
    'edit_event_permission',
    'get_event_permission_activity',
    'get_event_permission_breakdown',
    'get_event_permission_history',
    'get_event_permission_list',
    'get_event_permission_usage',
}

# ################################################################################################################################

class SearchTool:
    """ Optionally attached to each internal service returning a list of results responsible for extraction
    and serialization of search criteria.
    """
    _search_attrs = 'num_pages', 'cur_page', 'prev_page', 'next_page', 'has_prev_page', 'has_next_page', 'page_size', 'total'

    def __init__(self, *criteria):
        self.criteria = criteria
        self.output_meta = {'search':{}}

    def __nonzero__(self):
        return self.output_meta['search'].get('num_pages')

    def set_output_meta(self, result):
        self.output_meta['search'].update(result.to_dict())

# ################################################################################################################################

class AdminService(Service):
    """ A Zato admin service, part of the Zato public API.
    """
    skip_before_handle = False

    # Whether the admin log includes the data of the response. A service whose responses are large sets it to False,
    # because the log formats the whole response, twice for a log that rotates.
    needs_response_data_log = True

    def __init__(self):
        super(AdminService, self).__init__()

# ################################################################################################################################

    def _init(self, is_http):
        if self._filter_by:
            self._search_tool = SearchTool(self._filter_by)
        super(AdminService, self)._init(is_http)

# ################################################################################################################################

    def before_handle(self):

        # Do not run if the service explicitly tells us not to
        if self.skip_before_handle:
            return

        if self.server.is_admin_enabled_for_info:

            # Prefer that first because it may be a generic connection
            # in which case we want to access its opaque attributes
            # that are not available through self.request.input.
            try:
                data = self.request.raw
                if not isinstance(data, dict):
                    data = loads(data)
            except Exception:
                data = self.request.input

            if not data:
                return

            if not isinstance(data, dict):
                return

            to_copy = {}
            for k, v in data.items():
                to_copy[k] = v

            data = deepcopy(to_copy)

            for k in data:
                if 'password' in k:
                    data[k] = SECRET_SHADOW

            logger.info('Request; service:`%s`, data:`%s` cid:`%s`, ', self.name, data, self.cid)

# ################################################################################################################################

    def handle(self, *args, **kwargs):
        raise NotImplementedError('Should be overridden by subclasses (AdminService.handle -> {})'.format(self.name))

# ################################################################################################################################

    def after_handle(self):

        if self.server.is_admin_enabled_for_info:
            if self.needs_response_data_log:
                logger.info('Response; service:`%s`, data:`%s` cid:`%s`, ',
                    self.name, get_response_value(self.response), self.cid)
            else:
                logger.info('Response; service:`%s`, cid:`%s`', self.name, self.cid)

        if hasattr(self, '_search_tool'):
            search_meta = self._search_tool.output_meta['search']
            if search_meta:
                self.response.headers['X-Zato-Page-Current'] = search_meta['cur_page']
                self.response.headers['X-Zato-Page-Size'] = search_meta['page_size']
                self.response.headers['X-Zato-Page-Total'] = search_meta['num_pages']
                self.response.headers['X-Zato-Page-Previous'] = search_meta['prev_page']
                self.response.headers['X-Zato-Page-Next'] = search_meta['next_page']
                self.response.headers['X-Zato-Page-Has-Previous'] = search_meta['has_prev_page']
                self.response.headers['X-Zato-Page-Has-Next'] = search_meta['has_next_page']
                self.response.headers['X-Zato-Result-Total'] = search_meta['total']

# ################################################################################################################################

    def get_data(self, *args, **kwargs):
        raise NotImplementedError('Should be overridden by subclasses (AdminService.get_data)')

# ################################################################################################################################

    def _search(self, search_func, session=None, *args, **kwargs) -> 'anylist':
        """ Adds search criteria to an SQLAlchemy query based on the service's (self) search configuration.
        """

        # Should we break the results into individual pages
        needs_pagination = self.request.input.get('paginate')

        if needs_pagination:
            result = sql_search(search_func, self.request.input, self._filter_by, session, *args, **kwargs)
            self._search_tool.set_output_meta(result)
            logger.info('_search: pagination meta -> %s', self._search_tool.output_meta)
        else:
            # No pagination requested at all
            result = search_func(session, *args)

        return result

# ################################################################################################################################

    def strip_listing_secrets(self, items:'anylist') -> 'anylist':
        """ Removes every secret from the items of a listing and returns them as a list of dicts.
        A listing never includes a secret, encrypted or not, because the browser must never receive it.
        """
        out:'anylist' = []

        for item in items:

            # A row straight from a query is converted to a dict first, the same way the payload does it ..
            if hasattr(item, '_asdict'):
                item = item._asdict()

            # .. and the secrets are popped from what is a dict or a Bunch by now.
            for key in Listing_Secret_Keys:
                _ = item.pop(key, None)

            out.append(item)

        return out

# ################################################################################################################################

    def encrypt_input_secret(self, value:'str') -> 'str':
        """ Returns the value encrypted for storage - an empty one, and one that is encrypted already, come back as they are.
        """
        if not value:
            return value

        if value.startswith(Secret_Prefixes):
            return value

        encrypted = self.server.encrypt(value)
        out = cast_('str', encrypted)

        return out

# ################################################################################################################################

class Ping(AdminService):
    """ A ping service, useful for API testing.
    """
    name = 'demo.ping'

    def handle(self):
        pub_cid = make_cid_public(self.cid)
        self.response.payload = f'{{"is_ok":true, "cid":"{pub_cid}"}}'

# ################################################################################################################################

class ServerFunctionInvoker(AdminService):

    name = 'zato.server.invoker'

    def is_config_change(self) -> 'bool':
        out = self.request.raw['func_name'] in _config_change_funcs
        return out

    def handle(self):
        func_name = self.request.raw['func_name']
        func = getattr(self.server, func_name)

        if func_name == 'import_enmasse':
            file_content = self.request.raw.get('file_content', '')
            file_name = self.request.raw.get('file_name', 'enmasse.yaml')
            response = func(file_content, file_name)
        elif func_name == 'check_attr_exists':
            entity_type = self.request.raw['entity_type']
            attr_name = self.request.raw['attr_name']
            value = self.request.raw['value']
            filter_name = self.request.raw.get('filter_name', '')
            filter_value = self.request.raw.get('filter_value', '')
            method = self.request.raw.get('method', '')
            http_accept = self.request.raw.get('http_accept', '')

            response = func(entity_type, attr_name, value, filter_name, filter_value, method, http_accept)
        elif func_name in ('test_logging', 'set_logging'):
            text = self.request.raw['text']
            response = func(text)
        elif func_name == 'get_bearer_token':
            from json import loads as json_loads
            security_id = self.request.raw.get('security_id', '')

            # The Dashboard sends the ID as a string, and an empty one for a form that has not been saved yet
            if security_id:
                security_id = int(security_id)
            else:
                security_id = None

            raw_params_json = self.request.raw.get('raw_params_json', '')
            raw_params = json_loads(raw_params_json) if raw_params_json else None
            response = func(security_id, raw_params)
        elif func_name == 'save_demo_config':
            states = self.request.raw['states']
            response = func(states)
        elif func_name in _event_access_funcs:
            response = func(self.request.raw)
        elif func_name == 'get_sdk_secret_field_names':
            type_ = self.request.raw['type_']
            response = func(type_)
        elif func_name == 'resolve_on_prem_gateway_remote_address':
            id = int(self.request.raw['id'])
            response = func(id)
        elif func_name == 'reload_config':

            # The worker loads the configuration database whether or not a step of the reload of the config process failed,
            # and a failed reload of the config process is retried until one succeeds, while the caller receives the error.
            if is_config_process():
                config_runtime = cast_('ConfigRuntime', self.server.worker)

                try:
                    response = func()
                except Exception:
                    config_runtime.schedule_reload_retry()
                    raise
                else:
                    config_runtime.cancel_reload_retry()
                finally:
                    config_runtime.request_worker_reload()
            else:
                response = func()
        else:
            response = func()

        self.response.payload = response

# ################################################################################################################################

class ChangePasswordBase(AdminService):
    """ A base class for handling the changing of any of the ODB passwords.
    """
    changes_config = True
    password_required = True

    input = 'password', Int('-id'), '-name', '-type_'
    output = AsIs('id'),

    def _handle(self, class_, auth_func, action, name_func=None, instance_id=None, msg_type=MESSAGE_TYPE.TO_PARALLEL_ALL,
        *args, **kwargs):

        instance_id = instance_id or self.request.input.get('id')
        instance_name = self.request.input.name

        logger.info('ChangePasswordBase._handle: action=%s, class=%s, id=%s, name=%s',
            action, class_.__name__, instance_id, instance_name)

        with closing(self.odb.session()) as session:
            password = self.request.input.get('password', '')

            password_decrypted = self.server.decrypt(password) if password else password

            try:
                if self.password_required:
                    if not password_decrypted:
                        raise Exception('Password must not be empty')

                # Construct a basic query ..
                query = session.query(class_)

                # .. look up by ID if it is given ..
                if instance_id:
                    query = query.filter(class_.id==instance_id)

                # .. try to use the name if ID is not available ..
                elif instance_name:
                    query = query.filter(class_.name==instance_name)

                # .. otherwise, we do not know how to find the instance -> raise an exception.
                else:
                    raise Exception('Either ID or name are required on input')

                # If we are here, it means that we can find the instance.
                instance = query.first()

                if not instance:
                    raise Exception('Could not find instance with id:`{}` and name:`{}` ({})'.format(
                        instance_id, instance_name, class_))

                # A lookup by name still publishes the id, so the live config layers
                # that cache credentials by id, e.g. security groups, can update themselves.
                if not instance_id:
                    instance_id = instance.id

                auth_func(instance, password_decrypted)

                session.add(instance)
                session.commit()

                if msg_type:
                    name = name_func(instance) if name_func else instance.name

                    self.request.input.id = instance_id
                    self.request.input.action = action
                    self.request.input.name = name
                    self.request.input.password = password_decrypted
                    self.request.input.salt = kwargs.get('salt')

                    # Always return ID of the object whose password we changed
                    self.response.payload.id = instance_id

                    for attr in kwargs.get('publish_instance_attrs', []):
                        self.request.input[attr] = getattr(instance, attr, ZATO_NONE)

                    self.config_dispatcher.publish(self.request.input)

            except Exception:
                self.logger.error('Could not update password, e:`%s`', format_exc())
                session.rollback()

                raise

# ################################################################################################################################
