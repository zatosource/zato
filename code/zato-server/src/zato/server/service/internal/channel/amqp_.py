# -*- coding: utf-8 -*-

"""
Copyright (C) 2023, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import closing
from traceback import format_exc

# Zato
from zato.common.api import AMQP, query_parameters
from zato.common.broker_message import CHANNEL
from zato.common.exception import BadRequest, ServiceMissingException
from zato.common.json_internal import dumps
from zato.common.odb.model import ChannelAMQP, Service
from zato.common.odb.query import channel_amqp_list
from zato.server.service import Int
from zato.server.service.internal import AdminService

# ################################################################################################################################

# The acknowledgment modes that a consumer of a channel supports
_ack_mode_ids = tuple(item.id for item in AMQP.ACK_MODE())

def validate_ack_mode(cid:'str', ack_mode:'str') -> 'None':
    """ Refuses an acknowledgment mode that no consumer of a channel could be created with.
    """
    if ack_mode not in _ack_mode_ids:
        raise BadRequest(cid, f'AMQP ack mode `{ack_mode}` is not one of {_ack_mode_ids}')

# ################################################################################################################################

class GetList(AdminService):
    """ Returns a list of AMQP channels.
    """
    name = 'zato.channel.amqp.get-list'
    _filter_by = ChannelAMQP.name,

    input = '-subtype', *query_parameters
    output = 'id', 'name', 'address', 'username', 'is_active', 'queue', 'consumer_tag_prefix', \
        'service_name', 'pool_size', 'ack_mode', 'prefetch_count', '-data_format'

    def get_data(self, session):

        # Without a subtype on input, channels of all the subtypes are returned
        subtype = self.request.input.subtype or None

        return self._search(channel_amqp_list, session, subtype, False)

    def handle(self):
        with closing(self.odb.session()) as session:
            data = self.strip_listing_secrets(self.get_data(session))
            self.response.payload[:] = data

# ################################################################################################################################

class Create(AdminService):
    """ Creates a new AMQP channel.
    """
    changes_config = True
    name = 'zato.channel.amqp.create'

    input = 'name', 'is_active', 'address', 'username', 'password', 'queue', 'consumer_tag_prefix', \
        'service', 'pool_size', 'ack_mode', 'prefetch_count', '-data_format', '-subtype'
    output = 'id', 'name'

    def handle(self):
        with closing(self.odb.session()) as session:

            input = self.request.input
            validate_ack_mode(self.cid, input.ack_mode)

            input.pool_size = int(input.pool_size)
            input.prefetch_count = int(input.prefetch_count)

            input.frame_max = 131072
            input.heartbeat = 30

            # Let's see if we already have a channel of that name before committing
            # any stuff into the database.
            existing_one = session.query(ChannelAMQP.id).\
                filter(ChannelAMQP.name==input.name).\
                first()

            if existing_one:
                raise Exception('An AMQP channel `{}` already exists'.format(input.name))

            # Is the service's name correct?
            service = session.query(Service).\
                filter(Service.name==input.service).\
                first()

            if not service:
                msg = 'Service `{}` does not exist'.format(input.service)
                raise ServiceMissingException(self.cid, msg)

            try:
                item = ChannelAMQP()
                item.name = input.name
                item.is_active = input.is_active
                item.address = input.address # type: ignore
                item.username = input.username # type: ignore
                item.password = self.encrypt_input_secret(input.password)
                item.queue = input.queue # type: ignore
                item.consumer_tag_prefix = input.consumer_tag_prefix
                item.service = service
                item.pool_size = input.pool_size
                item.ack_mode = input.ack_mode
                item.prefetch_count = input.prefetch_count
                item.data_format = input.data_format
                item.frame_max = input.frame_max # type: ignore
                item.heartbeat = input.heartbeat # type: ignore

                # The subtype, e.g. Azure Service Bus, is kept in the opaque attributes
                if input.subtype:
                    item.opaque1 = dumps({'subtype': input.subtype})

                session.add(item)
                session.commit()

                input.action = CHANNEL.AMQP_CREATE.value
                input.id = item.id
                input.service_name = service.name
                self.config_dispatcher.publish(input)

                self.response.payload.id = item.id
                self.response.payload.name = item.name

            except Exception:
                self.logger.error('Could not create an AMQP channel, e:`%s`', format_exc())
                session.rollback()

                raise

# ################################################################################################################################

class Edit(AdminService):
    """ Updates an AMQP channel.
    """
    changes_config = True
    name = 'zato.channel.amqp.edit'

    input = Int('id'), 'name', 'is_active', 'address', 'username', '-password', 'queue', \
        'consumer_tag_prefix', 'service', 'pool_size', 'ack_mode', 'prefetch_count', '-data_format', '-subtype'
    output = 'id', 'name'

    def handle(self):

        input = self.request.input
        validate_ack_mode(self.cid, input.ack_mode)

        input.pool_size = int(input.pool_size)
        input.prefetch_count = int(input.prefetch_count)

        with closing(self.odb.session()) as session:
            # Let's see if we already have an account of that name before committing
            # any stuff into the database.
            existing_one = session.query(ChannelAMQP.id).\
                filter(ChannelAMQP.name==input.name).\
                filter(ChannelAMQP.id!=input.id).\
                first()

            if existing_one:
                raise Exception('An AMQP channel `{}` already exists'.format(input.name))

            # Is the service's name correct?
            service = session.query(Service).\
                filter(Service.name==input.service).\
                first()

            if not service:
                msg = 'Service [{0}] does not exist'.format(input.service)
                raise Exception(msg)

            try:
                item = session.query(ChannelAMQP).filter_by(id=input.id).one()
                old_name = item.name
                item.name = input.name
                item.is_active = input.is_active
                item.address = input.address
                item.username = input.username
                item.queue = input.queue
                item.consumer_tag_prefix = input.consumer_tag_prefix
                item.service = service
                item.pool_size = input.pool_size
                item.ack_mode = input.ack_mode
                item.prefetch_count = input.prefetch_count
                item.data_format = input.data_format

                # A password on input replaces the stored one, a blank field keeps it
                if input.password:
                    item.password = self.encrypt_input_secret(input.password)

                # The subtype, e.g. Azure Service Bus, is kept in the opaque attributes
                if input.subtype:
                    item.opaque1 = dumps({'subtype': input.subtype})

                session.add(item)
                session.commit()

                # The runtime reconnects with the stored password, whichever way it got there
                input.password = item.password

                input.action = CHANNEL.AMQP_EDIT.value
                input.id = item.id
                input.old_name = old_name
                input.service_name = service.name
                self.config_dispatcher.publish(input)

                self.response.payload.id = item.id
                self.response.payload.name = item.name

            except Exception:
                self.logger.error('AMQP channel could not be updated, e:`%s`', format_exc())
                session.rollback()

                raise

# ################################################################################################################################

class Delete(AdminService):
    """ Deletes an AMQP channel.
    """
    changes_config = True
    name = 'zato.channel.amqp.delete'

    input = Int('id'),

    def handle(self):
        with closing(self.odb.session()) as session:
            try:
                item = session.query(ChannelAMQP).\
                    filter(ChannelAMQP.id==self.request.input.id).\
                    one()

                item_id = item.id

                session.delete(item)
                session.commit()

                self.config_dispatcher.publish({
                    'action': CHANNEL.AMQP_DELETE.value,
                    'name': item.name,
                    'id':item_id,
                })

            except Exception:
                session.rollback()
                self.logger.error('Could not delete the AMQP channel, e:`%s`', format_exc())

                raise

# ################################################################################################################################
