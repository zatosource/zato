# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from unittest import main, TestCase

# Zato
from zato.common.api import KAFKA
from zato.common.typing_ import cast_
from zato.server.kafka.config import build_channel_config, build_outgoing_config, build_security_config, \
     normalize_channel_config, normalize_outgoing_config

# Kafka engine
from zato_kafka_core.zato_kafka_core import KafkaEngine

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, stranydict
    from zato.server.base.config_manager import ConfigManager

# ################################################################################################################################
# ################################################################################################################################

_consumer = KAFKA.Consumer
_producer = KAFKA.Producer

# Connections without a security definition never reach the configuration manager
_no_config_manager:'ConfigManager' = cast_('ConfigManager', None)

# How long the engine of a test has to stop its threads
_engine_stop_timeout = 1.0

# ################################################################################################################################
# ################################################################################################################################

def _new_channel(**fields:'any_') -> 'stranydict':
    """ A channel the way the ODB returns it, with the fields that a test sets on top.
    """
    out:'stranydict' = {
        'id': 17,
        'name': 'test.channel.orders',
        'address': 'localhost:9092',
        'topic': '',
        'service': 'test.service.orders',
        'username': None,
        'secret': None,
    }
    out.update(fields)

    normalize_channel_config(out)
    return out

# ################################################################################################################################

def _new_outgoing(**fields:'any_') -> 'stranydict':
    """ An outgoing connection the way the ODB returns it, with the fields that a test sets on top.
    """
    out:'stranydict' = {
        'id': 23,
        'name': 'test.outconn.orders',
        'address': 'localhost:9092',
        'topic': 'orders',
        'username': None,
        'secret': None,
    }
    out.update(fields)

    normalize_outgoing_config(out)
    return out

# ################################################################################################################################
# ################################################################################################################################

class KafkaChannelTopicsTestCase(TestCase):

    def test_channel_without_a_topic_list_reads_its_one_topic(self) -> 'None':

        # A channel created before the list existed has no list at all
        config = _new_channel(topic='orders')
        self.assertListEqual(config[_consumer.Field_Topics], ['orders'])

# ################################################################################################################################

    def test_channel_with_a_topic_list_reads_the_list_and_not_the_single_topic(self) -> 'None':

        config = _new_channel(topic='orders', topics=['invoices', 'payments'])
        self.assertListEqual(config[_consumer.Field_Topics], ['invoices', 'payments'])

# ################################################################################################################################

    def test_topics_typed_one_per_line_or_separated_by_commas(self) -> 'None':

        config = _new_channel(topics='invoices\npayments, refunds\nreturns')
        self.assertListEqual(config[_consumer.Field_Topics], ['invoices', 'payments', 'refunds', 'returns'])

# ################################################################################################################################

    def test_blank_entries_of_a_topic_list_are_dropped(self) -> 'None':

        config = _new_channel(topics=['invoices', '', '  ', 'payments\n', ' , refunds'])
        self.assertListEqual(config[_consumer.Field_Topics], ['invoices', 'payments', 'refunds'])

# ################################################################################################################################

    def test_channel_without_any_topic_has_an_empty_list(self) -> 'None':

        config = _new_channel(topic=None, topics=None)
        self.assertListEqual(config[_consumer.Field_Topics], [])

# ################################################################################################################################
# ################################################################################################################################

class KafkaChannelOptionsTestCase(TestCase):

    def test_channel_reads_consumer_options_and_defaults(self) -> 'None':

        # The options the Dashboard stores, the numbers as text ..
        config = _new_channel(topic='orders', auto_offset_reset='earliest', max_message_size='2000000', max_in_flight=5)
        engine_config = build_channel_config(_no_config_manager, '', 'server1', config)

        self.assertEqual(engine_config['auto_offset_reset'], 'earliest')
        self.assertEqual(engine_config['max_message_size'], 2_000_000)
        self.assertEqual(engine_config['max_in_flight'], 5)
        self.assertEqual(engine_config['group_instance_id'], 'zato.server1.17')

        # .. and the empty values that each mean the default.
        config = _new_channel(topic='orders', auto_offset_reset='', max_message_size=None, max_in_flight=0)
        engine_config = build_channel_config(_no_config_manager, '', 'server1', config)

        self.assertEqual(engine_config['auto_offset_reset'], _consumer.Default_Auto_Offset_Reset)
        self.assertEqual(engine_config['max_message_size'], _consumer.Default_Max_Message_Size)
        self.assertEqual(engine_config['max_in_flight'], _consumer.Default_Max_In_Flight)

# ################################################################################################################################

    def test_channel_instance_id_includes_the_environment_name(self) -> 'None':

        config = _new_channel(topic='orders')
        engine_config = build_channel_config(_no_config_manager, 'production', 'server1', config)

        self.assertEqual(engine_config['group_instance_id'], 'zato.production.server1.17')

# ################################################################################################################################

    def test_security_reads_nulls_and_toggles_as_the_odb_and_the_dashboard_store_them(self) -> 'None':

        # The NULL columns of a connection without TLS and SASL ..
        config = _new_channel(topic='orders', sasl_mechanism=None, ssl='', ssl_ca_file=None, ssl_key_password=None)
        security = build_security_config(_no_config_manager, config)

        self.assertIs(security['ssl'], False)
        self.assertIsNone(security['ssl_ca_file'])
        self.assertEqual(security['ssl_key_password'], '')
        self.assertEqual(security['sasl_mechanism'], '')
        self.assertEqual(security['username'], '')
        self.assertEqual(security['password'], '')

        # .. and the toggle and the files of a connection with TLS.
        config = _new_channel(topic='orders', ssl='true', ssl_ca_file='/tmp/ca.pem', ssl_key_password='test.password',
            username='test.user', secret='test.secret')
        security = build_security_config(_no_config_manager, config)

        self.assertIs(security['ssl'], True)
        self.assertEqual(security['ssl_ca_file'], '/tmp/ca.pem')
        self.assertIsNone(security['ssl_cert_file'])
        self.assertEqual(security['ssl_key_password'], 'test.password')
        self.assertEqual(security['username'], 'test.user')
        self.assertEqual(security['password'], 'test.secret')

# ################################################################################################################################
# ################################################################################################################################

class KafkaOutgoingOptionsTestCase(TestCase):

    def test_outgoing_reads_producer_options(self) -> 'None':

        config = _new_outgoing(compression='zstd', acks='1', is_idempotent=False, max_message_size=500_000,
            linger_ms='20', send_timeout=12)
        engine_config = build_outgoing_config(_no_config_manager, config)

        self.assertEqual(engine_config['compression'], 'zstd')
        self.assertEqual(engine_config['acks'], '1')
        self.assertIs(engine_config['is_idempotent'], False)
        self.assertEqual(engine_config['max_message_size'], 500_000)
        self.assertEqual(engine_config['linger_ms'], 20)
        self.assertEqual(engine_config['send_timeout'], 12)

# ################################################################################################################################

    def test_outgoing_without_producer_options_reads_the_defaults(self) -> 'None':

        config = _new_outgoing(compression=None, acks='', is_idempotent='', max_message_size=None, linger_ms='',
            send_timeout=0)
        engine_config = build_outgoing_config(_no_config_manager, config)

        self.assertEqual(engine_config['compression'], _producer.Default_Compression)
        self.assertEqual(engine_config['acks'], _producer.Default_Acks)
        self.assertIs(engine_config['is_idempotent'], _producer.Default_Is_Idempotent)
        self.assertEqual(engine_config['max_message_size'], _producer.Default_Max_Message_Size)
        self.assertEqual(engine_config['linger_ms'], _producer.Default_Linger_Ms)
        self.assertEqual(engine_config['send_timeout'], _producer.Default_Send_Timeout)

# ################################################################################################################################

    def test_outgoing_reads_exactly_once_as_text(self) -> 'None':

        config = _new_outgoing(is_idempotent='true')
        self.assertIs(config[_producer.Field_Is_Idempotent], True)

        config = _new_outgoing(is_idempotent='false')
        self.assertIs(config[_producer.Field_Is_Idempotent], False)

# ################################################################################################################################

    def test_engine_requires_the_name_and_the_address(self) -> 'None':

        engine = KafkaEngine()

        try:
            for field in ('name', 'address'):
                engine_config = build_outgoing_config(_no_config_manager, _new_outgoing())
                del engine_config[field]

                with self.assertRaises(KeyError) as ctx:
                    engine.add_outgoing(engine_config)

                self.assertEqual(ctx.exception.args[0], field)
        finally:
            _ = engine.stop(_engine_stop_timeout)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = main()

# ################################################################################################################################
# ################################################################################################################################
