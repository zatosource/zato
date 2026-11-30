# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from time import monotonic

# Zato
from pubsub_rest.monitor import Limits
from pubsub_rest.runner import get_duration, run_for
from pubsub_rest.suite import TrafficRun
from zato.common.test.perf_report import report_result, start_measurement

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from pubsub_rest.monitor import Monitor
    from pubsub_rest.server import PubSubServer
    from pubsub_rest.traffic import Traffic
    from zato.common.typing_ import floatlist, strlist

# ################################################################################################################################
# ################################################################################################################################

# How long the suite runs, in seconds, unless Zato_Test_Peaks_Seconds says otherwise - two peaks.
_peaks_seconds = 20 * 60

# Each cycle is this long and its peak starts at this offset and lasts this long, in seconds.
_cycle_seconds = 10 * 60
_peak_offset_seconds = 2 * 60
_peak_seconds = 60

# How many times the steady rate a peak publishes at.
_peak_factor = 10

# How long the backlog of a peak may take to drain once the peak is over, in seconds.
_max_drain_seconds = 5 * 60

# The backlog counts as drained once the deliveries expected at one moment are all delivered within this time
# of that moment, in seconds. The publications made while the backlog of a peak drains form a backlog of their own,
# so each moment whose deliveries take longer is followed by the moment at which they were delivered.
_caught_up_seconds = 5

# How long the remaining backlog may take to drain after the API clients stop, in seconds.
_final_drain_seconds = 600

# ################################################################################################################################
# ################################################################################################################################

class _PeakSchedule:
    """ Raises the rate for the peak of each cycle, lowers it afterwards and measures how long each backlog took to drain.
    """
    def __init__(self, traffic:'Traffic', monitor:'Monitor') -> 'None':
        self.traffic = traffic
        self.monitor = monitor
        self.steady_rate = traffic.rate

        self.is_peak = False
        self.is_draining = False
        self.drain_started = 0.0
        self.drain_target = 0
        self.drain_target_since = 0.0

        self.drain_seconds:'floatlist' = []
        self.failures:'strlist' = []

    def on_tick(self, elapsed:'float') -> 'None':

        position = elapsed % _cycle_seconds
        in_peak = _peak_offset_seconds <= position < _peak_offset_seconds + _peak_seconds

        # The peak begins ..
        if in_peak and not self.is_peak:
            self.is_peak = True
            self.traffic.set_rate(self.steady_rate * _peak_factor)

        # .. the peak ends and its backlog starts to drain ..
        elif self.is_peak and not in_peak:
            self.is_peak = False
            self.is_draining = True
            self.drain_started = monotonic()
            self.traffic.set_rate(self.steady_rate)
            self._take_drain_target()

        # .. and once it drained, the steady limits apply again ..
        if self.is_draining:

            now = monotonic()
            draining_for = now - self.drain_started

            if self.traffic.delivered() >= self.drain_target:
                if now - self.drain_target_since <= _caught_up_seconds:
                    self.is_draining = False
                    self.drain_seconds.append(draining_for)
                else:
                    self._take_drain_target()

            elif draining_for > _max_drain_seconds:
                self.is_draining = False
                self.failures.append(f'Backlog of {self.traffic.get_backlog()} not drained in {_max_drain_seconds}s')

        # .. so that each minute with any part of an overload in it is not held to the limits of the steady traffic.
        if self.is_peak or self.is_draining:
            self.monitor.is_minute_exempt = True

    def _take_drain_target(self) -> 'None':
        """ Notes the deliveries expected so far, which the backlog drained once they are all delivered.
        """
        self.drain_target = self.traffic.expected_deliveries()
        self.drain_target_since = monotonic()

# ################################################################################################################################
# ################################################################################################################################

def test_peaks(server:'PubSubServer') -> 'None':
    """ Bursts of ten times the steady rate, one minute long, every ten minutes. Each backlog must drain
    within a fixed bound, after which the steady traffic is within its limits again.
    """
    duration = get_duration('Zato_Test_Peaks_Seconds', _peaks_seconds)

    measurement = start_measurement(server.get_client(), server.get_database())
    run = TrafficRun(server, Limits())
    schedule = _PeakSchedule(run.traffic, run.monitor)

    try:
        run.start()
        run_for(run.monitor, duration, schedule.on_tick)
        drained_seconds = run.drain(_final_drain_seconds)

    finally:
        run.stop()

    figures = run.get_figures({
        'duration_seconds': duration,
        'peak_drain_seconds': schedule.drain_seconds,
        'drain_seconds': drained_seconds,
    })
    _ = report_result(measurement, 'pubsub-peaks', figures)

    monitor = run.monitor

    assert not monitor.is_disk_low, 'The run stopped because the disk ran low'
    assert schedule.drain_seconds, 'No peak completed'
    assert not schedule.failures, schedule.failures
    assert not monitor.get_failures(), monitor.get_failures()
    assert not server.get_count_mismatches(), server.get_count_mismatches()

# ################################################################################################################################
# ################################################################################################################################
