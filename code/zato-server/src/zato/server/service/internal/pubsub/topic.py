# -*- coding: utf-8 -*-

"""
Copyright (C) 2024, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import closing
from traceback import format_exc

# Bunch
from zato.common.ext.bunch import Bunch

# Zato
from zato.common.api import PubSub, query_parameters
from zato.common.broker_message import PUBSUB
from zato.common.exception import NotFound
from zato.common.json_internal import dumps
from zato.common.odb.model import PubSubTopic
from zato.common.odb.query import pubsub_subscription_topic_names, pubsub_topic_list
from zato.common.pubsub.matcher import PatternMatcher
from zato.common.pubsub.util import validate_topic_name
from zato.common.util.sql import elems_with_opaque, parse_instance_opaque_attr, set_instance_opaque_attrs
from zato.server.service import Boolean, Int
from zato.server.service.internal import AdminService

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist

# ################################################################################################################################
# ################################################################################################################################

_min_priority     = PubSub.Message.Priority_Min
_max_priority     = PubSub.Message.Priority_Max
_default_priority = PubSub.Message.Priority_Default
_min_expiration   = 1

# ################################################################################################################################
# ################################################################################################################################

class TopicExists(Exception):
    """ Raised to the caller that creates or renames a topic to a name that another topic has already.
    """

# ################################################################################################################################
# ################################################################################################################################

class GetList(AdminService):
    """ Returns a list of pub/sub topics available.
    """
    _filter_by = PubSubTopic.name, PubSubTopic.description,

    input = query_parameters
    output = 'id', 'name', 'is_active', '-description', '-publisher_count', '-subscriber_count', \
        Boolean('-is_audit_log_active')

    def get_data(self, session:'any_') -> 'any_':
        result = self._search(pubsub_topic_list, session, None, False)
        data = []

        for item, publisher_count, subscriber_count in result:

            item_dict = item.asdict()
            item_dict['publisher_count'] = publisher_count
            item_dict['subscriber_count'] = subscriber_count

            data.append(item_dict)

        data = elems_with_opaque(data)

        return data

    def handle(self):
        with closing(self.odb.session()) as session:
            self.response.payload[:] = self.get_data(session)

# ################################################################################################################################
# ################################################################################################################################

class Create(AdminService):
    """ Creates a new pub/sub topic.
    """
    changes_config = True
    input = 'name', 'is_active', '-description', Boolean('-is_audit_log_active')
    output = 'id', 'name'

    def handle(self):
        input = self.request.input

        # The audit log is enabled unless it was turned off explicitly
        input.is_audit_log_active = input.get('is_audit_log_active', True)

        # Validate topic name
        validate_topic_name(input.name)

        with closing(self.odb.session()) as session:
            try:

                # Let's see if we already have a definition of that name before committing
                # any stuff into the database.
                existing_one = session.query(PubSubTopic).\
                    filter(PubSubTopic.name==input.name).first()

                if existing_one:
                    raise TopicExists('Pub/sub topic `{}` already exists'.format(input.name))

                topic = PubSubTopic()
                topic.name = input.name
                topic.is_active = input.is_active
                topic.description = input.description

                set_instance_opaque_attrs(topic, input)

                session.add(topic)
                session.commit()

            # A name that another topic has already is the caller's error ..
            except TopicExists:
                session.rollback()
                raise

            # .. whereas anything else is a fault of the operation.
            except Exception:
                self.logger.error('Could not create a pub/sub topic, e:`%s`', format_exc())
                session.rollback()

                raise
            else:

                # The server is notified about every new topic so it can register its audit log state.
                pubsub_msg = Bunch()
                pubsub_msg.cid = self.cid
                pubsub_msg.action = PUBSUB.TOPIC_CREATE.value
                pubsub_msg.topic_name = input.name
                pubsub_msg.is_audit_log_active = input.is_audit_log_active
                pubsub_msg.is_audit_export_payload_active = input.get('is_audit_export_payload_active', False)

                self.config_dispatcher.publish(pubsub_msg)

                self.response.payload.id = topic.id
                self.response.payload.name = topic.name

# ################################################################################################################################
# ################################################################################################################################

class Edit(AdminService):
    """ Updates a pub/sub topic.
    """
    changes_config = True
    input = 'name', 'is_active', Int('-id'), '-description', Boolean('-is_audit_log_active')
    output = 'id', 'name'

    def handle(self):
        input = self.request.input
        input_id = input.get('id')

        # The audit log is enabled unless it was turned off explicitly
        input.is_audit_log_active = input.get('is_audit_log_active', True)

        # Validate topic name
        validate_topic_name(input.name)

        with closing(self.odb.session()) as session:
            try:
                existing_one = session.query(PubSubTopic).\
                    filter(PubSubTopic.name==input.name)

                if input_id:
                    existing_one = existing_one.filter(PubSubTopic.id!=input.id)
                    existing_one = existing_one.first()

                if existing_one:
                    raise TopicExists('Pub/sub topic `{}` already exists'.format(input.name))

                topic = session.query(PubSubTopic)

                if input_id:
                    topic = topic.filter_by(id=input.id)
                else:
                    topic = topic.filter_by(name=input.name)
                topic = topic.one()

                old_name = topic.name
                old_is_active = topic.is_active

                # The previous audit log state is needed to detect toggles
                old_opaque = parse_instance_opaque_attr(topic)
                old_is_audit_log_active = old_opaque.get('is_audit_log_active')

                set_instance_opaque_attrs(topic, input)

                topic.name = input.name
                topic.is_active = input.is_active
                topic.description = input.description

                session.add(topic)
                session.commit()

            # A name that another topic has already is the caller's error ..
            except TopicExists:
                session.rollback()
                raise

            # .. whereas anything else is a fault of the operation.
            except Exception:
                self.logger.error('Could not update pub/sub topic, e:`%s`', format_exc())
                session.rollback()

                raise
            else:

                # Notify the broker if the name, active status or audit log state changed ..
                name_changed = input.name != old_name
                active_changed = input.is_active != old_is_active
                audit_changed = input.is_audit_log_active != old_is_audit_log_active

                has_changes = name_changed or active_changed or audit_changed

                if has_changes:

                    pubsub_msg = Bunch()
                    pubsub_msg.cid = self.cid
                    pubsub_msg.action = PUBSUB.TOPIC_EDIT.value
                    pubsub_msg.new_topic_name = input.name
                    pubsub_msg.old_topic_name = old_name
                    pubsub_msg.is_active = input.is_active
                    pubsub_msg.is_audit_log_active = input.is_audit_log_active

                    # The payload export flag has no Dashboard field, so the servers are told what is stored
                    stored_opaque = parse_instance_opaque_attr(topic)
                    pubsub_msg.is_audit_export_payload_active = stored_opaque.get('is_audit_export_payload_active', False)

                    self.config_dispatcher.publish(pubsub_msg)

                self.response.payload.id = topic.id
                self.response.payload.name = topic.name

# ################################################################################################################################
# ################################################################################################################################

class Delete(AdminService):
    """ Deletes a pub/sub topic.
    """
    changes_config = True
    input = Int('id'),

    def handle(self) -> 'None':

        with closing(self.odb.session()) as session:

            topic = session.query(PubSubTopic).\
                filter(PubSubTopic.id==self.request.input.id).\
                first()

            # A topic that does not exist is the caller's error ..
            if topic is None:
                raise NotFound(self.cid, f'Pub/sub topic with ID `{self.request.input.id}` not found')

            try:

                # .. snapshot subscriptions linked to this topic before deletion,
                # .. because the FK cascade on PubSubSubscriptionTopic will remove
                # .. the junction rows when the topic row is deleted ..
                topic_manager = self.server.config_manager.pubsub_topic_manager
                linked_subs = topic_manager.get_subscriptions_by_topic_id(topic.id)

                session.delete(topic)
                session.commit()
            except Exception:
                self.logger.error('Could not delete pub/sub topic, e:`%s`', format_exc())
                session.rollback()

                raise
            else:

                pubsub_msg = Bunch()
                pubsub_msg.cid = self.cid
                pubsub_msg.action = PUBSUB.TOPIC_DELETE.value
                pubsub_msg.topic_name = topic.name

                self.config_dispatcher.publish(pubsub_msg)

                # .. delete subscriptions that have no remaining topics ..
                self._delete_subscriptions_without_topics(session, linked_subs)

    def _delete_subscriptions_without_topics(self, session:'any_', linked_subs:'anylist') -> 'None':
        """ Deletes subscriptions that no longer have any topics after the topic was removed.
        """
        for sub in linked_subs:

            # .. check if this subscription still has topics ..
            remaining_topics = pubsub_subscription_topic_names(session, sub.id)

            # .. if no topics remain, the subscription must be deleted ..
            if not remaining_topics:
                _ = self.invoke('zato.pubsub.subscription.delete', {'id': sub.id})

# ################################################################################################################################
# ################################################################################################################################

class GetMatches(AdminService):
    """ Returns a list of pub/sub topics matching a given pattern.
    """
    input = 'pattern'
    output = '-id', '-name', '-description'

    def handle(self):

        input_pattern = self.request.input.pattern

        # Extract the actual topic pattern (after pub= or sub= if present)
        if input_pattern.startswith('pub=') or input_pattern.startswith('sub='):
            topic_pattern = input_pattern.split('=', 1)[1]
        else:
            topic_pattern = input_pattern

        with closing(self.odb.session()) as session:
            # Get all topics
            topics = session.query(PubSubTopic).all()

            # Create temporary matcher with the pattern
            matcher = PatternMatcher()
            client_id = 'temp_client'
            permissions = [{
                'pattern': topic_pattern,
                'access_type': 'subscriber'
            }]
            matcher.add_client(client_id, permissions)

            matching_topics = []
            for topic in topics:
                result = matcher.evaluate(client_id, topic.name, 'subscribe')
                if result.is_ok:
                    matching_topics.append({
                        'id': topic.id,
                        'name': topic.name,
                        'description': topic.description or ''
                    })

            self.response.payload = matching_topics

# ################################################################################################################################
# ################################################################################################################################

def _get_all_topic_names(server:'any_') -> 'list':
    """ Collect the names of all the topics that currently hold any messages.
    """
    out = server.pubsub_backend.get_topics_with_messages()
    return out

# ################################################################################################################################
# ################################################################################################################################

class GetPublishTimeline(AdminService):
    """ Returns a per-minute publish count timeline aggregated across all topics.
    """

    name = 'zato.pubsub.topic.get-publish-timeline'

    def handle(self) -> 'None':

        # Get the time window from the request ..
        since_minutes = self.request.raw['since_minutes']

        # .. collect the names of all the topics that hold messages ..
        topic_names = _get_all_topic_names(self.server)

        # .. and query the backend for the timeline.
        self.response.payload = self.server.pubsub_backend.get_publish_timeline(topic_names, since_minutes)

# ################################################################################################################################
# ################################################################################################################################

class GetPublisherCount(AdminService):
    """ Returns the number of distinct publishers in the last N minutes.
    """

    name = 'zato.pubsub.topic.get-publisher-count'

    def handle(self) -> 'None':

        # Get the time window from the request ..
        since_minutes = self.request.raw['since_minutes']

        # .. collect the names of all the topics that hold messages ..
        topic_names = _get_all_topic_names(self.server)

        # .. count distinct publishers ..
        publisher_count = self.server.pubsub_backend.count_distinct_publishers(topic_names, since_minutes)

        # .. and return the count.
        self.response.payload = {'publisher_count': publisher_count}

# ################################################################################################################################
# ################################################################################################################################

class Publish(AdminService):
    """ Publishes a message to a pub/sub topic.
    """

    name = 'zato.pubsub.topic.publish'

    def handle(self) -> 'None':

        # Get the topic name and message data from the request ..
        topic_name = self.request.raw['topic_name']
        data = self.request.raw['data']

        # .. collect the optional metadata accompanying the message ..
        publish_kwargs:'anydict' = {}

        if priority := self.request.raw.get('priority'):
            priority = int(priority)

            # .. out-of-range priorities are replaced with the default one ..
            is_priority_valid = _min_priority <= priority <= _max_priority
            if not is_priority_valid:
                priority = _default_priority

            publish_kwargs['priority'] = priority

        if expiration := self.request.raw.get('expiration'):
            expiration = int(expiration)

            # .. expiration is always at least one second ..
            if expiration < _min_expiration:
                expiration = _min_expiration

            publish_kwargs['expiration'] = expiration

        if correl_id := self.request.raw.get('correl_id'):
            publish_kwargs['correl_id'] = correl_id

        if in_reply_to := self.request.raw.get('in_reply_to'):
            publish_kwargs['in_reply_to'] = in_reply_to

        if ext_client_id := self.request.raw.get('ext_client_id'):
            publish_kwargs['ext_client_id'] = ext_client_id

        # .. publish the message ..
        result = self.publish(topic_name, data, **publish_kwargs)

        # .. serialize the result ..
        response_body = dumps({'msg_id': result.msg_id})

        # .. and return it.
        self.response.payload = {
            'response_body': response_body,
            'response_time': '',
        }

# ################################################################################################################################
# ################################################################################################################################
