# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging

# Zato
from zato.common.api import PubSub
from zato.common.odb.model import PubSubSubscription, PubSubSubscriptionTopic, PubSubTopic, SecurityBase, HTTPSOAP
from zato.common.util.api import sub_key_from_definition
from zato.common.util.sql import set_instance_opaque_attrs

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, intnone, stranydict, strnone
    from sqlalchemy.orm.session import Session as SASession
    any_ = any_
    anydict = anydict
    intnone = intnone
    stranydict = stranydict
    strnone = strnone
    SASession = SASession

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# The subscription key of a subscriber that is a service is derived from this prefix and the service's name,
# which keeps it apart from the key of a security definition that has the same name as the service.
Service_Identity_Prefix = 'service\n'

# The fewest and the most messages that one push request of a subscription contains
_push_batch_size_min = 1
_push_batch_size_max = PubSub.Delivery.Push_Batch_Size_Max

# ################################################################################################################################
# ################################################################################################################################

def get_push_batch_size(yaml_def:'stranydict') -> 'int':
    """ Returns the number of messages per push request that a YAML definition gives, or the default one if it gives none.
    """
    if 'push_batch_size' not in yaml_def:
        out = PubSub.Delivery.Push_Batch_Size_Default
        return out

    out = yaml_def['push_batch_size']

    if not isinstance(out, int) or out < _push_batch_size_min or out > _push_batch_size_max:
        msg = f'push_batch_size must be an integer from {_push_batch_size_min} to {_push_batch_size_max}: {yaml_def}'
        raise Exception(msg)

    return out

# ################################################################################################################################
# ################################################################################################################################

class PubSubSubscriptionImporter:
    """ Handles importing pubsub subscription definitions from YAML configuration files.
    """

    def __init__(self, importer:'any_') -> 'None':
        self.importer = importer
        self.pubsub_subscription_defs = {}

# ################################################################################################################################

    def _process_pubsub_subscription_defs(self, query_result:'any_', out:'dict') -> 'None':

        search_results = query_result[0]
        items = search_results.result

        logger.info('Processing %d pubsub subscription definitions', len(items))

        for item in items:

            subscription_dict = {
                'id': item.id,
                'sub_key': item.sub_key,
                'sec_base_id': item.sec_base_id,
                'delivery_type': item.delivery_type,
                'push_type': item.push_type,
                'rest_push_endpoint_id': item.rest_push_endpoint_id,
                'push_service_name': item.push_service_name,
                'push_batch_size': item.push_batch_size,
                'is_delivery_active': item.is_delivery_active,
            }

            sub_key = subscription_dict['sub_key']
            logger.info('Processing pubsub subscription definition: %s (id=%s)', sub_key, subscription_dict.get('id'))
            out[sub_key] = subscription_dict

# ################################################################################################################################

    def get_pubsub_subscription_defs_from_db(self, session:'SASession') -> 'anydict':
        out = {}

        logger.info('Retrieving pubsub subscription definitions from database')

        # Single query to get subscriptions with their topic names
        query = session.query(
            PubSubSubscription,
            PubSubTopic.name
        ).outerjoin(
            PubSubSubscriptionTopic, PubSubSubscription.id == PubSubSubscriptionTopic.subscription_id
        ).outerjoin(
            PubSubTopic, PubSubSubscriptionTopic.topic_id == PubSubTopic.id
        )

        results = query.all()

        # Group topics by subscription
        subscription_topics = {}
        for subscription, topic_name in results:
            if subscription.sub_key not in subscription_topics:
                subscription_topics[subscription.sub_key] = {
                    'subscription': subscription,
                    'topics': []
                }
            if topic_name:
                subscription_topics[subscription.sub_key]['topics'].append(topic_name)

        # Process subscriptions directly
        for sub_key, data in subscription_topics.items():
            subscription = data['subscription']
            topic_names = sorted(data['topics'])

            subscription_dict = {
                'id': subscription.id,
                'sub_key': subscription.sub_key,
                'sec_base_id': subscription.sec_base_id,
                'delivery_type': subscription.delivery_type,
                'push_type': subscription.push_type,
                'rest_push_endpoint_id': subscription.rest_push_endpoint_id,
                'push_service_name': subscription.push_service_name,
                'push_batch_size': subscription.push_batch_size,
                'is_delivery_active': subscription.is_delivery_active,
                'topic_name_list': topic_names
            }
            out[subscription.sub_key] = subscription_dict

        logger.info('Total pubsub subscription definitions from DB: %d', len(out))
        for sub_key in out:
            logger.info('DB pubsub subscription def: sub_key=%s', sub_key)

        return out

# ################################################################################################################################

    def _normalize_topic_item(self, topic_item:'any_') -> 'stranydict':
        """ Returns the name and flags of one topic_list entry, which may be a name string or a dict.
        """
        if isinstance(topic_item, str):
            out = {
                'name': topic_item,
                'is_pub_enabled': True,
                'is_delivery_enabled': True,
            }
            return out

        if 'is_pub_enabled' in topic_item:
            is_pub_enabled = topic_item['is_pub_enabled']
        else:
            is_pub_enabled = True

        if 'is_delivery_enabled' in topic_item:
            is_delivery_enabled = topic_item['is_delivery_enabled']
        else:
            is_delivery_enabled = True

        out = {
            'name': topic_item['name'],
            'is_pub_enabled': is_pub_enabled,
            'is_delivery_enabled': is_delivery_enabled,
        }
        return out

# ################################################################################################################################

    def create_pubsub_subscription_definition(self, definition:'stranydict', session:'SASession') -> 'PubSubSubscription':
        """ Creates a new pubsub subscription definition in the database.
        """
        logger.info('CREATE: definition=%s', definition)
        logger.info('CREATE: session=%s, session.bind=%s', session, session.bind)
        logger.info('CREATE: session.bind.url=%s', session.bind.url if session.bind else 'NO BIND')

        # An API client is identified by its security definition and a service by its name
        if definition['sec_base_id']:
            identity_name = session.query(SecurityBase.name).filter_by(id=definition['sec_base_id']).one().name
        else:
            identity_name = Service_Identity_Prefix + definition['push_service_name']

        topic_names:'list[str]' = []
        topic_rows = session.query(PubSubTopic.name).filter(PubSubTopic.id.in_(definition['topic_id_list'])).all()

        for topic_row in topic_rows:
            topic_names.append(topic_row.name)

        instance:'any_' = PubSubSubscription()
        instance.sub_key = sub_key_from_definition(identity_name, definition['delivery_type'], topic_names)
        instance.sec_base_id = definition['sec_base_id']
        instance.delivery_type = definition['delivery_type']
        instance.push_type = definition.get('push_type')
        instance.rest_push_endpoint_id = definition.get('rest_push_endpoint_id')
        instance.push_service_name = definition.get('push_service_name')
        instance.push_batch_size = definition['push_batch_size']
        if 'is_delivery_active' in definition:
            instance.is_delivery_active = definition['is_delivery_active']
        else:
            instance.is_delivery_active = True

        if 'is_pub_active' in definition:
            instance.is_pub_active = definition['is_pub_active']
        else:
            instance.is_pub_active = True

        logger.info('CREATE: sub_key=%s, sec_base_id=%s', instance.sub_key, instance.sec_base_id)
        logger.info('CREATE: before session.add, session.new=%s', list(session.new))

        set_instance_opaque_attrs(instance, definition)
        session.add(instance)

        logger.info('CREATE: after session.add, session.new=%s', list(session.new))
        logger.info('CREATE: calling session.commit()')

        session.commit()

        logger.info('CREATE: after session.commit(), instance.id=%s', instance.id)
        logger.info('CREATE: session.new=%s, session.dirty=%s', list(session.new), list(session.dirty))

        verify_count = session.query(PubSubSubscription).count()
        logger.info('CREATE: verify query count of PubSubSubscription=%s', verify_count)

        verify_row = session.query(PubSubSubscription).filter_by(id=instance.id).first()
        logger.info('CREATE: verify row with id=%s exists=%s', instance.id, verify_row is not None)

        # A newly created subscription must start with an empty topic set, so remove any association rows
        # that point at this subscription ID - they were left behind by a previously deleted subscription
        # whose ID the database reused for this row.
        stale_count = session.query(PubSubSubscriptionTopic).filter_by(subscription_id=instance.id).delete()
        if stale_count:
            logger.info('Deleted %d stale topic associations for reused subscription ID %s', stale_count, instance.id)

        # Create subscription-topic associations
        logger.info('Creating topic associations for subscription ID %s with topics %s', instance.id, definition['topic_id_list'])

        for topic_entry in definition['topic_entries']:
            logger.info('Adding topic association: subscription_id=%s, topic_id=%s', instance.id, topic_entry['topic_id'])

            sub_topic:'any_' = PubSubSubscriptionTopic()
            sub_topic.subscription_id = instance.id
            sub_topic.topic_id = topic_entry['topic_id']
            sub_topic.pattern_matched = 'enmasse'
            sub_topic.is_pub_enabled = topic_entry['is_pub_enabled']
            sub_topic.is_delivery_enabled = topic_entry['is_delivery_enabled']
            session.add(sub_topic)

        session.commit()
        logger.info('All topic associations committed for subscription ID %s', instance.id)

        final_count = session.query(PubSubSubscription).count()
        logger.info('CREATE: final verify count of PubSubSubscription=%s', final_count)

        all_subs = session.query(PubSubSubscription).all()
        for sub in all_subs:
            logger.info('CREATE: final DB row id=%s, sub_key=%s, sec_base_id=%s', sub.id, sub.sub_key, sub.sec_base_id)

        return instance

# ################################################################################################################################

    def update_pubsub_subscription_definition(self, definition:'stranydict', session:'SASession') -> 'PubSubSubscription':
        """ Updates an existing pubsub subscription definition in the database.
        """
        logger.info('Updating pubsub subscription definition: %s', definition)

        instance = session.query(PubSubSubscription).filter_by(id=definition['id']).one()
        instance.sec_base_id = definition['sec_base_id']
        instance.delivery_type = definition['delivery_type']
        instance.push_type = definition.get('push_type')
        instance.rest_push_endpoint_id = definition.get('rest_push_endpoint_id')
        instance.push_service_name = definition.get('push_service_name')
        instance.push_batch_size = definition['push_batch_size']

        if 'is_delivery_active' in definition:
            instance.is_delivery_active = definition['is_delivery_active']
        else:
            instance.is_delivery_active = True

        if 'is_pub_active' in definition:
            instance.is_pub_active = definition['is_pub_active']
        else:
            instance.is_pub_active = True

        set_instance_opaque_attrs(instance, definition)

        # Update subscription-topic associations
        session.query(PubSubSubscriptionTopic).filter_by(subscription_id=instance.id).delete()
        for topic_entry in definition['topic_entries']:
            sub_topic:'any_' = PubSubSubscriptionTopic()
            sub_topic.subscription_id = instance.id
            sub_topic.topic_id = topic_entry['topic_id']
            sub_topic.pattern_matched = 'enmasse'
            sub_topic.is_pub_enabled = topic_entry['is_pub_enabled']
            sub_topic.is_delivery_enabled = topic_entry['is_delivery_enabled']
            session.add(sub_topic)

        session.commit()
        return instance

# ################################################################################################################################

    def find_existing_subscription(self, db_defs:'anydict', sec_base_id:'intnone', push_service_name:'strnone') -> 'stranydict':
        """ Finds the existing subscription of a security definition or, if sec_base_id is None,
        of a service with no security definition. Returns an empty dict if not found.
        """
        logger.info('Searching for existing subscription with sec_base_id=%s, push_service_name=%s in %d db_defs',
            sec_base_id, push_service_name, len(db_defs))

        for sub_key, db_def in db_defs.items():
            db_sec_base_id = db_def['sec_base_id']
            logger.info('Checking db_def sub_key=%s, sec_base_id=%s', sub_key, db_sec_base_id)

            # A subscription of an API client matches by its security definition ..
            if sec_base_id:
                if db_sec_base_id == sec_base_id:
                    logger.info('Found matching subscription: %s', db_def)
                    return db_def

            # .. while one of a service matches by the service's name.
            elif db_sec_base_id is None:
                if db_def['push_service_name'] == push_service_name:
                    logger.info('Found matching subscription: %s', db_def)
                    return db_def

        # If we are here, it means this subscriber has no subscription yet
        logger.info('No existing subscription found for sec_base_id=%s, push_service_name=%s', sec_base_id, push_service_name)
        return {}

# ################################################################################################################################

    def should_create_pubsub_subscription_definition(
        self,
        yaml_def:'stranydict',
        db_defs:'anydict',
        sec_base_id:'intnone',
        push_service_name:'strnone',
    ) -> 'bool':
        """ Determines if a pubsub subscription definition should be created.
        """
        logger.info('Checking if should create subscription for sec_base_id=%s, push_service_name=%s', sec_base_id, push_service_name)

        # Check if any existing subscription exists for this subscriber
        existing_subscription = self.find_existing_subscription(db_defs, sec_base_id, push_service_name)
        logger.info('Found existing subscription: %s', existing_subscription)
        if existing_subscription:
            logger.info('Should NOT create - existing subscription found')
            return False

        logger.info('Should CREATE - no existing subscription found')
        return True

# ################################################################################################################################

    def should_update_pubsub_subscription_definition(self, yaml_def:'stranydict', db_def:'stranydict') -> 'bool':
        """ Determines if a pubsub subscription definition should be updated by comparing YAML and DB definitions.
        """

        # Compare delivery_type
        yaml_delivery_type = yaml_def.get('delivery_type')
        db_delivery_type = db_def.get('delivery_type')
        if yaml_delivery_type != db_delivery_type:
            logger.info('delivery_type differs: YAML=%s, DB=%s', yaml_delivery_type, db_delivery_type)
            return True

        # Compare push_type
        yaml_push_type = yaml_def.get('push_type', PubSub.Push_Type.Service)
        db_push_type = db_def.get('push_type', PubSub.Push_Type.Service)
        if yaml_push_type != db_push_type:
            logger.info('push_type differs: YAML=%s, DB=%s', yaml_push_type, db_push_type)
            return True

        # Compare is_delivery_active
        yaml_is_active = yaml_def.get('is_delivery_active', True)
        db_is_active = db_def.get('is_delivery_active', True)

        if yaml_is_active is not db_is_active:
            logger.info('is_delivery_active differs: YAML=%s, DB=%s', yaml_is_active, db_is_active)
            return True

        # Compare push_batch_size
        yaml_push_batch_size = get_push_batch_size(yaml_def)
        db_push_batch_size = db_def['push_batch_size']

        if yaml_push_batch_size != db_push_batch_size:
            logger.info('push_batch_size differs: YAML=%s, DB=%s', yaml_push_batch_size, db_push_batch_size)
            return True

        # Compare topic lists
        yaml_topic_list = sorted(yaml_def.get('topic_list', []))
        db_topic_list = sorted(db_def.get('topic_name_list', []))
        if yaml_topic_list != db_topic_list:
            logger.info('topic_list differs: YAML=%s, DB=%s', yaml_topic_list, db_topic_list)
            return True

        return False

# ################################################################################################################################

    def get_security_base_id_by_name(self, security_name:'str', session:'SASession') -> 'int':
        """ Gets the security base ID by name.
        """
        security_base = session.query(SecurityBase).filter_by(name=security_name).first()
        if not security_base:
            raise ValueError(f'Security definition not found: {security_name}')
        return security_base.id

# ################################################################################################################################

    def get_topic_id_by_name(self, topic_name:'str', session:'SASession') -> 'int':
        """ Gets the topic ID by name.
        """
        topic = session.query(PubSubTopic).filter_by(name=topic_name).first()
        if not topic:
            raise ValueError(f'Topic not found: {topic_name}')
        return topic.id

# ################################################################################################################################

    def get_rest_endpoint_id_by_name(self, endpoint_name:'str', session:'SASession') -> 'int':
        """ Gets the REST endpoint ID by name.
        """
        endpoint = session.query(HTTPSOAP).filter_by(name=endpoint_name).first()
        if not endpoint:
            raise ValueError(f'REST endpoint not found: {endpoint_name}')
        return endpoint.id

# ################################################################################################################################

    def sync_pubsub_subscription_definitions(self, subscription_list:'list', session:'SASession') -> 'tuple':
        """ Synchronizes pubsub subscription definitions from YAML with the database.
        """
        logger.info('Processing %d pubsub subscription definitions from YAML', len(subscription_list))

        # Get existing definitions from database
        db_defs = self.get_pubsub_subscription_defs_from_db(session)

        created = []
        updated = []

        for yaml_def in subscription_list:
            topic_list = yaml_def.get('topic_list') or []
            delivery_type = yaml_def['delivery_type']

            # An API client subscribes through its security definition ..
            if 'security' in yaml_def:
                subscriber_name = yaml_def['security']
                sec_base_id = self.get_security_base_id_by_name(subscriber_name, session)
                push_service_name = None

            # .. while a service subscribes without one, which requires push delivery to that service.
            else:
                if delivery_type != PubSub.Delivery_Type.Push:
                    raise Exception(f'A pub/sub subscription without a security definition must use push delivery: {yaml_def}')

                if 'push_service' not in yaml_def:
                    raise Exception(f'A pub/sub subscription without a security definition must name a push_service: {yaml_def}')

                subscriber_name = yaml_def['push_service']
                sec_base_id = None
                push_service_name = subscriber_name

            logger.info('Processing YAML pubsub subscription definition: subscriber=%s, topics=%s, delivery_type=%s',
                       subscriber_name, topic_list, delivery_type)

            # Get topic IDs and the flags of each pair
            topic_id_list = []
            topic_entries = []

            for topic_item in topic_list:
                topic_entry = self._normalize_topic_item(topic_item)
                topic_id = self.get_topic_id_by_name(topic_entry['name'], session)
                topic_id_list.append(topic_id)
                topic_entries.append({
                    'topic_id': topic_id,
                    'is_pub_enabled': topic_entry['is_pub_enabled'],
                    'is_delivery_enabled': topic_entry['is_delivery_enabled'],
                })

            # Prepare subscription definition
            if 'is_delivery_active' in yaml_def:
                is_delivery_active = yaml_def['is_delivery_active']
            else:
                is_delivery_active = True

            if 'is_pub_active' in yaml_def:
                is_pub_active = yaml_def['is_pub_active']
            else:
                is_pub_active = True

            subscription_def = {
                'sec_base_id': sec_base_id,
                'delivery_type': delivery_type,
                'topic_id_list': topic_id_list,
                'topic_entries': topic_entries,
                'is_delivery_active': is_delivery_active,
                'is_pub_active': is_pub_active,
                'username': subscriber_name,
                'name': yaml_def.get('name', subscriber_name),
                'push_batch_size': get_push_batch_size(yaml_def),
            }

            # Handle push-specific fields
            if delivery_type == PubSub.Delivery_Type.Push:
                if 'push_rest_endpoint' in yaml_def:
                    rest_endpoint_id = self.get_rest_endpoint_id_by_name(yaml_def['push_rest_endpoint'], session)
                    subscription_def['rest_push_endpoint_id'] = rest_endpoint_id
                    subscription_def['push_type'] = PubSub.Push_Type.REST
                elif 'push_service' in yaml_def:
                    subscription_def['push_service_name'] = yaml_def['push_service']
                    subscription_def['push_type'] = PubSub.Push_Type.Service

            # Add other opaque attributes
            for key, value in yaml_def.items():
                if key not in [
                    'security', 'topic_list', 'delivery_type', 'push_rest_endpoint', 'push_service',
                    'is_delivery_active', 'is_pub_active', 'push_batch_size',
                ]:
                    subscription_def[key] = value

            should_create = self.should_create_pubsub_subscription_definition(yaml_def, db_defs, sec_base_id, push_service_name)
            logger.info('Decision for subscriber %s: should_create=%s', subscriber_name, should_create)

            if should_create:

                # Create a new definition
                instance = self.create_pubsub_subscription_definition(subscription_def, session)
                created.append(instance)

                # Add to our tracking dictionary
                self.pubsub_subscription_defs[instance.sub_key] = {
                    'id': instance.id,
                    'sub_key': instance.sub_key,
                    'sec_base_id': instance.sec_base_id,
                    'delivery_type': instance.delivery_type,
                    'push_type': instance.push_type,
                    'rest_push_endpoint_id': instance.rest_push_endpoint_id,
                    'push_service_name': instance.push_service_name,
                    'push_batch_size': instance.push_batch_size,
                    'is_delivery_active': instance.is_delivery_active,
                }

            else:

                existing_sub = self.find_existing_subscription(db_defs, sec_base_id, push_service_name)

                # Update existing subscription
                if self.should_update_pubsub_subscription_definition(yaml_def, existing_sub):
                    subscription_def['id'] = existing_sub['id']
                    instance = self.update_pubsub_subscription_definition(subscription_def, session)
                    updated.append(instance)

                    # Update our tracking dictionary
                    self.pubsub_subscription_defs[instance.sub_key] = {
                        'id': instance.id,
                        'sub_key': instance.sub_key,
                        'sec_base_id': instance.sec_base_id,
                        'delivery_type': instance.delivery_type,
                        'push_type': instance.push_type,
                        'rest_push_endpoint_id': instance.rest_push_endpoint_id,
                        'push_service_name': instance.push_service_name,
                        'push_batch_size': instance.push_batch_size,
                        'is_delivery_active': instance.is_delivery_active,
                    }

        logger.info('Pubsub subscription definitions sync completed: created=%d, updated=%d', len(created), len(updated))

        final_all_subs = session.query(PubSubSubscription).all()
        logger.info('SYNC END: total subscriptions in DB=%d', len(final_all_subs))
        for sub in final_all_subs:
            logger.info('SYNC END: DB row id=%s, sub_key=%s, sec_base_id=%s', sub.id, sub.sub_key, sub.sec_base_id)

        return created, updated

# ################################################################################################################################
# ################################################################################################################################
