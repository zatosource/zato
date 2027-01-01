# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from logging import getLogger

# SQLAlchemy
from sqlalchemy import and_, delete, exists, insert, update

# Zato
from zato.common.api import Event_Permission, GENERIC, NotGiven, On_Prem_Gateway
from zato.common.odb.model import GenericConn as ModelGenericConn, GenericObject as ModelGenericObject
from zato.common.odb.query import query_wrapper
from zato.common.typing_ import cast_
from zato.common.util.api import utcnow
from zato.common.util.sql import get_dict_with_opaque

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm import Session as SASession
    from zato.common.typing_ import any_, dictlist, intnone, strdict, strintnone, strnone

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger('zato')

# ################################################################################################################################
# ################################################################################################################################

_generic_attr_name = GENERIC.ATTR_NAME
ModelGenericObjectTable:'any_' = ModelGenericObject.__table__

# ################################################################################################################################
# ################################################################################################################################

class GenericObjectWrapper:
    """ Wraps access to generic objects.
    """
    type_:'strnone' = None
    subtype:'strnone' = None
    model_class:'type_[ModelGenericObject]' = ModelGenericObject # type: ignore

    def __init__(self, session:'SASession') -> 'None':
        self.session = session

# ################################################################################################################################

    def build_list_item_from_sql_row(self, row:'strdict') -> 'strdict':
        return row

# ################################################################################################################################

    def _build_get_where_query(self, name:'str') -> 'any_':
        return and_(
            self.model_class.name==name,
            self.model_class.type_==self.type_,
        )

# ################################################################################################################################

    def get(self, name:'str', type_:'strnone'=None) -> 'any_':

        # Local variables
        type_ = type_ or self.type_

        item = self.session.query(self.model_class).\
            filter(self.model_class.name==name).\
            filter(self.model_class.type_==type_).\
            first() # type: ignore

        return cast_('any_', get_dict_with_opaque(item) if item else None)

# ################################################################################################################################

    def get_list(self, type_:'strnone'=None, subtype:'strnone'=None, *, parent_object_id:'intnone'=None) -> 'dictlist':

        # Local variables
        type_ = type_ or self.type_
        subtype = subtype or self.subtype

        # Our response to produce
        out:'dictlist' = []

        items = self.session.query(self.model_class).filter(self.model_class.type_==type_) # type: ignore

        if subtype:
            items = items.filter(self.model_class.subtype==subtype)

        if parent_object_id:
            items = items.filter(self.model_class.parent_object_id==parent_object_id)

        items = items.order_by(self.model_class.name)
        items = items.all()

        for item in items:
            item:'strdict' = get_dict_with_opaque(item) # type: ignore
            item = self.build_list_item_from_sql_row(item)
            out.append(item)

        return out

# ################################################################################################################################

    def exists(self, name:'str') -> 'bool':
        """ Returns a boolean flag indicating whether the input name is already stored in the ODB. False otherwise.
        """
        where_query = self._build_get_where_query(name)
        exists_query = exists().where(where_query)

        return cast_('bool', self.session.query(exists_query).\
            scalar())

# ################################################################################################################################

    def create_many(
        self,
        item_list:'dictlist',
        type_:'strnone'=None,
        subtype:'strnone'=None,
        *,
        parent_object_id:'intnone'=None,
    ) -> 'any_':

        # Local variables
        type_ = type_ or self.type_
        subtype = subtype or self.subtype
        now = utcnow()

        # Preprocess each item we have on input
        for item in item_list:
            item['type_'] = type_
            item['subtype'] = subtype
            item['parent_object_id'] = parent_object_id
            item['creation_time'] = now
            item['last_modified'] = now

        result = insert(self.model_class).values(item_list)
        return result

# ################################################################################################################################

    def create(
        self,
        name:'str',
        opaque:'str',
        type_:'strnone'=None,
        subtype:'strnone'=None,
        *,
        parent_object_id:'intnone'=None
    ) -> 'any_':
        """ Creates a row based on the input data.
        """

        item = {
            'name': name,
            _generic_attr_name: opaque,
        }

        result = self.create_many([item], type_, subtype, parent_object_id=parent_object_id)
        return result

# ################################################################################################################################

    def update(self, name:'str', opaque:'any_'=NotGiven, type_:'strnone'=None, *, id:'int'=False) -> 'any_':
        """ Updates an already existing object.
        """

        # Local variables
        type_ = type_ or self.type_

        # Name will be always updated ..
        values = {
            'name': name
        }

        # .. whereas opaque attributes are optional ..
        if opaque is not NotGiven:
            values[_generic_attr_name] = opaque

        # .. build a basic filter for the query ..
        and_filter:'any_' = (
            ModelGenericObjectTable.c.type_==type_,
        )

        # .. if we have an ID on input, we update by its value ..
        # .. which will let us do a rename  ..
        if id:
            and_filter = and_filter + (ModelGenericObjectTable.c.id==id,)

        # .. otherwise, match by name ..
        else:
            and_filter = and_filter + (ModelGenericObjectTable.c.name==name,)

        # .. turn the tuple of parameters into an actual filter ..
        and_filter = and_(*and_filter)

        # .. build a query that will update the object ..
        query = update(ModelGenericObjectTable).\
            values(values).\
            where(and_filter)

        # .. and return it to our caller.
        return query

# ################################################################################################################################

    def delete_by_id(self, id:'int') -> 'any_':
        """ Deletes an existing object by its ID.
        """
        query = delete(ModelGenericObjectTable).where(ModelGenericObjectTable.c.id==id)
        return query

# ################################################################################################################################

    def delete_by_parent_object_id(self, parent_object_id:'int') -> 'any_':
        """ Deletes objects by their parent object's ID.
        """
        query = delete(ModelGenericObjectTable).where(ModelGenericObjectTable.c.parent_object_id==parent_object_id)
        return query

# ################################################################################################################################

    def delete_by_name(self, name:'str', *, parent_object_id:'strintnone'=None) -> 'any_':
        """ Deletes an existing object by its and and, potentially, other attributes.
        """

        # This is always used ..
        criteria = [ModelGenericObjectTable.c.name==name]

        # .. this is optional ..
        if parent_object_id:
            if parent_object_id:
                criteria.append(ModelGenericObjectTable.c.parent_object_id==parent_object_id)

        # .. regardless of what we had, build an 'and' operator of it ..
        criteria = and_(*criteria)

        # .. build a query object now ..
        query = delete(ModelGenericObjectTable).where(criteria)

        # .. and return it to our caller.
        return query

# ################################################################################################################################

    def store(self, name:'str', opaque:'str') -> 'None':
        """ Inserts new data or updates an already existing row matching the input.
        """
        already_exists = self.exists(name)
        query = self.update(name, opaque) if already_exists else self.create(name, opaque)

        self.session.execute(query)
        self.session.commit()

# ################################################################################################################################
# ################################################################################################################################

class OnPremGatewayWrapper(GenericObjectWrapper):
    """ Wraps access to on-prem gateways. Everything but the name lives in the opaque
    attributes, which is why each row needs turning into the shape the callers expect.
    """
    type_ = On_Prem_Gateway.Type.On_Prem_Gateway

    def build_list_item_from_sql_row(self, row:'strdict') -> 'strdict':

        out:'strdict' = {}

        out['id'] = row['id']
        out['name'] = row['name']

        # An older row may predate either attribute, so a gateway with neither reads back
        # as one that is switched off and has nothing to reach
        out['is_active'] = row.get('is_active', False)
        out['hosts'] = row.get('hosts', [])
        out['is_key_reset_required'] = row.get('is_key_reset_required', On_Prem_Gateway.Default.Is_Key_Reset_Required)

        return out

# ################################################################################################################################
# ################################################################################################################################

class EventPermissionWrapper(GenericObjectWrapper):
    """ Wraps access to event permissions. The name of a row is the pattern of the permission.
    """
    type_ = Event_Permission.Type

# ################################################################################################################################
# ################################################################################################################################

class GroupsWrapper(GenericObjectWrapper):

    def build_list_item_from_sql_row(self, row: 'strdict') -> 'strdict':

        out:'strdict' = {}

        out['name'] = row['name']
        out['type'] = row['subtype']
        out['id'] = row['id']
        out['group_id'] = row['parent_object_id']

        # A group may reference a quota tier through its opaque attributes
        if quota_tier := row.get('quota_tier'):
            out['quota_tier'] = quota_tier

        return out

# ################################################################################################################################
# ################################################################################################################################

@query_wrapper
def connection_list(session:'SASession', type_:'strnone'=None, needs_columns:'bool'=False) -> 'any_':
    """ A list of generic connections by their type.
    """
    q = session.query(ModelGenericConn)

    if type_:
        q = q.filter(ModelGenericConn.type_==type_)

    q = q.order_by(ModelGenericConn.name)

    return q

# ################################################################################################################################
# ################################################################################################################################
