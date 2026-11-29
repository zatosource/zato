# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Item 15.14 - faults that run together - several faults at their own levels at the same time, a fault during
# a failover of the database, and a fault during the drain of a backlog.

# gevent
from gevent import sleep, spawn

# Zato
from faults import Fault
from zato.common.test.pubsub_replication import kill_primary, promote_standby

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from pubsub_rest.traffic import Traffic
    from zato.common.test.pubsub_replication import ReplicatedDatabase
    from zato.common.typing_ import anylist, strset

    faultlevel  = tuple[Fault, int]
    faultlevels = list[faultlevel]

# ################################################################################################################################
# ################################################################################################################################

# How often the size of the backlog is checked while it builds up, in seconds
_backlog_check_seconds = 0.5

# ################################################################################################################################
# ################################################################################################################################

class CombinedFault(Fault):
    """ Several faults, each at its own level, applied and removed together.
    """

    def __init__(self, name:'str', parts:'faultlevels') -> 'None':
        self.name = name
        self.parts = parts

# ################################################################################################################################

    def is_complete(self) -> 'bool':
        out = all(fault.is_complete() for fault, _ in self.parts)
        return out

# ################################################################################################################################

    def start_baseline(self) -> 'None':
        for fault, _ in self.parts:
            fault.start_baseline()

# ################################################################################################################################

    def end_baseline(self) -> 'None':
        for fault, _ in self.parts:
            fault.end_baseline()

# ################################################################################################################################

    def apply(self, level:'int') -> 'None':

        # A part may learn how long it lasts only once it is applied at its level
        for fault, part_level in self.parts:
            fault.apply(part_level)
            self.min_duration = max(self.min_duration, fault.min_duration)

# ################################################################################################################################

    def remove(self) -> 'None':
        for fault, _ in reversed(self.parts):
            fault.remove()

# ################################################################################################################################
# ################################################################################################################################

class FailoverFault(Fault):
    """ A fault applied to the standby, after which the primary ends at once and the standby is promoted under the fault.
    """

    def __init__(self, name:'str', database:'ReplicatedDatabase', fault:'Fault', level:'int') -> 'None':
        self.name = name
        self.database = database
        self.fault = fault
        self.level = level

# ################################################################################################################################

    def start_baseline(self) -> 'None':
        self.fault.start_baseline()

# ################################################################################################################################

    def end_baseline(self) -> 'None':
        self.fault.end_baseline()

# ################################################################################################################################

    def apply(self, level:'int') -> 'None':
        self.fault.apply(self.level)
        kill_primary(self.database)
        _ = promote_standby(self.database)

# ################################################################################################################################

    def remove(self) -> 'None':
        self.fault.remove()

# ################################################################################################################################
# ################################################################################################################################

class BacklogDrainFault(Fault):
    """ The pull partners stop until a backlog of the given number of messages builds up and then resume,
    and the backlog drains under another fault.
    """

    def __init__(self, name:'str', traffic:'Traffic', fault:'Fault', level:'int', backlog_messages:'int') -> 'None':
        self.name = name
        self.traffic = traffic
        self.fault = fault
        self.level = level
        self.backlog_messages = backlog_messages
        self._greenlets:'anylist' = []

        # The messages of the backlog, taken once the partners resume, which the fault is complete without
        self._backlog:'strset' = set()
        self._has_resumed = False

# ################################################################################################################################

    def _get_backlog_size(self) -> 'int':
        with self.traffic.lock:
            out = len(self.traffic.unpulled_partner_msg_ids)
        return out

# ################################################################################################################################

    def is_complete(self) -> 'bool':
        """ The backlog drained once each message that it held at the moment the partners resumed was pulled.
        """
        if not self._has_resumed:
            return False

        with self.traffic.lock:
            self._backlog &= self.traffic.unpulled_partner_msg_ids

        out = not self._backlog
        return out

# ################################################################################################################################

    def start_baseline(self) -> 'None':
        self.fault.start_baseline()

# ################################################################################################################################

    def end_baseline(self) -> 'None':
        self.fault.end_baseline()

# ################################################################################################################################

    def _resume_partners(self) -> 'None':
        for sub_key in self.traffic.partner_sub_keys:
            self.traffic.paused_sub_keys.discard(sub_key)

# ################################################################################################################################

    def _resume_under_fault(self) -> 'None':

        while self._get_backlog_size() < self.backlog_messages:
            sleep(_backlog_check_seconds)

        self.fault.apply(self.level)

        with self.traffic.lock:
            self._backlog = set(self.traffic.unpulled_partner_msg_ids)

        self._has_resumed = True
        self._resume_partners()

# ################################################################################################################################

    def apply(self, level:'int') -> 'None':
        self.traffic.paused_sub_keys.update(self.traffic.partner_sub_keys)

        greenlet = spawn(self._resume_under_fault)
        self._greenlets.append(greenlet)

# ################################################################################################################################

    def remove(self) -> 'None':

        for greenlet in self._greenlets:
            greenlet.kill()

        self._greenlets = []
        self._resume_partners()
        self.fault.remove()

# ################################################################################################################################
# ################################################################################################################################
