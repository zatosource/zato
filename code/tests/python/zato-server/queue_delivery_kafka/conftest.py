# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'zato-common', 'lib')))

# pytest
import pytest

# Test support
from live_environment.parts import missing_requirements, skip_or_fail
from live_kafka.containers import create_topic, start_kafka, stop_kafka
from live_kafka.suite import ModuleCtx as KafkaCtx
from queue_delivery.session import reset_after_test, reset_before_test, Session
from _receiver import KafkaRecordingReceiver
from _type import kafka_type, Topics

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from collections.abc import Iterator
    from live_kafka.containers import KafkaServer
    from zato.common.typing_ import any_

    kafkagen = Iterator[KafkaServer]

# ################################################################################################################################
# ################################################################################################################################

def _requirements() -> 'list[str]':
    out = missing_requirements(wants_docker=True, wants_haproxy=False)
    return out

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def kafka_instance() -> 'kafkagen':
    """ One Kafka instance for the whole session, with the topic of every connection of the template - every
    endpoint stands in front of it.
    """
    skip_or_fail(_requirements(), KafkaCtx.Required_Variable)

    kafka = start_kafka()

    try:
        KafkaRecordingReceiver.instance_port = kafka.port

        for topic in Topics.values():
            create_topic(kafka.container_name, kafka.port, topic)

        yield kafka

    finally:
        stop_kafka(kafka)

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session', autouse=True)
def zato_server(kafka_instance:'KafkaServer') -> 'any_':
    """ One quickstart server whose worker runs the Kafka engine.
    """
    session = Session(kafka_type)
    KafkaRecordingReceiver.kafka_errors_are_expected = session.state.server_errors_expected

    try:
        session.start()

        yield

    finally:
        session.stop()

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(autouse=True)
def clear_receivers() -> 'any_':
    """ Every test starts with endpoints that have received nothing and are accepting everything.
    """
    reset_before_test()

    yield

    reset_after_test()

# ################################################################################################################################
# ################################################################################################################################
