# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import closing

# Zato
from zato.common.api import AMQP_Subtype_Azure_Service_Bus, Groups, On_Prem_Gateway, Quota_Tiers, Wrapper_Type
from zato.common.odb.model import ChannelAMQP, GenericConn, GenericObject, IMAP, Job, OutgoingAMQP, OutgoingOdoo, \
    PubSubPermission, PubSubSubscription, PubSubTopic, SecurityBase, SMTP, SQLConnectionPool
from zato.common.odb.query import http_soap_list, service_list
from zato.common.util.api import as_bool
from zato.common.util.sql import elems_with_opaque
from zato.server.service.internal import AdminService

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, dictlist, strnone

    any_ = any_
    dictlist = dictlist

# ################################################################################################################################
# ################################################################################################################################

# Prefixes of the objects that the platform creates for its own use
_internal_prefixes = ('zato', 'pub.zato')

# Tables whose rows are all of one object type, each with a name column
_single_type_models = {
    'outconn-sql':   SQLConnectionPool,
    'outconn-odoo':  OutgoingOdoo,
    'email-smtp':    SMTP,
    'email-imap':    IMAP,
    'pubsub-topic':  PubSubTopic,
    'scheduler-job': Job,
}

# Kinds of generic objects, mapped to the object types they are returned as
_generic_object_types = {
    Quota_Tiers.Type.Quota_Tier:          'quota-tier',
    On_Prem_Gateway.Type.On_Prem_Gateway: 'on-prem-gateway',
}

# ################################################################################################################################
# ################################################################################################################################

class GetList(AdminService):
    """ Returns the names of all the objects that have their own listing in Dashboard.
    """
    name = 'zato.object-names.get-list'
    output = 'object_type', 'name', 'query'

# ################################################################################################################################

    def _add(self, out:'dictlist', object_type:'str', name:'str', query:'strnone'=None) -> 'None':
        """ Adds one object, its listing being filtered by its name unless another query is given.
        """
        if query is None:
            query = name

        item = {'object_type': object_type, 'name': name, 'query': query}
        out.append(item)

# ################################################################################################################################

    def _is_visible(self, name:'str', return_internal:'bool') -> 'bool':

        if return_internal:
            out = True
        else:
            out = not name.startswith(_internal_prefixes)

        return out

# ################################################################################################################################

    def _add_services(self, session:'any_', out:'dictlist', return_internal:'bool') -> 'None':

        for service in service_list(session, return_internal, None, False):

            # A service is listed only if it is currently deployed
            deployment_info = self.server.service_store.get_deployment_info(service.impl_name)

            if deployment_info.get('fs_location'):
                self._add(out, 'service', service.name)

# ################################################################################################################################

    def _add_http_soap(self, session:'any_', out:'dictlist', return_internal:'bool') -> 'None':

        rows = http_soap_list(session, None, None, return_internal, None, False)

        for item in elems_with_opaque(rows):

            # Wrappers are connections of a vendor, listed on the vendor's page only
            if item.get('is_wrapper'):
                if item['wrapper_type'] == Wrapper_Type.Keysight_Vision:
                    name = item['name'].removeprefix(f'{Wrapper_Type.Keysight_Vision}.')
                    self._add(out, 'keysight-vision', name)
                continue

            connection = item['connection']
            transport = item['transport']
            object_type = f'{connection}-{transport}'

            self._add(out, object_type, item['name'])

# ################################################################################################################################

    def _add_amqp(self, session:'any_', out:'dictlist', model:'any_', prefix:'str') -> 'None':

        rows = session.query(model.name, model.opaque1).order_by(model.name).all()

        for item in elems_with_opaque(rows):

            if item.get('subtype') == AMQP_Subtype_Azure_Service_Bus:
                object_type = f'{prefix}-azure-service-bus'
            else:
                object_type = f'{prefix}-amqp'

            self._add(out, object_type, item['name'])

# ################################################################################################################################

    def _add_single_type_objects(self, session:'any_', out:'dictlist', return_internal:'bool') -> 'None':

        for object_type, model in _single_type_models.items():
            for row in session.query(model.name).order_by(model.name):
                if self._is_visible(row.name, return_internal):
                    self._add(out, object_type, row.name)

# ################################################################################################################################

    def _add_generic_connections(self, session:'any_', out:'dictlist', return_internal:'bool') -> 'None':

        # The type of a generic connection is its object type
        for row in session.query(GenericConn.type_, GenericConn.name).order_by(GenericConn.name):
            if self._is_visible(row.name, return_internal):
                self._add(out, row.type_, row.name)

# ################################################################################################################################

    def _add_security(self, session:'any_', out:'dictlist', return_internal:'bool') -> 'None':

        for row in session.query(SecurityBase.sec_type, SecurityBase.name).order_by(SecurityBase.name):
            if self._is_visible(row.name, return_internal):
                object_type = f'security-{row.sec_type}'
                self._add(out, object_type, row.name)

# ################################################################################################################################

    def _add_generic_objects(self, session:'any_', out:'dictlist') -> 'None':

        query = session.query(GenericObject.type_, GenericObject.subtype, GenericObject.name).\
            order_by(GenericObject.name)

        for row in query:

            # Of all the groups, only the groups of API clients have a listing
            if row.type_ == Groups.Type.Group_Parent:
                if row.subtype == Groups.Type.API_Clients:
                    self._add(out, 'group', row.name)

            elif object_type := _generic_object_types.get(row.type_):
                self._add(out, object_type, row.name)

# ################################################################################################################################

    def _add_pubsub(self, session:'any_', out:'dictlist') -> 'None':

        # Permissions have no names of their own, they are found by the names of their security definitions ..
        permissions = session.query(SecurityBase.name).\
            join(PubSubPermission, PubSubPermission.sec_base_id == SecurityBase.id).\
            distinct().\
            order_by(SecurityBase.name)

        for row in permissions:
            self._add(out, 'pubsub-permission', row.name)

        # .. and so are subscriptions, whose listing is searched by subscription keys.
        subscriptions = session.query(SecurityBase.name, PubSubSubscription.sub_key).\
            join(PubSubSubscription, PubSubSubscription.sec_base_id == SecurityBase.id).\
            order_by(SecurityBase.name)

        for row in subscriptions:
            self._add(out, 'pubsub-subscription', row.name, row.sub_key)

# ################################################################################################################################

    def handle(self) -> 'None':

        return_internal = as_bool(self.server.fs_server_config.misc.return_internal_objects)
        out:'dictlist' = []

        with closing(self.odb.session()) as session:
            self._add_services(session, out, return_internal)
            self._add_http_soap(session, out, return_internal)
            self._add_amqp(session, out, ChannelAMQP, 'channel')
            self._add_amqp(session, out, OutgoingAMQP, 'outconn')
            self._add_single_type_objects(session, out, return_internal)
            self._add_generic_connections(session, out, return_internal)
            self._add_security(session, out, return_internal)
            self._add_generic_objects(session, out)
            self._add_pubsub(session, out)

        self.response.payload[:] = out

# ################################################################################################################################
# ################################################################################################################################
