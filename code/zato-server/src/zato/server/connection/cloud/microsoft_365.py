# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from importlib import import_module
from json import loads
from logging import getLogger
from threading import RLock
from time import monotonic

# Zato
from zato.common.api import Microsoft365
from zato.common.audit_log.calls import record_remote_call
from zato.common.audit_log.common import AuditSource
from zato.common.const import SECRETS
from zato.common.typing_ import cast_
from zato.common.util.tls_verify import patch_requests_session_verify

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from O365 import Account
    from zato.common.audit_log.api import AuditLog
    from zato.common.typing_ import any_, stranydict

    AuditLog = AuditLog

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_default = Microsoft365.Default

# The client libraries, imported when the first account is built
_libraries_module = 'zato.server.connection.cloud.microsoft_365_libraries'

# ################################################################################################################################
# ################################################################################################################################

class Microsoft365Client:
    """ Client for Microsoft 365 cloud APIs. All the attributes of the underlying O365 account,
    e.g. mailbox, schedule, directory or connection, are available directly on this class.
    """
    def __init__(self, config:'stranydict') -> 'None':

        self.config = config
        self.name = config['name']

        # The OAuth scopes to request tokens for - the actual value is extracted from the config in _build_impl.
        self.scopes = []

        # The underlying O365 account is built lazily, on first use,
        # so that a misconfigured connection does not break server startup.
        self.impl = None

        # Makes sure only one caller builds the account or renews its token.
        self.impl_lock = RLock()

        # The audit log every Graph request is recorded in - the wrapper attaches it
        # after construction. It starts as None right here, in __init__, because
        # a lookup of an attribute this class does not have would go through
        # __getattr__ and trigger the account's construction.
        self.zato_audit_log: 'AuditLog | None' = None

# ################################################################################################################################

    def __getattr__(self, name:'str') -> 'any_':

        # Dunder lookups, e.g. during copy or pickle operations, must never
        # trigger the account's construction because that would mean network calls.
        if name.startswith('__'):
            raise AttributeError(name)

        # This method is called only for attributes not found on this class,
        # in which case they are looked up on the underlying O365 account.
        impl = self._get_impl()

        out = getattr(impl, name)
        return out

# ################################################################################################################################

    def _build_impl(self) -> 'Account':

        config = self.config

        # Extra configuration options are kept in an opaque JSON attribute - flatten them into the config dict.
        opaque1 = config.pop('opaque1', None) or '{}'
        opaque1 = loads(opaque1)
        config.update(opaque1)

        tenant_id = config['tenant_id']
        client_id = config['client_id']

        # The secret lives in the secret column, except for connections created
        # before it moved there, which keep it in the opaque attributes.
        secret_value = config.get('secret')
        if (not secret_value) or secret_value.startswith(SECRETS.Auto_Generated_Prefix):
            secret_value = config.get('secret_value') or config.get('password')

        if not secret_value:
            raise Exception(f'Secret value not found for `{self.name}`')

        credentials = (client_id, secret_value)

        # Whether TLS certificates should be verified - turned off only when testing against local servers.
        verify_tls = config.get('verify_tls')
        if verify_tls is None:
            verify_tls = _default.Verify_TLS

        # The base address of the Graph API - it is the public cloud unless configured otherwise.
        api_address = config.get('address') or _default.Address
        api_address = api_address.rstrip('/')

        # The sessions of the account and of its MSAL client verify TLS as verify_tls says,
        # whatever CA bundle the environment names ..
        patch_requests_session_verify()

        libraries = import_module(_libraries_module)

        # Build the protocol object pointing to the Graph API address ..
        protocol = libraries.MSGraphProtocol()

        # .. a non-default address means we need to rewrite the URLs the protocol builds ..
        if api_address != _default.Address:
            protocol.protocol_url = f'{api_address}/'
            protocol.protocol_scope_prefix = f'{api_address}/'
            protocol.service_url = f'{api_address}/{protocol.api_version}/'

        # .. the client credentials grant always requests the API's .default scope - the actual
        # .. permissions are the application ones granted to the app registration in the tenant ..
        default_scope = protocol.prefix_scope('.default')
        self.scopes = [default_scope]

        # .. each account keeps its tokens in its own in-memory backend
        # .. so that multiple connections never step on each other ..
        token_backend = libraries.MemoryTokenBackend()

        # .. now, the account object itself can be created ..
        account = libraries.Account(
            credentials,
            auth_flow_type='credentials',
            tenant_id=tenant_id,
            protocol=protocol,
            token_backend=token_backend,
            verify_ssl=verify_tls,
        )

        # .. the server that issues OAuth tokens is Microsoft's unless configured otherwise,
        # .. in which case the MSAL authority needs to point to the custom one ..
        auth_server_url = config.get('auth_server_url') or _default.Auth_Server_URL
        auth_server_url = auth_server_url.rstrip('/')

        if auth_server_url != _default.Auth_Server_URL:
            self._set_custom_auth_server(account, auth_server_url, tenant_id, verify_tls)

        # .. obtain the initial token, e.g. wrong credentials will be rejected here ..
        is_authenticated = account.authenticate(requested_scopes=self.scopes)

        if not is_authenticated:
            raise Exception(f'Could not authenticate to Microsoft 365 ({self.name})')

        # .. every Graph request of this account is recorded as an audit event ..
        if self.zato_audit_log:
            self._wrap_connection(account)

        # .. and hand the account back to our caller.
        return account

# ################################################################################################################################

    def _wrap_connection(self, account:'Account') -> 'None':
        """ Wraps the account's own request method - the one funnel every Graph call
        of every O365 object goes through - so each call writes one audit event
        with its outcome and duration, the same shape REST outgoing records.
        """
        connection = account.con
        impl_request = connection.oauth_request

        def audited_request(url:'str', method:'str', **kwargs:'any_') -> 'any_':

            # The connection is wrapped only when an audit log is attached ..
            audit_log = cast_('AuditLog', self.zato_audit_log)

            # .. and each call is timed from here on.
            start = monotonic()

            # A failed call is recorded too, before the caller learns about it -
            # the O365 connection raises on HTTP errors, so exceptions cover them.
            try:
                response = impl_request(url, method, **kwargs)
            except Exception as e:
                duration_ms = int((monotonic() - start) * 1000)
                record_remote_call(audit_log, AuditSource.Microsoft_Cloud, self.name,
                    is_ok=False, duration_ms=duration_ms, status=str(e), endpoint=url)
                raise

            duration_ms = int((monotonic() - start) * 1000)
            record_remote_call(audit_log, AuditSource.Microsoft_Cloud, self.name,
                is_ok=True, duration_ms=duration_ms, endpoint=url)

            return response

        connection.oauth_request = audited_request

# ################################################################################################################################

    def _set_custom_auth_server(
        self,
        account:'Account',
        auth_server_url:'str',
        tenant_id:'str',
        verify_tls:'bool'
        ) -> 'None':
        """ Points the account's MSAL client to a non-default authorization server, e.g. a test one.
        """
        connection = account.con
        authority = f'{auth_server_url}/{tenant_id}'
        connection._msal_authority = authority

        libraries = import_module(_libraries_module)

        # Instance discovery must be off because the custom server is not in Microsoft's list of known hosts.
        connection._msal_client = libraries.ConfidentialClientApplication(
            client_id=connection.auth[0],
            client_credential=connection.auth[1],
            authority=authority,
            token_cache=connection.token_backend,
            instance_discovery=False,
            verify=verify_tls,
        )

# ################################################################################################################################

    def _get_impl(self) -> 'Account':

        # Build the account on first use, making sure only one caller does it ..
        with self.impl_lock:
            if self.impl is None:
                self.impl = self._build_impl()

            # .. client-credentials tokens cannot be refreshed in place,
            # .. so when the current one expires, a new one is requested.
            connection = self.impl.con
            if connection.token_backend.token_is_expired():
                is_renewed = connection.request_token(None, requested_scopes=self.scopes)

                if not is_renewed:
                    raise Exception(f'Could not renew a Microsoft 365 token ({self.name})')

        return self.impl

# ################################################################################################################################

    def zato_delete_impl(self, reason:'str'='') -> 'None':

        # There is nothing to close in the O365 account and, more importantly, having this method here
        # means that deleting the connection never triggers a lazy build of an account via __getattr__.
        with self.impl_lock:
            self.impl = None

# ################################################################################################################################

    def ping(self) -> 'None':

        # Get the underlying account ..
        impl = self._get_impl()

        # .. and confirm the credentials work by listing one user from the directory.
        url = f'{impl.protocol.service_url}users'
        response = impl.con.get(url, params={'$top': 1})

        logger.info('Microsoft 365 ping OK (%s) -> %s', self.name, response.status_code)

# ################################################################################################################################
# ################################################################################################################################
