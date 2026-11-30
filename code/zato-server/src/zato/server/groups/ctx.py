# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from hashlib import sha256
from hmac import new as hmac_new
from logging import getLogger

# gevent
from gevent.lock import RLock

# Zato
from zato.common.api import Groups, Sec_Def_Type
from zato.common.crypto.api import CryptoManager, is_string_equal
from zato.common.groups import Member
from zato.common.typing_ import cast_
from zato.server.connection.mcp.common import printable
from zato.server.groups.ctx_bearer import BearerTokenCtx

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import anydict, boolnone, dict_, intanydict, intlist, intnone, intset, list_, strlist, strnone
    from zato.server.base.parallel import ParallelServer
    from zato.server.connection.http_soap.url_data import URLData

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# How many bytes of key material each context object derives its API key index keys with
_index_key_size = 32

# What the operator is told when two definitions in one channel's groups claim the same credential
_apikey_conflict = 'API key already belongs to another definition; existing=%s; given=%s'
_username_conflict = 'Username already belongs to another definition; username=%s; existing=%s; given=%s'

# ################################################################################################################################
# ################################################################################################################################

class _BasicAuthSecDef:
    security_id: 'int'
    username: 'str'
    password: 'str'

# ################################################################################################################################
# ################################################################################################################################

class _APIKeySecDef:
    security_id: 'int'
    header: 'str'
    header_value: 'str'

    # What apikey_credentials stores this definition under
    index_key: 'str'

# ################################################################################################################################
# ################################################################################################################################

class SecurityGroupsCtx(BearerTokenCtx):
    """ An instance of this class is attached to each channel using security groups.
    """
    # ID of a channel this ctx object is attached to
    channel_id: 'int'

    # IDs of all the security groups attached to this channel
    security_groups: 'intset'

    # Maps group IDs to security IDs
    group_to_sec_map: 'intanydict'

    # Maps usernames to _BasicAuthSecDef objects
    basic_auth_credentials: 'dict_[str, _BasicAuthSecDef]'

    # Maps index keys, as built by _apikey_index_key, to _APIKeySecDef objects
    apikey_credentials: 'dict_[str, _APIKeySecDef]'

    # The request context key of the one header that all API key definitions of this channel use,
    # e.g. HTTP_X_API_KEY. It is None until the first API key definition is added.
    apikey_header: 'strnone'

    def __init__(self, server:'ParallelServer') -> 'None':

        self.server = server

        self.group_to_sec_map = {}
        self.security_groups = set()

        self.basic_auth_credentials = {}
        self.apikey_credentials = {}
        self.apikey_header = None

        self.bearer_token_credentials = {}
        self._bearer_token_verifier = None

        # Each context object indexes its API keys under keys of its own, built on first use
        # and never stored anywhere, so that what the dictionary contains is not the keys themselves.
        self._index_key = CryptoManager.generate_bytes(_index_key_size)

        self._lock = RLock()

# ################################################################################################################################

    def _apikey_index_key(self, header_value:'str') -> 'str':
        """ Returns what apikey_credentials stores the given API key under.
        """
        out = hmac_new(self._index_key, header_value.encode('utf8'), sha256).hexdigest()

        return out

# ################################################################################################################################

    def check_security_basic_auth(self, cid:'str', channel_name:'str', username:'str', password:'str') -> 'intnone':

        if sec_info := self.basic_auth_credentials.get(username):
            if is_string_equal(password, sec_info.password):
                return sec_info.security_id
            else:
                # The username renders as one line of printable text
                logger.info(f'Invalid password; username={printable(username)}; channel={channel_name}; cid={cid}')
        else:
            # The username renders as one line of printable text
            logger.info(f'Username not found; username={printable(username)}; channel={channel_name}; cid={cid}')

# ################################################################################################################################

    def _get_basic_auth_by_security_id(self, security_id:'int') -> '_BasicAuthSecDef | None':

        for value in self.basic_auth_credentials.values():
            if value.security_id == security_id:
                return value

# ################################################################################################################################

    def _get_apikey_by_security_id(self, security_id:'int') -> '_APIKeySecDef | None':

        for value in self.apikey_credentials.values():
            if value.security_id == security_id:
                return value

# ################################################################################################################################

    def _has_security_id(self, security_id:'int') -> 'bool':
        """ Returns True if input security_id is among any groups that we handle. Returns False otherwise.
        """
        for sec_def_ids in self.group_to_sec_map.values():
            if security_id in sec_def_ids:
                return True

        # If we are here, it means that do not have that security ID
        return False

# ################################################################################################################################

    def has_security_id(self, security_id:'int') -> 'bool':
        """ Public membership check - True if the definition belongs to any of this channel's groups,
        no matter whether it is a Basic Auth, API key or Bearer token one. Used by callers whose
        credentials were already verified elsewhere, e.g. the API portal's visibility checks.
        """
        out = self._has_security_id(security_id)

        return out

# ################################################################################################################################

    def _after_auth_created(
        self,
        group_id:'int',
        security_id:'int',
    ) -> 'None':

        # Store information that we are aware of this group ..
        self.security_groups.add(group_id)

        # .. map the group ID to a list of security definitions that are related to it, ..
        # .. note that a single group may point to multiple security IDs ..
        sec_def_id_list = self.group_to_sec_map.setdefault(group_id, set())
        sec_def_id_list.add(security_id)

# ################################################################################################################################

    def _after_auth_deleted(self, security_id:'int') -> 'None':

        for sec_def_ids in self.group_to_sec_map.values():
            if security_id in sec_def_ids:
                sec_def_ids.remove(security_id)

# ################################################################################################################################

    def _create_basic_auth(
        self,
        security_id:'int',
        username:'str',
        password:'str'
    ) -> 'bool':

        # One username identifies one definition, so a definition claiming a username that another
        # one in this channel's groups already has is left out rather than taking it over ..
        if existing := self.basic_auth_credentials.get(username):
            if existing.security_id != security_id:
                logger.error(_username_conflict, username, existing.security_id, security_id)
                return False

        # .. build a business object containing all the data needed in runtime ..
        item = _BasicAuthSecDef()
        item.security_id = security_id
        item.username = username
        item.password = password

        # .. add the business object to our container ..
        self.basic_auth_credentials[username] = item

        # .. and confirm to our caller that the member was added.
        return True

# ################################################################################################################################

    def _create_apikey(
        self,
        security_id:'int',
        header:'str',
        header_value:'str',
    ) -> 'bool':

        # All API key definitions of one channel must use the same header, ..
        # .. so reject this member if its header differs from the one already in use ..
        if self.apikey_header is not None:
            if header != self.apikey_header:
                logger.error(f'API key header conflict; expected={self.apikey_header}; given={header}; ' + \
                    f'security_id={security_id}')
                return False

        # .. one API key identifies one definition, so a definition whose key another one in this
        # .. channel's groups already has is left out rather than taking it over ..
        index_key = self._apikey_index_key(header_value)

        if existing := self.apikey_credentials.get(index_key):
            if existing.security_id != security_id:
                logger.error(_apikey_conflict, existing.security_id, security_id)
                return False

        # .. this may be the first API key definition, in which case its header becomes the channel-wide one ..
        if self.apikey_header is None:
            self.apikey_header = header

        # .. build a business object containing all the data needed in runtime ..
        item = _APIKeySecDef()
        item.security_id = security_id
        item.header = header
        item.header_value = header_value
        item.index_key = index_key

        # .. add the business object to our container ..
        self.apikey_credentials[item.index_key] = item

        # .. and confirm to our caller that the member was added.
        return True

# ################################################################################################################################

    def set_basic_auth(self, security_id:'int', username:'str', password:'str') -> 'None':

        if self._delete_basic_auth(security_id):
            _ = self._create_basic_auth(security_id, username, password)

# ################################################################################################################################

    def edit_apikey(self, security_id:'int', header_value:'str') -> 'None':

        # Continue only if we recognize such an API key definition ..
        if sec_info := self._get_apikey_by_security_id(security_id):

            # .. keep the header so the new value is stored under the same one ..
            header = sec_info.header

            # .. and replace the definition with the new value.
            if self._delete_apikey(security_id):
                _ = self._create_apikey(security_id, header, header_value)

# ################################################################################################################################

    def _delete_basic_auth(self, security_id:'int') -> 'boolnone':

        # Continue only if we recognize such a Basic Auth definition ..
        if sec_info := self._get_basic_auth_by_security_id(security_id):

            # .. delete the definition itself ..
            _ = self.basic_auth_credentials.pop(sec_info.username, None)

            # .. remove it from maps too ..
            self._after_auth_deleted(security_id)

            # .. and indicate to our caller that we are done.
            return True

# ################################################################################################################################

    def _delete_apikey(self, security_id:'int') -> 'boolnone':

        # Continue only if we recognize such an API key definition ..
        if sec_info := self._get_apikey_by_security_id(security_id):

            # .. delete the definition itself ..
            _ = self.apikey_credentials.pop(sec_info.index_key, None)

            # .. remove it from maps too ..
            self._after_auth_deleted(security_id)

            # .. if that was the last API key definition, there is no channel-wide header anymore ..
            if not self.apikey_credentials:
                self.apikey_header = None

            # .. and indicate to our caller that we are done.
            return True

# ################################################################################################################################

    def delete_basic_auth(self, security_id:'int') -> 'None':
        _ = self._delete_basic_auth(security_id)

# ################################################################################################################################

    def delete_apikey(self, security_id:'int') -> 'None':
        _ = self._delete_apikey(security_id)

# ################################################################################################################################

    def check_security_apikey(self, cid:'str', channel_name:'str', header_value:'str') -> 'intnone':

        # Our response to produce
        out = None

        # The container is keyed by what _apikey_index_key builds out of each stored key, so the
        # incoming one is turned into the same shape and looked up, whatever the number of members.
        index_key = self._apikey_index_key(header_value)

        if sec_info := self.apikey_credentials.get(index_key):
            out = sec_info.security_id
        else:
            logger.info(f'Invalid API key; channel={channel_name}; cid={cid}')

        return out

# ################################################################################################################################

    def _on_basic_auth_created(
        self,
        group_id:'int',
        security_id:'int',
        username:'str',
        password:'str'
    ) -> 'None':

        # Create the base object ..
        if self._create_basic_auth(security_id, username, password):

            # .. and populate common containers.
            self._after_auth_created(group_id, security_id)

# ################################################################################################################################

    def on_basic_auth_created(
        self,
        group_id:'int',
        security_id:'int',
        username:'str',
        password:'str'
    ) -> 'None':

        with self._lock:
            self._on_basic_auth_created(group_id, security_id, username, password)

# ################################################################################################################################

    def set_current_basic_auth(self, security_id:'int', current_username:'str', password:'str') -> 'None':
        with self._lock:
            self.set_basic_auth(security_id, current_username, password)

# ################################################################################################################################

    def _on_basic_auth_deleted(self, security_id:'int') -> 'None':
        self.delete_basic_auth(security_id)

# ################################################################################################################################

    def on_basic_auth_deleted(self, security_id:'int') -> 'None':
        with self._lock:
            self.delete_basic_auth(security_id)

# ################################################################################################################################

    def _on_apikey_created(
        self,
        group_id:'int',
        security_id:'int',
        header:'str',
        header_value:'str',
    ) -> 'None':

        # Create the base object ..
        if self._create_apikey(security_id, header, header_value):

            # .. and populate common containers.
            self._after_auth_created(group_id, security_id)

# ################################################################################################################################

    def on_apikey_created(
        self,
        group_id:'int',
        security_id:'int',
        header:'str',
        header_value:'str',
    ) -> 'None':

        with self._lock:
            self._on_apikey_created(group_id, security_id, header, header_value)

# ################################################################################################################################

    def set_current_apikey(self, security_id:'int', header_value:'str') -> 'None':
        with self._lock:
            self.edit_apikey(security_id, header_value)

# ################################################################################################################################

    def set_current_apikey_header(self, security_id:'int', header:'str') -> 'None':
        with self._lock:

            # Continue only if we recognize such an API key definition ..
            if sec_info := self._get_apikey_by_security_id(security_id):

                # .. keep the current value so it can be stored under the possibly new header ..
                header_value = sec_info.header_value

                # .. and replace the definition, which re-applies the one-header-per-channel rule.
                if self._delete_apikey(security_id):
                    _ = self._create_apikey(security_id, header, header_value)

# ################################################################################################################################

    def _on_apikey_deleted(self, security_id:'int') -> 'None':
        _ = self._delete_apikey(security_id)

# ################################################################################################################################

    def on_apikey_deleted(self, security_id:'int') -> 'None':
        with self._lock:
            _ = self._delete_apikey(security_id)

# ################################################################################################################################

    def on_group_deleted(self, group_id:'int') -> 'None':

        # A list of all the Basic Auth usernames we are going to delete
        basic_auth_list:'strlist' = []

        # A list of all the API key index keys we are going to delete
        apikey_list:'strlist' = []

        # A list of all the bearer token security IDs we are going to delete
        bearer_token_list:'intlist' = []

        with self._lock:

            # Continue only if this group has been previously assigned to our context object ..
            if group_id not in self.security_groups:
                return

            # If we are here, it means that we really have a group to delete

            # Find all security IDs related to this group
            sec_id_list = self.group_to_sec_map.pop(group_id, [])

            # .. turn security IDs into their names (Basic Auth) ..
            for username, item in self.basic_auth_credentials.items():
                if item.security_id in sec_id_list:
                    basic_auth_list.append(username)

            # .. turn security IDs into their index keys (API keys) ..
            for index_key, item in self.apikey_credentials.items():
                if item.security_id in sec_id_list:
                    apikey_list.append(index_key)

            # .. collect bearer token definitions belonging to this group ..
            for security_id in self.bearer_token_credentials:
                if security_id in sec_id_list:
                    bearer_token_list.append(security_id)

            # .. remove security definitions (Basic Auth) ..
            for item in basic_auth_list:
                _ = self.basic_auth_credentials.pop(item, None)

            # .. remove security definitions (API keys) ..
            for item in apikey_list:
                _ = self.apikey_credentials.pop(item, None)

            # .. remove security definitions (bearer tokens) ..
            for security_id in bearer_token_list:
                _ = self.bearer_token_credentials.pop(security_id, None)

            # .. if no API key definitions remain, there is no channel-wide header anymore ..
            if not self.apikey_credentials:
                self.apikey_header = None

            # .. and remove the group itself.
            try:
                _ = self.security_groups.remove(group_id)
            except KeyError:
                pass

# ################################################################################################################################

    def _get_sec_def_by_id(self, security_id:'int') -> 'anydict':

        # Let's try Basic Auth definitions first ..
        if not (sec_def := self.server.config_manager.basic_auth_get_by_id(security_id)):

            # .. it may be an API key definition then ..
            if not (sec_def := self.server.config_manager.apikey_get_by_id(security_id)):

                # .. and the last possibility is a bearer token definition ..
                sec_def = self.server.config_manager.oauth_get_by_id(security_id)

        # If we do not have anything, we can only report an error
        if not sec_def:
            raise Exception(f'Security ID is neither Basic Auth, API key nor bearer token -> {security_id}')

        # .. otherwise, we can return the definition to our caller.
        else:
            return sec_def

# ################################################################################################################################

    def _has_secret(self, sec_def:'anydict') -> 'bool':
        """ Whether a Basic Auth or API key definition has the secret it authenticates with.
        """
        if not sec_def['password']:
            logger.warning('Security definition `%s` (%s) has no password, leaving it out of the group',
                sec_def['name'], sec_def['id'])
            return False

        return True

# ################################################################################################################################

    def _get_sec_def_type_by_id(self, security_id:'int') -> 'str':
        sec_def = self._get_sec_def_by_id(security_id)
        sec_def_type = sec_def['sec_type']
        return sec_def_type

# ################################################################################################################################

    def has_members(self) -> 'bool':
        return bool(self.basic_auth_credentials) or bool(self.apikey_credentials) or bool(self.bearer_token_credentials)

# ################################################################################################################################

    def _on_member_added_to_group(self, group_id:'int', security_id:'int') -> 'None':

        # Continue only if this group has been previously assigned to our context object ..
        if group_id not in self.security_groups:
            return

        sec_def = self._get_sec_def_by_id(security_id)
        sec_def_type = sec_def['sec_type']

        # .. an inactive definition authenticates no one ..
        if not sec_def['is_active']:
            return

        # If we are here, we know we have everything to populate all the runtime containers
        if sec_def_type == Sec_Def_Type.BASIC_AUTH:
            if self._has_secret(sec_def):
                self._on_basic_auth_created(group_id, security_id, sec_def['username'], sec_def['password'])
        elif sec_def_type == Sec_Def_Type.OAUTH:
            self._on_bearer_token_created(group_id, security_id, sec_def)
        else:
            if self._has_secret(sec_def):
                self._on_apikey_created(group_id, security_id, sec_def['header'], sec_def['password'])

# ################################################################################################################################

    def on_member_added_to_group(self, group_id:'int', security_id:'int') -> 'None':

        with self._lock:
            self._on_member_added_to_group(group_id, security_id)

# ################################################################################################################################

    def on_security_definition_edited(self, security_id:'int', group_id_list:'intlist') -> 'None':
        """ Builds one definition anew from its current configuration in each of this channel's groups
        that contains it, which leaves out a definition that is no longer active.
        """
        with self._lock:

            # The definition is first removed from wherever it was held ..
            _ = self._delete_basic_auth(security_id)
            _ = self._delete_apikey(security_id)
            _ = self._delete_bearer_token(security_id)

            # .. and then added to each group that contains it.
            for group_id in group_id_list:
                self._on_member_added_to_group(group_id, security_id)

# ################################################################################################################################

    def _on_member_removed_from_group(self, group_id:'int', security_id:'int') -> 'None':

        # Continue only if this group has been previously assigned to our context object ..
        if group_id not in self.security_groups:
            return

        # First, remove the security ID from the input group alone, the other groups keep it, ..
        # .. and a group that is being unassigned from the channel has had its mapping removed already ..
        if group_id in self.group_to_sec_map:
            self.group_to_sec_map[group_id].discard(security_id)

        # .. now, check if the security definition belongs to other groups as well ..
        # .. and if not, delete the security definition altogether because ..
        # .. it must have been the last one group to have contained it ..
        for sec_def_ids in self.group_to_sec_map.values():
            if security_id in sec_def_ids:
                break
        else:
            # .. if we are here, it means that there was no break above ..
            # .. which means that the security ID is not in any group, ..
            # .. in which case we need to delete this definition now ..
            sec_def_type = self._get_sec_def_type_by_id(security_id)

            # .. do delete the definition from the correct container.
            if sec_def_type == Sec_Def_Type.BASIC_AUTH:
                self._on_basic_auth_deleted(security_id)
            elif sec_def_type == Sec_Def_Type.OAUTH:
                self._on_bearer_token_deleted(security_id)
            else:
                self._on_apikey_deleted(security_id)

# ################################################################################################################################

    def on_member_removed_from_group(self, group_id:'int', security_id:'int') -> 'None':

        with self._lock:
            self._on_member_removed_from_group(group_id, security_id)

# ################################################################################################################################

    def on_group_assigned_to_channel(self, group_id:'int', members:'list_[Member]', url_data:'URLData') -> 'None':

        # Register the group itself first - it may be empty at assignment time,
        # e.g. the auto-created group of a new MCP gateway, and without this registration
        # members added to it later would be ignored by on_member_added_to_group.
        self.security_groups.add(group_id)
        _ = self.group_to_sec_map.setdefault(group_id, set())

        # .. now, go through each of the members found ..
        for member in members:

            # .. and add it to a container corresponding to its security type ..
            if member.sec_type == Sec_Def_Type.BASIC_AUTH:

                # .. get the member's security definition ..
                sec_def = url_data.basic_auth_get_by_id(member.security_id)
                sec_def = cast_('anydict', sec_def)

                # .. populate the correct container, unless the definition is inactive ..
                if sec_def['is_active']:
                    if self._has_secret(sec_def):
                        self.on_basic_auth_created(group_id, sec_def['id'], sec_def['username'], sec_def['password'])

            elif member.sec_type == Sec_Def_Type.APIKEY:

                # .. get the member's security definition ..
                sec_def = url_data.apikey_get_by_id(member.security_id)
                sec_def = cast_('anydict', sec_def)

                # .. populate the correct container, unless the definition is inactive ..
                if sec_def['is_active']:
                    if self._has_secret(sec_def):
                        self.on_apikey_created(group_id, sec_def['id'], sec_def['header'], sec_def['password'])

            elif member.sec_type == Sec_Def_Type.OAUTH:

                # .. get the member's security definition ..
                sec_def = url_data.oauth_get_by_id(member.security_id)
                sec_def = cast_('anydict', sec_def)

                # .. populate the correct container, unless the definition is inactive ..
                if sec_def['is_active']:
                    self.on_bearer_token_created(group_id, sec_def['id'], sec_def)

# ################################################################################################################################

    def on_group_unassigned_from_channel(self, group_id:'int') -> 'None':

        with self._lock:

            # Pop the mapping which will also give us all the security definitions assigned to the group ..
            sec_id_list = self.group_to_sec_map.pop(group_id, [])

            # .. go through each definition ..
            for security_id in sec_id_list:

                # .. and remove it, if necessary.
                self._on_member_removed_from_group(group_id, security_id)

            # Lastly, delete the top-level container for groups.
            try:
                _ = self.security_groups.remove(group_id)
            except KeyError:
                pass

# ################################################################################################################################
# ################################################################################################################################

class SecurityGroupsCtxBuilder:

    members: 'list_[Member]'

    def __init__(self, server:'ParallelServer') -> 'None':
        self.server = server

# ################################################################################################################################

    def populate_members(self, url_data:'URLData') -> 'None':
        self.members = self.server.groups_manager.get_member_list(Groups.Type.API_Clients, url_data)

# ################################################################################################################################

    def _get_members_by_group_id(self, group_id:'int') -> 'list_[Member]':

        # Our response to produce
        out:'list_[Member]' = []

        # Go through each of the members that we are aware of ..
        for item in self.members:

            # .. check if the member belongs to our input group ..
            if item.group_id == group_id:

                # .. if yes, add it to our output ..
                out.append(item)

        # .. finally, we can return the response to our caller.
        return out

# ################################################################################################################################

    def build_ctx(self, channel_id:'int', security_groups:'intlist', url_data:'URLData') -> 'SecurityGroupsCtx':

        # Build a basic object ..
        ctx = SecurityGroupsCtx(self.server)

        # .. populate it with the core data ..
        ctx.channel_id = channel_id

        # .. add all the credentials ..
        for group_id in security_groups:

            # .. extract all the members from this group ..
            members = self._get_members_by_group_id(group_id)

            # .. add them to the channel ..
            ctx.on_group_assigned_to_channel(group_id, members, url_data)

        # .. and return the business object to our caller.
        return ctx

# ################################################################################################################################
# ################################################################################################################################
