# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# One fault at one severity level during the production traffic of a server - a baseline, the fault, the recovery
# and an interval after it, which is checked as in the soak, followed by the account of every publication.
# Each phase ends on the event that it waits for, and its duration is an upper bound only.

# stdlib
import logging
from dataclasses import asdict, dataclass
from time import monotonic

# gevent
from gevent import sleep, spawn

# Zato
from fault_server import get_inherited_env
from pubsub_rest.latency import get_percentile
from pubsub_rest.monitor import Limits, Monitor
from pubsub_rest.runner import get_duration, run_for, start_cleanup_process, stop_cleanup_process

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from subprocess import Popen
    from expiration import ExpirationProbe
    from faults import Fault
    from process_faults import Scope
    from pubsub_rest.server import PubSubServer
    from pubsub_rest.traffic import Traffic
    from zato.common.typing_ import strlist, strset, strstrdict

    intpair = tuple[int, int]
    process = Popen[bytes]

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger('zato.test.pubsub_faults')

# ################################################################################################################################
# ################################################################################################################################

# How long the baseline and the checked interval last at least, which is the window over which a fault measures
# the rates of its resource and over which the rate of the traffic is compared with its limit, in seconds.
_min_window_seconds = 10

# The longest each phase may wait for its event before the run continues to the next phase, in seconds -
# the baseline for latencies of each kind, the fault for the traffic under it, the recovery for the delivery
# of the publications that the fault held up and the checked interval for latencies of each kind.
_max_baseline_seconds = 60
_max_fault_seconds = 300
_max_recovery_seconds = 300
_max_checked_seconds = 60

# How long the traffic may make no progress at all under a fault before the fault is known to stop it, in seconds.
_stall_seconds = 10

# How soon the publications pending at one moment are delivered once the server has delivered the backlog
# that a fault left, in seconds.
_caught_up_seconds = 5

# How long the backlog may take to drain once the API clients stop, and how often it is checked, in seconds.
_drain_seconds = 900
_drain_check_seconds = 1

# ################################################################################################################################
# ################################################################################################################################

class PendingDeliveries:
    """ The publications that were acknowledged to their API clients but not delivered yet at one moment -
    the partner messages not pulled and the broadcasts not pushed to each subscriber.
    """

    def __init__(self, traffic:'Traffic') -> 'None':
        self.traffic = traffic
        self.subscriber_count = len(traffic.broadcast_sub_keys)

        with traffic.lock:
            self.partner_msg_ids:'strset' = set(traffic.unpulled_partner_msg_ids)
            self.broadcast_keys:'strset' = set()

            for key in traffic.acknowledged_broadcast_keys:
                if traffic.pushed_broadcast_keys[key] < self.subscriber_count:
                    self.broadcast_keys.add(key)

# ################################################################################################################################

    def is_delivered(self) -> 'bool':
        """ Whether every one of the publications was delivered since.
        """
        traffic = self.traffic

        with traffic.lock:
            self.partner_msg_ids &= traffic.unpulled_partner_msg_ids

            undelivered:'strset' = set()

            for key in self.broadcast_keys:
                if traffic.pushed_broadcast_keys[key] < self.subscriber_count:
                    undelivered.add(key)

            self.broadcast_keys = undelivered

        out = not self.partner_msg_ids and not self.broadcast_keys
        return out

# ################################################################################################################################
# ################################################################################################################################

class Recovery:
    """ Decides when the server recovered from a fault - once the publications pending at one moment are delivered
    within the caught-up time of that moment and the publications made since that moment were acknowledged within
    the publish latency limit. The publications that the API clients make while the server delivers the backlog
    of a fault form a backlog of their own, and a database that recovers from a fault may still be slow to commit,
    so each round that does not meet both conditions is followed by a round that begins at the time of its check.
    """

    def __init__(self, traffic:'Traffic', limits:'Limits') -> 'None':
        self.traffic = traffic
        self.limits = limits
        self.rounds = 0
        self._take_pending()

# ################################################################################################################################

    def _take_pending(self) -> 'None':
        self.pending = PendingDeliveries(self.traffic)
        self.pending_since = monotonic()
        self.rounds += 1

# ################################################################################################################################

    def _is_publishing_steady(self) -> 'bool':
        """ Whether the p99 of the publish latency of the publications that began in this round is within its limit.
        """
        traffic = self.traffic

        with traffic.lock:
            latencies = [seconds for started, seconds in traffic.minute.publish_seconds if started >= self.pending_since]

        out = get_percentile(latencies) <= self.limits.publish_p99_seconds
        return out

# ################################################################################################################################

    def is_recovered(self) -> 'bool':
        """ Whether the publications pending at the latest moment were delivered within the caught-up time
        and the publications made since were acknowledged within the publish latency limit.
        """
        if not self.pending.is_delivered():
            return False

        if monotonic() - self.pending_since <= _caught_up_seconds:
            if self._is_publishing_steady():
                return True

        self._take_pending()
        return False

# ################################################################################################################################
# ################################################################################################################################

class FaultObservation:
    """ Decides when the traffic was observed under a fault - once the fault lasted its shortest time,
    did everything it does after it is applied and the expiration probe completed, the publications that the API
    clients make under the fault are delivered under it, or the traffic makes no progress for long enough
    to show that the fault stops it.
    """

    def __init__(self, fault:'Fault', traffic:'Traffic', probe:'ExpirationProbe | None') -> 'None':
        self.fault = fault
        self.traffic = traffic
        self.probe = probe

        self.applied_at = monotonic()

        # The count of publications from which those made under the fault are counted, once the fault is complete,
        # and the publications acknowledged by the time each publisher made one under the fault.
        self.published_mark = -1
        self.pending:'PendingDeliveries | None' = None

        # The last progress of the traffic, and when it was made.
        self.progress = -1
        self.progress_at = self.applied_at

# ################################################################################################################################

    def _read_progress(self) -> 'int':
        """ How many publications, pulls and pushes completed so far - the errors of the traffic are no progress.
        """
        traffic = self.traffic

        with traffic.lock:
            out = traffic.total_published + traffic.total_pulled + traffic.total_pushed

        return out

# ################################################################################################################################

    def _is_stalled(self, now:'float') -> 'bool':
        progress = self._read_progress()

        if progress != self.progress:
            self.progress = progress
            self.progress_at = now

        out = now - self.progress_at >= _stall_seconds
        return out

# ################################################################################################################################

    def _is_fault_complete(self, now:'float') -> 'bool':

        if now - self.applied_at < self.fault.min_duration:
            return False

        if not self.fault.is_complete():
            return False

        if self.probe:
            if not self.probe.is_done():
                return False

        return True

# ################################################################################################################################

    def is_observed(self) -> 'bool':
        now = monotonic()
        traffic = self.traffic

        # A fault that stops the traffic shows it once nothing moves, which the progress is followed for
        # from the moment the fault is applied ..
        is_stalled = self._is_stalled(now)

        if not self._is_fault_complete(now):
            return False

        if is_stalled:
            logger.info('Traffic made no progress for %ss under the fault', _stall_seconds)
            return True

        # .. a fault that lets it through shows how, once each publisher made one publication under it ..
        if self.published_mark < 0:
            with traffic.lock:
                self.published_mark = traffic.total_published

        if self.pending is None:

            with traffic.lock:
                published = traffic.total_published - self.published_mark

            if published < traffic.profile.publisher_count:
                return False

            self.pending = PendingDeliveries(traffic)

        # .. and each of the publications pending at that moment was delivered.
        out = self.pending.is_delivered()
        return out

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class FaultOutcome:
    """ The account of the publications of one run.
    """
    acknowledged_partner: 'int'
    acknowledged_broadcast: 'int'
    not_pulled: 'int'
    not_pushed: 'int'
    repeated_pushes: 'int'
    delivery_rows: 'int'
    publish_errors: 'int'
    drain_seconds: 'float'

# ################################################################################################################################
# ################################################################################################################################

class FaultRun:
    """ Runs the traffic of one server through the phases of one fault and accounts for every publication.
    """

    def __init__(
        self,
        server:'PubSubServer',
        label:'str',
        probes_expiration:'bool'=False,
        cleanup_env:'strstrdict | None'=None,
        ) -> 'None':

        self.server = server
        self.label = label

        self.traffic = server.get_traffic()

        self.monitor:'Monitor | None' = None
        self.cleanup:'process | None' = None
        self.outcome = FaultOutcome()

        # The variables that the cleanup process runs with in addition to those of the server,
        # and the scope of the server, which the cleanup process runs in as well, if the server runs in one.
        self.cleanup_env = cleanup_env
        self.scope:'Scope | None' = server.properties['scope']

        # Whether the cleanup process was still running at the end, and how many minutes were reported
        # by the time the recovery ended.
        self.is_cleanup_running = False
        self.recovered_report_count = 0

        # The expirations of the messages published during a fault of the clock of the server.
        self.probe:'ExpirationProbe | None' = None

        if probes_expiration:
            self.probe = server.properties['probe']

# ################################################################################################################################

    def get_cleanup_pid(self) -> 'int':
        cleanup = self.cleanup
        assert cleanup is not None, 'The cleanup process is not running'
        out = cleanup.pid
        return out

# ################################################################################################################################

    def _mark_fault_minute(self, elapsed:'float') -> 'None':
        """ The minutes that a fault or its recovery overlap report the latency and the errors without failing on them.
        """
        monitor = self.monitor
        assert monitor is not None

        monitor.is_minute_exempt = True
        monitor.allows_errors = True

# ################################################################################################################################

    def _apply_fault(self, fault:'Fault', level:'int') -> 'None':
        """ Applies a fault, marking each minute that its application overlaps, because a fault such as a restart
        of the database keeps the database unavailable for as long as it is being applied.
        """
        applying = spawn(fault.apply, level)

        # Each minute that ends while the fault is being applied reports what the fault caused ..
        while not applying.ready():
            self._mark_fault_minute(0)
            sleep(1)

        # .. and an exception raised by the fault propagates to the run.
        _ = applying.get()

# ################################################################################################################################

    def _get_missing(self) -> 'intpair':
        """ How many acknowledged partner messages were not pulled and how many acknowledged broadcasts
        were not pushed to every subscriber.
        """
        traffic = self.traffic
        subscriber_count = len(traffic.broadcast_sub_keys)

        with traffic.lock:
            not_pulled = len(traffic.unpulled_partner_msg_ids)

            not_pushed = 0
            for key in traffic.acknowledged_broadcast_keys:
                if traffic.pushed_broadcast_keys[key] < subscriber_count:
                    not_pushed += 1

        out = not_pulled, not_pushed
        return out

# ################################################################################################################################

    def _drain(self) -> 'None':
        """ Waits until every acknowledged publication was delivered and the queues are empty, or until the time runs out.
        """
        drain_seconds = get_duration('Zato_Test_Fault_Drain_Seconds', _drain_seconds)

        start = monotonic()
        deadline = start + drain_seconds

        while True:

            not_pulled, not_pushed = self._get_missing()
            delivery_rows = self.server.get_delivery_count()

            # Everything was delivered once nothing is missing and the queues are empty ..
            if not_pulled == 0:
                if not_pushed == 0:
                    if delivery_rows == 0:
                        break

            # .. or the time ran out, which the checks report.
            if monotonic() >= deadline:
                break

            sleep(_drain_check_seconds)

        traffic = self.traffic
        repeated_pushes = 0

        for count in traffic.pushed_broadcast_keys.values():
            repeated_pushes += count - len(traffic.broadcast_sub_keys)

        self.outcome.acknowledged_partner = traffic.acknowledged_partner_count
        self.outcome.acknowledged_broadcast = len(traffic.acknowledged_broadcast_keys)
        self.outcome.not_pulled = not_pulled
        self.outcome.not_pushed = not_pushed
        self.outcome.repeated_pushes = max(repeated_pushes, 0)
        self.outcome.delivery_rows = delivery_rows
        self.outcome.publish_errors = traffic.total_errors
        self.outcome.drain_seconds = round(monotonic() - start, 1)

# ################################################################################################################################

    def _start_cleanup(self) -> 'process':
        """ Starts the cleanup process, in the scope of the server if the server runs in one, with the preloaded
        libraries and the DNS server that the server inherits, so that both resolve the endpoint of a managed database.
        """
        cleanup_env = get_inherited_env()

        if self.cleanup_env:
            cleanup_env.update(self.cleanup_env)

        out = start_cleanup_process(cleanup_env)

        if self.scope:
            self.scope.add_pid(out.pid)

        return out

# ################################################################################################################################

    def _run_window(self, max_seconds:'int') -> 'float':
        """ Lets the traffic run until the window is long enough and contains enough latencies of each kind to be checked,
        and returns how long it ran.
        """
        monitor = self.monitor
        assert monitor is not None

        start = monotonic()

        def is_done() -> 'bool':
            if monotonic() - start < _min_window_seconds:
                return False
            out = monitor.has_checkable_interval()
            return out

        run_for(monitor, max_seconds, is_done=is_done)

        out = monotonic() - start
        return out

# ################################################################################################################################

    def run(self, fault:'Fault', level:'int') -> 'None':
        """ Runs the phases of one fault at one severity level, removing the fault even if a phase fails.
        """
        traffic = self.traffic
        probe = self.probe

        cleanup = self._start_cleanup()
        monitor = Monitor(self.server, traffic, Limits())

        self.cleanup = cleanup
        self.monitor = monitor

        try:
            traffic.start()
            monitor.start()

            # What the resource is without the fault, measured until the traffic is at its full rate ..
            fault.start_baseline()
            baseline_seconds = self._run_window(_max_baseline_seconds)
            fault.end_baseline()

            # .. the fault itself, removed in any case, until the traffic was observed under it ..
            try:
                self._apply_fault(fault, level)

                if probe:
                    probe.start()

                observation = FaultObservation(fault, traffic, probe)
                run_for(monitor, _max_fault_seconds, on_tick=self._mark_fault_minute, is_done=observation.is_observed)
                fault_seconds = monotonic() - observation.applied_at

            finally:
                fault.remove()

            # .. the recovery, until the backlog that the fault left and the backlogs formed while it was delivered
            # are delivered, during which the latency may still exceed its limits, and whose last minute ends with it,
            # so that the interval after it is checked on its own ..
            recovery_start = monotonic()
            recovery = Recovery(traffic, monitor.limits)

            run_for(monitor, _max_recovery_seconds, on_tick=self._mark_fault_minute, is_done=recovery.is_recovered)
            monitor.end_minute()

            recovery_seconds = monotonic() - recovery_start
            logger.info('%s -> recovered in %d round(s) of pending deliveries', self.label, recovery.rounds)
            self.recovered_report_count = len(monitor.reports)

            # .. the interval after it, checked in full ..
            checked_seconds = self._run_window(_max_checked_seconds)
            monitor.end_minute()

            if probe:
                probe.wait()

            logger.info('%s -> baseline %.1fs, fault %.1fs, recovery %.1fs, checked %.1fs', self.label,
                baseline_seconds, fault_seconds, recovery_seconds, checked_seconds)

            # .. and the account of every publication.
            traffic.stop_publishing()
            monitor.checks_rate = False
            self._drain()

            self.is_cleanup_running = cleanup.poll() is None

        finally:
            fault.remove()
            monitor.stop()
            traffic.stop()
            stop_cleanup_process(cleanup)

        logger.info('%s -> %s', self.label, asdict(self.outcome))

# ################################################################################################################################

    def check(self) -> 'None':
        """ Item 15.15 - nothing acknowledged is lost, the counts equal the raw rows, no process needed a restart,
        the server remains the active one and the latency returned to its limits once the fault was removed.
        """
        monitor = self.monitor
        assert monitor is not None

        outcome = self.outcome
        server = self.server

        assert outcome.not_pulled == 0, outcome
        assert outcome.not_pushed == 0, outcome
        assert outcome.delivery_rows == 0, outcome

        assert not server.get_count_mismatches(), server.get_count_mismatches()
        assert self.is_cleanup_running, 'The cleanup process stopped during the run'
        assert not server.is_replaced(), 'The server was replaced during the run'

        # At least one minute after the recovery is checked in full ..
        checked:'strlist' = []

        for report in monitor.reports[self.recovered_report_count:]:
            if not report.is_exempt:
                checked.append(report.since_start)

        assert checked, 'No minute after the recovery was checked in full'

        # .. no minute failed, apart from the exempt ones, which report what the fault caused ..
        assert not monitor.get_failures(), monitor.get_failures()

        # .. and the messages published during a fault of the clock expired on time.
        probe = self.probe

        if probe:
            probe.check()

# ################################################################################################################################
# ################################################################################################################################
