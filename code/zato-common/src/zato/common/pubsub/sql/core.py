# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from datetime import datetime, timedelta, timezone
from logging import getLogger
from time import monotonic

# gevent
from gevent import sleep
from gevent.event import Event

# Zato
from zato.common.api import HTTP_SOAP
from zato.common.audit_log.api import is_audit_log_enabled
from zato.common.audit_log.export.state import get_audit_export
from zato.common.pubsub.sql.clock import get_engine_clock
from zato.common.db_env.database import get_database_engine
from zato.common.pubsub.sql.fast_path import FastPath
from zato.common.pubsub.sql.generation import follow_takeover, get_fork_takeover, take_over
from zato.common.pubsub.sql.payload_cache import Max_Payload_Cache_Size, PayloadCache, PayloadEpoch
from zato.common.pubsub.sql.payloads import drop_payloads, from_base64, needs_base64, to_base64
from zato.common.pubsub.sql.pending import new_pending_ack, new_pending_attempts
from zato.common.pubsub.sql.pulled_messages import new_pulled_message_builder
from zato.common.pubsub.sql.writes import PubSubWriter
from zato.common.typing_ import cast_
from zato.common.util.memory_trim import start_memory_trimmer
from zato.common.util.time_ import datetime_to_ms
from zato.common.worker_slot import is_first_start

# Zato - Rust
from zato_common_core.zato_common_core import SubscriptionList

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.engine import Connection, Engine
    from zato.common.audit_log.api import AuditLog
    from zato.common.crypto.api import CryptoManager
    from zato.common.pubsub.sql.clock import DatabaseClock
    from zato.common.db_env.fence import GenerationGuard
    from zato.common.pubsub.sql.pending import PendingAck, PendingLease
    from zato.common.typing_ import any_, anydict, anylist, anytuple, intlist, intlistnone, intset, strlist, strset

    # Dummy assignments to satisfy type checkers
    AuditLog = AuditLog
    Connection = Connection
    CryptoManager = CryptoManager
    DatabaseClock = DatabaseClock
    Engine = Engine
    GenerationGuard = GenerationGuard

sub_event_dict = dict[str, Event]

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_retry = HTTP_SOAP.Retry

# How long back-to-back database calls may hold the event loop before the backend
# yields it, in seconds - see _yield_after_write.
_yield_interval_seconds = 0.005
# ################################################################################################################################
# ################################################################################################################################

class SQLBackendCore:
    """ The shared state and low-level operations of the SQL pub/sub backend -
    engine access, per-subscriber wake-up events, payload encryption at rest,
    row-to-message conversion and acknowledgements.
    """

    def __init__(
        self,
        *,
        audit_log:'AuditLog',
        crypto_manager:'CryptoManager | None' = None,
        encrypt_at_rest:'bool' = False,
        subscription_list:'SubscriptionList | None' = None,
        inactive_topics:'strset | None' = None,
        ) -> 'None':

        # The audit log that records the operations of the backend in their transactions
        self.audit_log = audit_log

        # The subscriber and topic pairs of the configuration database, which publications and fetches read. A backend outside of a server
        # has a list that startup never builds, so its publications use the rows of the pub/sub database as they are.
        if subscription_list is None:
            subscription_list = SubscriptionList()

        self.subscription_list:'SubscriptionList' = subscription_list

        # The names of the topics of the configuration database that are inactive.
        # Topics outside the configuration database are never among them.
        if inactive_topics is None:
            inactive_topics = set()

        self.inactive_topics = inactive_topics

        # Payloads are encrypted before insert and decrypted after select when configured.
        self.crypto_manager = crypto_manager
        self.encrypt_at_rest = encrypt_at_rest

        # Names of topics whose audit log was turned off explicitly - publications,
        # receptions and deliveries involving these topics write no audit events.
        self.audit_disabled_topics:'strset' = set()

        # Names of topics whose message payloads leave with the audit export
        self.audit_payload_topics:'strset' = set()

        # Builds the messages that pulls hand out from their leased rows, reading the two sets above on every pull.
        self._pulled_messages = new_pulled_message_builder(self.audit_disabled_topics, self.audit_payload_topics)

        # One wake-up event per subscriber - publish sets them and blocking fetches wait on them.
        self._sub_events:'sub_event_dict' = {}

        # When _yield_after_write last let the event loop run.
        self._last_yield = monotonic()

        # The generation that this server raised when it took over the database.
        self.generation_guard:'GenerationGuard | None' = None

        # The engine of the pub/sub database, resolved on first access.
        self._engine:'Engine | None' = None

        # The payloads of the messages that push delivery read most recently.
        self.payload_cache = PayloadCache(Max_Payload_Cache_Size, PayloadEpoch())

        # The waiting pulls and the idle push greenlets that publications hand their messages over to.
        self.fast_path = FastPath(
            subscription_list=subscription_list,
            payload_cache=self.payload_cache,
            get_sub_event=self.get_sub_event,
            on_leased=self._on_leased,
            build_message=self._build_message_from_row,
            load_payload=self._load_payload_from_row,
        )

        # Publications and acknowledgements of concurrent callers share their commits, with their audit events.
        self._writer = PubSubWriter(audit_log, subscription_list, self.fast_path)

        # The memory that a burst of publications and deliveries freed returns to the operating system.
        start_memory_trimmer()

# ################################################################################################################################

    @property
    def engine(self) -> 'Engine':
        """ The engine of the Zato database that the Zato_Database_* variables select, resolved on first access.
        Every transaction of this backend runs on the one engine that its generation guard is installed on.
        """
        out = self._engine

        if out is None:
            out = get_database_engine()
            self._engine = out

        return out

# ################################################################################################################################

    @property
    def clock(self) -> 'DatabaseClock':
        """ The clock of the pub/sub database of this backend.
        """
        engine = self.engine

        out = get_engine_clock(engine)
        return out

# ################################################################################################################################

    def take_over(self) -> 'None':
        """ Makes this server the active one of its database, which a standby server may take over,
        and guards each subsequent transaction with the generation raised. A process that an arbiter started follows
        the takeover that its arbiter ran before the fork. The takeover is recorded in the audit log once per server start,
        in the transaction that raises the generation.
        """
        # A worker guards its engine with the generation of its arbiter and never raises it itself ..
        if fork_guard := get_fork_takeover():
            generation_guard = follow_takeover(self.engine, fork_guard)

        # .. while a server with no arbiter raises it, recording the takeover in its audit log.
        else:
            generation_guard = take_over(get_database_engine, self.audit_log.server_name)

        self.generation_guard = generation_guard

        # The recorded takeover leaves with the audit export once per server start.
        if is_first_start():
            if takeover_event_id := generation_guard.takeover_event_id:
                if export := get_audit_export():
                    export.emit_row(self.engine, takeover_event_id)

# ################################################################################################################################

    @property
    def is_replaced(self) -> 'bool':
        """ Whether another server has taken over the pub/sub database of this one.
        """
        if self.generation_guard is None:
            out = False
        else:
            out = self.generation_guard.is_replaced

        return out

# ################################################################################################################################

    def close(self) -> 'None':
        """ Releases all pooled database connections, e.g. on server shutdown.
        """
        engine = self.engine
        engine.dispose()

# ################################################################################################################################

    def set_topic_audit_flag(self, topic_name:'str', is_audit_log_active:'bool') -> 'None':
        """ Registers whether a topic's audit log is on or off.
        """
        if is_audit_log_active:
            self.audit_disabled_topics.discard(topic_name)
        else:
            self.audit_disabled_topics.add(topic_name)

# ################################################################################################################################

    def set_topic_payload_flag(self, topic_name:'str', is_export_payload_active:'bool') -> 'None':
        """ Registers whether a topic's message payloads leave with the audit export.
        """
        if is_export_payload_active:
            self.audit_payload_topics.add(topic_name)
        else:
            self.audit_payload_topics.discard(topic_name)

# ################################################################################################################################

    def is_topic_payload_exported(self, topic_name:'str') -> 'bool':
        """ Whether a topic's message payloads leave with the audit export.
        """
        out = topic_name in self.audit_payload_topics
        return out

# ################################################################################################################################

    def delete_topic_audit_flag(self, topic_name:'str') -> 'None':
        """ Forgets about a topic's audit log state, e.g. because the topic was deleted or renamed.
        """
        self.audit_disabled_topics.discard(topic_name)
        self.audit_payload_topics.discard(topic_name)

# ################################################################################################################################

    def get_sub_event(self, sub_key:'str') -> 'Event':
        """ Returns the wake-up event of one subscriber, creating it on first use.
        """
        if event := self._sub_events.get(sub_key):
            out = event
        else:
            out = Event()
            self._sub_events[sub_key] = out

        return out

# ################################################################################################################################

    def notify_sub_keys(self, sub_keys:'strlist') -> 'None':
        """ Wakes up the blocking fetches and the waiting pulls of all the given subscribers.
        """
        for sub_key in sub_keys:
            event = self.get_sub_event(sub_key)
            event.set()

        self.fast_path.notify(sub_keys)

# ################################################################################################################################

    def _on_leased(self, lease:'PendingLease') -> 'None':
        """ Builds the messages of the rows that a pull leased and the audit events of their reception,
        in the transaction that leases them, so that a reception is recorded if and only if its lease is committed.
        """
        # The receptions are recorded only while the audit log is on ..
        if is_audit_log_enabled():
            audit_log = self.audit_log
        else:
            audit_log = None

        # .. and each leased row becomes its message and the audit event of its reception.
        self._pulled_messages.build(lease, audit_log, self.crypto_manager)

# ################################################################################################################################

    def _yield_after_write(self) -> 'None':
        """ Lets other greenlets run after a write transaction or after one batch of an administrative operation,
        once per interval.
        """
        now = monotonic()

        if now - self._last_yield >= _yield_interval_seconds:
            self._last_yield = now
            sleep(0)

# ################################################################################################################################

    def _encrypt_payload(self, data:'str') -> 'str':
        """ Encrypts a payload before it is written to the database.
        """
        crypto_manager = cast_('CryptoManager', self.crypto_manager)
        out = cast_('str', crypto_manager.encrypt(data, needs_str=True))

        return out

# ################################################################################################################################

    def _decrypt_payload(self, payload:'str') -> 'str':
        """ Decrypts a payload read from the database.
        """
        crypto_manager = cast_('CryptoManager', self.crypto_manager)
        out = cast_('str', crypto_manager.decrypt(payload))

        return out

# ################################################################################################################################

    def _store_payload(self, data:'str') -> 'anytuple':
        """ Returns the form in which a payload is written to the database, whether it is encrypted at rest
        and whether it is stored as Base64.
        """
        # A payload encrypted at rest is stored as its token, which contains no NUL character ..
        if self.encrypt_at_rest:
            out = self._encrypt_payload(data), True, False

        # .. one holding a NUL character, which text cannot hold, is stored as Base64 ..
        elif needs_base64(data):
            out = to_base64(data), False, True

        # .. and any other one is stored as it is.
        else:
            out = data, False, False

        return out

# ################################################################################################################################

    def _load_payload_from_row(self, row:'any_') -> 'str':
        """ Returns the payload of one message row, decrypted if it was encrypted at rest
        and decoded if it was stored as Base64. A missing payload reads as ''.
        """
        payload = row.payload

        if payload is None:
            out = ''
        elif row.payload_encrypted:
            out = self._decrypt_payload(payload)
        elif row.payload_base64:
            out = from_base64(payload)
        else:
            out = payload

        return out

# ################################################################################################################################

    def _build_message_from_row(self, row:'any_', data:'str') -> 'anydict':
        """ Converts one fetched row and its payload into the message dict the delivery and REST layers consume.
        """
        # The always-present fields come first ..
        out:'anydict' = {
            'msg_id': row.msg_id,
            'sequence_id': row.id,
            'topic_name': row.topic_name,
            'data': data,
            'data_class': row.data_class if row.data_class else '',
            'data_size': row.data_size,
            'data_preview': row.data_preview if row.data_preview else '',
            'priority': row.priority,
            'expiration': row.expiration,
            'pub_time_iso': row.pub_time_iso,
            'recv_time_iso': row.recv_time_iso,
            'expiration_time_iso': row.expiration_time_iso,
        }

        # .. and the optional ones are included only when they were given at publish time.
        if row.publisher:
            out['publisher'] = row.publisher

        if row.cid:
            out['cid'] = row.cid

        if row.correl_id:
            out['correl_id'] = row.correl_id

        if row.in_reply_to:
            out['in_reply_to'] = row.in_reply_to

        if row.ext_client_id:
            out['ext_client_id'] = row.ext_client_id

        self._add_retry_settings(out, row)

        return out

# ################################################################################################################################

    def _add_retry_settings(self, out:'anydict', row:'any_') -> 'None':
        """ Adds to a message dict each retry setting its publisher gave, a setting left out being left out here too,
        so that the policy's defaults apply to it.
        """
        for name in _retry.FieldList:
            value = getattr(row, name)
            if value is not None:
                out[name] = value

# ################################################################################################################################

    def _drop_fully_delivered_payloads(self, connection:'Connection', message_ids:'intlist') -> 'int':
        """ Sets the payload to NULL for each of the given messages that no subscriber needs anymore.
        Returns how many payloads were dropped.
        """
        dropped = drop_payloads(connection, message_ids)

        out = len(dropped)
        return out

# ################################################################################################################################

    def ack_messages(self, sub_key:'str', msg_ids:'strlist', sequence_ids:'intlistnone'=None) -> 'int':
        """ Acknowledges many messages for one subscriber in a single transaction.
        Callers that only hold public identifiers pass msg_ids alone.
        Returns how many of them became fully delivered.
        """
        if not msg_ids:
            return 0

        pending = self._ack(sub_key, msg_ids, sequence_ids)
        out = pending.fully_delivered_count

        logger.info('ack_messages -> sub_key:%s, acked:%d, fully_delivered:%d', sub_key, len(msg_ids), out)

        return out

# ################################################################################################################################

    def ack_pulled(self, sub_key:'str', msg_ids:'strlist') -> 'int':
        """ Acknowledges messages that a pull handed out to one subscriber, removing them from its queue.
        Returns how many of them were still in the queue.
        """
        if not msg_ids:
            return 0

        pending = self._ack(sub_key, msg_ids, None)
        out = pending.removed_count

        logger.info('ack_pulled -> sub_key:%s, given:%d, removed:%d', sub_key, len(msg_ids), out)

        return out

# ################################################################################################################################

    def claim_message(self, sub_key:'str', msg_id:'str') -> 'bool':
        """ Acknowledges a single message on behalf of one of several callers that may act on it.
        Returns True only to the caller whose acknowledgement removed the subscriber's delivery row.
        """
        pending = self._ack(sub_key, [msg_id], None)
        out = pending.removed_count > 0

        logger.info('claim_message -> sub_key:%s, msg_id:%s, claimed:%s', sub_key, msg_id, out)

        return out

# ################################################################################################################################

    def _ack(self, sub_key:'str', msg_ids:'strlist', sequence_ids:'intlistnone') -> 'PendingAck':
        """ Writes one acknowledgement, in a commit of its own or shared with the other writes in progress.
        """
        out = new_pending_ack(sub_key, msg_ids, sequence_ids)
        self._writer.ack(out)

        return out

# ################################################################################################################################

    def record_attempt(self, message:'anydict') -> 'bool':
        """ Records the next push attempt of a fetched message before its request is sent and stores its number
        in the message. The attempt is committed through the writer, in a commit that confirms
        the generation of this server first, so a server that was replaced sends nothing. Returns False when the message
        has left the subscriber's queue in the meantime.
        """
        delivery_ids = self.record_attempts([message])

        out = message['delivery_id'] in delivery_ids
        return out

# ################################################################################################################################

    def record_attempts(self, messages:'anylist') -> 'intset':
        """ Records the next push attempt of each message of a batch, in one commit of the writer,
        under the same terms as record_attempt. Returns the delivery IDs of the messages still in the subscriber's queue.
        """
        out:'intset' = set()

        message_by_delivery_id:'anydict' = {}

        for message in messages:
            message_by_delivery_id[message['delivery_id']] = message

        delivery_ids = list(message_by_delivery_id)

        pending = new_pending_attempts(delivery_ids)
        self._writer.record_attempts(pending)

        for delivery_id, attempt in pending.attempts.items():
            message_by_delivery_id[delivery_id]['delivery_attempt'] = attempt
            out.add(delivery_id)

        return out

# ################################################################################################################################

    def ack_message(self, sub_key:'str', msg_id:'str') -> 'bool':
        """ Acknowledges a single message after successful processing.
        Returns True if no subscribers remain and the payload was dropped.
        """
        fully_delivered_count = self.ack_messages(sub_key, [msg_id])

        out = fully_delivered_count > 0
        return out

# ################################################################################################################################

    @staticmethod
    def _compute_time_since(iso_timestamp:'str', now:'datetime') -> 'str':

        # Parse the ISO timestamp into a datetime ..
        normalized_iso = iso_timestamp.replace('Z', '+00:00')
        timestamp = datetime.fromisoformat(normalized_iso)

        # .. strip tzinfo from both sides so subtraction always works ..
        if timestamp.tzinfo:
            timestamp_naive = timestamp.replace(tzinfo=None)
        else:
            timestamp_naive = timestamp

        if now.tzinfo:
            now_naive = now.replace(tzinfo=None)
        else:
            now_naive = now

        # .. compute the delta, clamping negative values to zero.
        delta = now_naive - timestamp_naive

        if delta.total_seconds() < 0:
            delta = timedelta(0)

        out = str(delta)
        return out

# ################################################################################################################################

    @staticmethod
    def _iso_to_ms(iso_timestamp:'str') -> 'int':
        """ Converts an ISO-8601 timestamp to milliseconds since the Unix epoch,
        treating timestamps without timezone information as UTC.
        """
        normalized_iso = iso_timestamp.replace('Z', '+00:00')
        timestamp = datetime.fromisoformat(normalized_iso)

        if not timestamp.tzinfo:
            timestamp = timestamp.replace(tzinfo=timezone.utc)

        milliseconds = datetime_to_ms(timestamp)

        out = int(milliseconds)
        return out

# ################################################################################################################################

    def _database_now_ms(self) -> 'int':
        """ Returns the time of the pub/sub database in milliseconds since the Unix epoch.
        """
        clock = self.clock

        out = clock.now_ms()
        return out

# ################################################################################################################################
# ################################################################################################################################
