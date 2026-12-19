# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The worker's side of the Kafka engine - the Tokio runtime in the worker process that runs the consumers
# of Kafka channels and the producers of outgoing Kafka connections, and hands their events over through an eventfd.

# stdlib
from itertools import count
from logging import getLogger
from traceback import format_exc

# gevent
from gevent import spawn, Timeout
from gevent.event import AsyncResult
from gevent._hub_primitives import wait_read

# Zato
from zato.common.typing_ import cast_
from zato.common.worker_slot import is_worker_process
from zato.server.kafka.channel import KafkaChannelConsumers, new_received_message
from zato.server.kafka.common import KafkaEngineNotRunning, KafkaEngineStopped, KafkaEngineTimeout
from zato.server.kafka.config import build_channel_config, build_outgoing_config

# Zato - Rust
from zato_kafka_core.zato_kafka_core import KafkaEngine

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from gevent import Greenlet
    from zato.common.typing_ import any_, anydict, anylist, anytuple, callable_, intnone, stranydict, strnone
    from zato.server.base.parallel import ParallelServer

    Greenlet = Greenlet

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # How much longer than the send timeout of its connection a send is waited for, in seconds
    Send_Timeout_Margin = 2.0

    # How long a ping is waited for, longer than the engine waits for the metadata of the Kafka instances, in seconds
    Ping_Timeout = 7.0

    # The kinds of the events of the engine
    Event_Received  = 'received'
    Event_Send_Done = 'send_done'
    Event_Ping_Done = 'ping_done'
    Event_Log       = 'log'

# ################################################################################################################################
# ################################################################################################################################

result_dict = dict[int, AsyncResult]
config_dict = dict[int, 'stranydict']

# ################################################################################################################################
# ################################################################################################################################

class KafkaEngineClient:
    """ Runs the Kafka channels and the outgoing Kafka connections of the worker in the Kafka engine. One greenlet waits
    on the eventfd of the engine, hands each consumed message to the consumer of its channel and each completed send
    or ping to the greenlet waiting for it. The engine starts with the first connection, in the worker only,
    so the config process and a worker without Kafka connections start no threads.
    """

    def __init__(self, server:'ParallelServer') -> 'None':
        self.server = server
        self.consumers = KafkaChannelConsumers(server, self)

        self._engine:'KafkaEngine | None' = None
        self._reader:'Greenlet | None' = None
        self._results:'result_dict' = {}
        self._job_ids = count(1)
        self._is_stopped = False

        # The configurations the engine runs the connections with, by connection ID
        self._channel_configs:'config_dict' = {}
        self._outgoing_configs:'config_dict' = {}

        self._event_handlers:'dict[str, callable_]' = {
            ModuleCtx.Event_Received: self._on_received,
            ModuleCtx.Event_Send_Done: self._on_send_done,
            ModuleCtx.Event_Ping_Done: self._on_ping_done,
            ModuleCtx.Event_Log: self._on_log,
        }

# ################################################################################################################################

    def _get_engine(self) -> 'KafkaEngine':
        """ Returns the engine, starting it and its reader greenlet on the first call.
        """
        if self._is_stopped:
            raise KafkaEngineStopped('The Kafka engine is stopped')

        if self._engine is None:

            # The config process forwards no messages, so it never starts the threads of the engine
            if not is_worker_process():
                raise KafkaEngineNotRunning('The Kafka engine runs in the worker process only')

            self._engine = KafkaEngine()
            self._reader = spawn(self._read_events, self._engine)
            logger.info('Kafka engine started')

        return self._engine

# ################################################################################################################################

    def _read_events(self, engine:'KafkaEngine') -> 'None':
        """ Waits for the eventfd of the engine and handles the events queued since the previous wait, until the engine stops.
        """
        fileno = engine.fileno()

        while True:
            wait_read(fileno)

            try:
                events = engine.take_events()
                self._handle_events(events, needs_received=True)
            except Exception:
                logger.warning('Could not handle the events of the Kafka engine, e:`%s`', format_exc())

# ################################################################################################################################

    def _handle_events(self, events:'anylist', *, needs_received:'bool') -> 'None':
        """ Hands each event to its handler - consumed messages are skipped once the consumers stopped.
        """
        for event in events:
            kind = event[0]

            if kind == ModuleCtx.Event_Received:
                if not needs_received:
                    continue

            handler = self._event_handlers[kind]
            handler(event)

# ################################################################################################################################

    def _on_received(self, event:'anytuple') -> 'None':
        _, channel_id, topic, partition, offset, payload, headers = event

        message = new_received_message(channel_id, topic, partition, offset, payload, headers)
        self.consumers.dispatch(message)

# ################################################################################################################################

    def _on_send_done(self, event:'anytuple') -> 'None':
        _, job_id, error, partition, offset = event

        # The greenlet of a send may have been killed while it waited, and nothing waits for its outcome then
        if result := self._results.get(job_id):
            result.set((error, partition, offset))

# ################################################################################################################################

    def _on_ping_done(self, event:'anytuple') -> 'None':
        _, job_id, error = event

        # The greenlet of a ping may have been killed while it waited, and nothing waits for its outcome then
        if result := self._results.get(job_id):
            result.set(error)

# ################################################################################################################################

    def _on_log(self, event:'anytuple') -> 'None':
        _, level, text = event
        logger.log(level, text)

# ################################################################################################################################

    def _run_job(self, submit:'callable_', timeout:'float') -> 'any_':
        """ Submits one send or ping with a new job ID and waits for its outcome.
        """
        job_id = next(self._job_ids)
        result = AsyncResult()
        self._results[job_id] = result

        try:
            submit(job_id)
            out = result.get(timeout=timeout)
        except Timeout:
            raise KafkaEngineTimeout(f'No outcome of the Kafka engine within {timeout}s') from None
        finally:
            del self._results[job_id]

        return out

# ################################################################################################################################

    def send(
        self,
        conn_name:'str',
        data:'bytes',
        *,
        key:'bytes | None',
        headers:'anylist',
        partition:'intnone',
        is_tombstone:'bool',
        send_timeout:'float',
        ) -> 'anytuple':
        """ Publishes one message through an outgoing connection and returns the error, or None, and the partition
        and offset the message was written to.
        """
        engine = self._get_engine()

        request = {
            'conn_name': conn_name,
            'data': data,
            'key': key,
            'headers': headers,
            'partition': partition,
            'is_tombstone': is_tombstone,
        }

        def submit(job_id:'int') -> 'None':
            engine.send(job_id, request)

        timeout = send_timeout + ModuleCtx.Send_Timeout_Margin

        out = self._run_job(submit, timeout)
        return out

# ################################################################################################################################

    def ping(self, conn_name:'str') -> 'strnone':
        """ Fetches the metadata of the Kafka instances of an outgoing connection and returns the error, or None.
        """
        engine = self._get_engine()

        def submit(job_id:'int') -> 'None':
            engine.ping(job_id, conn_name)

        out = self._run_job(submit, ModuleCtx.Ping_Timeout)
        return out

# ################################################################################################################################

    def commit(self, channel_id:'int', topic:'str', partition:'int', offset:'int') -> 'None':
        """ Marks one message of a channel as resolved, so that the engine commits its offset.
        """
        engine = cast_('KafkaEngine', self._engine)
        engine.commit(channel_id, topic, partition, offset)

# ################################################################################################################################

    def add_channel(self, config:'anydict') -> 'None':
        """ Starts the consumer of a channel, an inactive channel has none.
        """
        if not is_worker_process():
            return

        if not config['is_active']:
            return

        engine_config = build_channel_config(self.server.config_manager, self.server.env_name, self.server.name, config)

        self.consumers.start(config)
        self._get_engine().add_channel(engine_config)
        self._channel_configs[config['id']] = engine_config

# ################################################################################################################################

    def edit_channel(self, config:'anydict') -> 'None':
        """ Gives the consumer of a channel its edited configuration. The engine subscribes again only if what it consumes
        with changed, so an edit of a service or of a routing rule leaves the partitions of the channel where they are.
        A channel that the edit made inactive is stopped.
        """
        if not is_worker_process():
            return

        channel_id = config['id']

        if not config['is_active']:
            self.delete_channel(channel_id)
            return

        engine_config = build_channel_config(self.server.config_manager, self.server.env_name, self.server.name, config)

        self.consumers.update(config)

        if engine_config != self._channel_configs.get(channel_id):
            self._get_engine().edit_channel(engine_config)
            self._channel_configs[channel_id] = engine_config

# ################################################################################################################################

    def delete_channel(self, channel_id:'int') -> 'None':
        """ Stops the consumer of a channel, the messages it resolved are committed.
        """
        if not is_worker_process():
            return

        # A channel whose configuration the engine never accepted has no consumer in the engine
        if self._channel_configs.pop(channel_id, None):
            engine = cast_('KafkaEngine', self._engine)
            engine.delete_channel(channel_id)

        self.consumers.stop(channel_id)

# ################################################################################################################################

    def add_outgoing(self, config:'anydict') -> 'None':
        """ Builds the producer of an outgoing connection, an inactive connection has none.
        """
        if not is_worker_process():
            return

        if not config['is_active']:
            return

        engine_config = build_outgoing_config(self.server.config_manager, config)

        self._get_engine().add_outgoing(engine_config)
        self._outgoing_configs[config['id']] = engine_config

# ################################################################################################################################

    def edit_outgoing(self, config:'anydict') -> 'None':
        """ Rebuilds the producer of an outgoing connection, a renamed connection is removed under its previous name.
        A connection that the edit made inactive is removed.
        """
        if not is_worker_process():
            return

        conn_id = config['id']

        if not config['is_active']:
            self.delete_outgoing(conn_id)
            return

        engine_config = build_outgoing_config(self.server.config_manager, config)

        if previous := self._outgoing_configs.get(conn_id):

            # Nothing the producer uses changed
            if previous == engine_config:
                return

            if previous['name'] != engine_config['name']:
                self._get_engine().delete_outgoing(previous['name'])

        self._get_engine().edit_outgoing(engine_config)
        self._outgoing_configs[conn_id] = engine_config

# ################################################################################################################################

    def delete_outgoing(self, conn_id:'int') -> 'None':
        """ Removes the producer of an outgoing connection, the sends in progress complete first.
        """
        if not is_worker_process():
            return

        # A connection whose configuration the engine never accepted has no producer in the engine
        if previous := self._outgoing_configs.pop(conn_id, None):
            engine = cast_('KafkaEngine', self._engine)
            engine.delete_outgoing(previous['name'])

# ################################################################################################################################

    def sync(self, channels:'anylist', outgoing:'anylist') -> 'None':
        """ Makes the engine run the full list of the channels and outgoing connections of the server - a connection
        that is new is added, one that is known is edited and one that is gone or inactive is deleted.
        """
        channel_ids = set()
        outgoing_ids = set()

        for config in channels:
            if not config['is_active']:
                continue
            channel_ids.add(config['id'])
            self._apply(config, self.edit_channel, self.add_channel, config['id'] in self._channel_configs)

        for config in outgoing:
            if not config['is_active']:
                continue
            outgoing_ids.add(config['id'])
            self._apply(config, self.edit_outgoing, self.add_outgoing, config['id'] in self._outgoing_configs)

        for channel_id in self.consumers.get_channel_ids():
            if channel_id not in channel_ids:
                self.delete_channel(channel_id)

        for conn_id in list(self._outgoing_configs):
            if conn_id not in outgoing_ids:
                self.delete_outgoing(conn_id)

        channel_noun = 'channel' if len(channel_ids) == 1 else 'channels'
        outgoing_noun = 'outgoing connection' if len(outgoing_ids) == 1 else 'outgoing connections'

        logger.info('Kafka engine runs %d %s and %d %s', len(channel_ids), channel_noun, len(outgoing_ids), outgoing_noun)

# ################################################################################################################################

    def _apply(self, config:'anydict', edit_func:'callable_', add_func:'callable_', is_known:'bool') -> 'None':
        """ Adds or edits one connection, a connection that cannot be started does not keep the others from starting.
        """
        try:
            if is_known:
                edit_func(config)
            else:
                add_func(config)
        except Exception:
            logger.warning('Kafka connection `%s` could not be started, e:`%s`', config['name'], format_exc())

# ################################################################################################################################

    def stop(self, timeout:'float') -> 'bool':
        """ Stops the engine - every consumer commits the messages that were resolved and closes, and every producer
        delivers what it queued, within the timeout. The sends and pings in progress fail with KafkaEngineStopped,
        and the messages not resolved are delivered again to the next consumer of their partitions.
        Returns whether the engine stopped within the timeout.
        """
        self._is_stopped = True

        if self._engine is None:
            return True

        if self._reader is not None:
            self._reader.kill()

        self.consumers.stop_all()

        is_stopped = self._engine.stop(timeout)

        # The log entries and the outcomes that the engine queued while it stopped are handed out ..
        events = self._engine.take_events()
        self._handle_events(events, needs_received=False)

        # .. and the greenlets of the sends and pings that never completed stop waiting.
        for result in self._results.values():
            if not result.ready():
                result.set_exception(KafkaEngineStopped('The Kafka engine stopped before the send or the ping completed'))

        if is_stopped:
            logger.info('Kafka engine stopped')
        else:
            logger.warning('Kafka engine did not stop within %ss', timeout)

        return is_stopped

# ################################################################################################################################
# ################################################################################################################################
