# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

import pytest
from zato.common.api import PubSub
from zato.common.test.client import AdminClient as ZatoClient

if 0:
    from zato.common.typing_ import any_, anydict

SERVICE = 'zato.pubsub.subscription'

# How many messages one push request contains by default, at most, and after the edit of the tests
_push_batch_size_default = PubSub.Delivery.Push_Batch_Size_Default
_push_batch_size_max     = PubSub.Delivery.Push_Batch_Size_Max
_push_batch_size_edited  = 25

@pytest.fixture(scope='module')
def client(zato_server:'any_') -> 'ZatoClient':
    base_url = f'http://{zato_server["host"]}:{zato_server["port"]}'
    return ZatoClient(base_url, zato_server['password'])

def _ensure_topic(client:'ZatoClient', name:'str') -> 'str':
    """Ensure a topic exists; return its name."""
    data, _ = client.get_list('zato.pubsub.topic.get-list')
    for item in data:
        if item['name'] == name:
            return name
    _ = client.create('zato.pubsub.topic.create', name=name, is_active=True)
    return name

def _get_or_create_sec_def(client:'ZatoClient') -> 'int':
    """Get or create a dedicated security definition for subscriptions."""
    sec_name = 'test-pubsub-sub-sec'
    data, _ = client.get_list('zato.security.basic-auth.get-list')
    for item in data:
        if item['name'] == sec_name:
            return item['id']

    response = client.create('zato.security.basic-auth.create',
        name=sec_name,
        is_active=True,
        username='subtestuser',
        realm='testrealm',
    )
    return response['id']

def _ensure_permission(client:'ZatoClient', sec_base_id:'int') -> 'None':
    """Make sure the security definition can subscribe to the test topics."""
    data, _ = client.get_list('zato.pubsub.permission.get-list')
    for item in data:
        if item['sec_base_id'] == sec_base_id and item['pattern'] == 'sub=/test/sub/topic/**':
            return

    _ = client.create('zato.pubsub.permission.create',
        sec_base_id=sec_base_id,
        pattern='sub=/test/sub/topic/**',
        access_type='publisher-subscriber',
    )

def _get_item(client:'ZatoClient', sub_key:'str') -> 'anydict':
    """Return the subscription of the sub_key from the list of all subscriptions."""
    data, _ = client.get_list(f'{SERVICE}.get-list')
    for item in data:
        if item['sub_key'] == sub_key:
            return item
    raise Exception(f'Subscription `{sub_key}` not in the list')

class TestPubSubSubscription:
    created_sub_keys = []
    created_ids = []
    topic_name = None
    sec_id = None

    def test_01_get_list_empty(self, client:'ZatoClient') -> 'None':
        data, _meta = client.get_list(f'{SERVICE}.get-list')
        assert isinstance(data, list)

    def test_02_create_one(self, client:'ZatoClient') -> 'None':
        self.__class__.topic_name = _ensure_topic(client, '/test/sub/topic/1')
        self.__class__.sec_id = _get_or_create_sec_def(client)
        _ensure_permission(client, self.__class__.sec_id)

        response = client.create(f'{SERVICE}.create',
            topic_name_list=[self.__class__.topic_name],
            sec_base_id=self.__class__.sec_id,
            delivery_type='pull',
            is_delivery_active=True,
            is_pub_active=True,
        )
        sub_key = response['sub_key']
        assert sub_key
        self.__class__.created_sub_keys.append(sub_key)
        self.__class__.created_ids.append(response['id'])

    def test_03_get_list_after_create(self, client:'ZatoClient') -> 'None':
        data, _meta = client.get_list(f'{SERVICE}.get-list')
        assert len(data) >= 1

    def test_04_create_batch(self, client:'ZatoClient') -> 'None':
        for i in range(2, 6):
            topic = _ensure_topic(client, f'/test/sub/topic/{i}')
            response = client.create(f'{SERVICE}.create',
                topic_name_list=[topic],
                sec_base_id=self.__class__.sec_id,
                delivery_type='pull',
                is_delivery_active=True,
                is_pub_active=True,
            )
            sub_key = response['sub_key']
            assert sub_key
            self.__class__.created_sub_keys.append(sub_key)
            self.__class__.created_ids.append(response['id'])

    def test_05_get_list_batch(self, client:'ZatoClient') -> 'None':
        data, _meta = client.get_list(f'{SERVICE}.get-list')
        assert len(data) >= 5

    def test_06_edit_one(self, client:'ZatoClient') -> 'None':
        sub_key = self.__class__.created_sub_keys[0]
        _ = client.edit(f'{SERVICE}.edit',
            sub_key=sub_key,
            # Edit expects a list of dicts, unlike Create which also accepts strings
            topic_name_list=[{
                'topic_name': self.__class__.topic_name,
                'is_pub_enabled': True,
                'is_delivery_enabled': True,
            }],
            sec_base_id=self.__class__.sec_id,
            delivery_type='pull',
            is_delivery_active=True,
            is_pub_active=True,
        )

    def test_07_get_list_after_edit(self, client:'ZatoClient') -> 'None':
        data, _meta = client.get_list(f'{SERVICE}.get-list')
        assert len(data) >= 5

    def test_07_push_batch_size_default(self, client:'ZatoClient') -> 'None':
        # A subscription created without push_batch_size has the default push batch size of 50
        assert _push_batch_size_default == 50

        sub_key = self.__class__.created_sub_keys[1]
        item = _get_item(client, sub_key)
        assert item['push_batch_size'] == _push_batch_size_default

    def test_07_push_batch_size_edit(self, client:'ZatoClient') -> 'None':
        sub_key = self.__class__.created_sub_keys[0]
        _ = client.edit(f'{SERVICE}.edit',
            sub_key=sub_key,
            topic_name_list=[{
                'topic_name': self.__class__.topic_name,
                'is_pub_enabled': True,
                'is_delivery_enabled': True,
            }],
            sec_base_id=self.__class__.sec_id,
            delivery_type='pull',
            is_delivery_active=True,
            is_pub_active=True,
            push_batch_size=_push_batch_size_edited,
        )

        item = _get_item(client, sub_key)
        assert item['push_batch_size'] == _push_batch_size_edited

    @pytest.mark.parametrize(('push_batch_size', 'error_text'), [
        (-1, 'push_batch_size must be at least 1'),
        (_push_batch_size_max + 1, f'push_batch_size must be at most {_push_batch_size_max}'),
    ])
    def test_07_push_batch_size_out_of_range(self, client:'ZatoClient', push_batch_size:'int', error_text:'str') -> 'None':
        topic = _ensure_topic(client, '/test/sub/topic/range')

        with pytest.raises(Exception, match=error_text):
            _ = client.create(f'{SERVICE}.create',
                topic_name_list=[topic],
                sec_base_id=self.__class__.sec_id,
                delivery_type='pull',
                is_delivery_active=True,
                is_pub_active=True,
                push_batch_size=push_batch_size,
            )

    def test_08_ping(self, client:'ZatoClient') -> 'None':
        # There is no ping service for pub/sub subscriptions so invoking it is an error
        item_id = self.__class__.created_ids[0]
        with pytest.raises(Exception, match='returned HTTP'):
            _ = client.invoke(f'{SERVICE}.ping', {'id': item_id})

    def test_09_delete_one(self, client:'ZatoClient') -> 'None':
        _ = self.__class__.created_sub_keys.pop(0)
        sub_id = self.__class__.created_ids.pop(0)
        _ = client.delete(f'{SERVICE}.delete', id=sub_id)

    def test_10_get_list_after_delete(self, client:'ZatoClient') -> 'None':
        data, _meta = client.get_list(f'{SERVICE}.get-list')
        assert isinstance(data, list)

    def test_11_delete_rest(self, client:'ZatoClient') -> 'None':
        for sub_id in self.__class__.created_ids[:]:
            _ = client.delete(f'{SERVICE}.delete', id=sub_id)
            self.__class__.created_ids.remove(sub_id)
        self.__class__.created_sub_keys.clear()

    def test_12_get_list_final(self, client:'ZatoClient') -> 'None':
        data, _meta = client.get_list(f'{SERVICE}.get-list')
        assert isinstance(data, list)
