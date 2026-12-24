# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The wellness services of the Events demo - the traffic of a member portal and of the bookings of classes,
# and the services that the rules over that traffic invoke. The importer deploys this file
# through the hot-deployment directory.

# Zato
from zato.server.demo_events.common import Company_Wellness, complete_minute, get_minute, log_firing, Name_Bookings, \
    Name_Members_Waiting, Name_Place_Offer, Name_Portal_Calls, Name_Portal_Release
from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, strdictlist

    any_ = any_
    strdictlist = strdictlist

# ################################################################################################################################
# ################################################################################################################################

# The locations of the company, the second of which has a release of the portal in progress while the portal is slow
_location_riverside = 'Riverside'
_location_hillside  = 'Hillside'

_locations = [_location_riverside, _location_hillside]

# The members that call the portal in each minute, in each location
_members_per_location = 12

# How long a call takes, in seconds - usually, over a poor connection and while the portal is slow
_duration_usual           = 0.4
_duration_poor_connection = 5.0
_duration_slow            = 3.0

# The minute in which one member has a poor connection, and the minutes in which the portal is slow
_poor_connection_minute = 4
_slow_minutes           = [10, 11, 12]

# The states of a release of the portal and the minutes in which they change
_release_in_progress    = 'in progress'
_release_done           = 'done'
_release_started_minute = 9
_release_done_minute    = 18

# The classes, each with the minute in which a member accepts the offer of a free place - within the time
# that the rule gives to the second class only
_acceptance_minutes = {
    'yoga-monday': 16,
    'pilates-friday': 10,
}

_status_booked   = 'booked'
_status_canceled = 'canceled'

_offer_sent     = 'sent'
_offer_accepted = 'accepted'

# How many members wait for a place, the minutes between which they do, the minutes of the cancellations
# and the minute of the offer
_waiting_members        = 3
_waiting_started_minute = 3
_waiting_ended_minute   = 19
_cancellation_minutes   = [5, 6, 7]
_offer_minute           = 8

# ################################################################################################################################
# ################################################################################################################################

def _get_portal_calls(location:'str', minute:'int') -> 'strdictlist':
    """ Returns the calls to the portal that the members of a location make in a minute.
    """
    # Our response to produce
    out:'strdictlist' = []

    if minute in _slow_minutes:
        duration = _duration_slow
    else:
        duration = _duration_usual

    for idx in range(_members_per_location):
        member = f'{location}-{idx + 1}'
        out.append({'location': location, 'member': member, 'duration': duration})

    if minute == _poor_connection_minute:
        out[0]['duration'] = _duration_poor_connection

    return out

# ################################################################################################################################

def _report_class(batch:'any_', class_id:'str', acceptance_minute:'int', minute:'int') -> 'None':
    """ Reports the bookings, the waiting members and the offers of one class in a minute.
    """
    batch.push(Name_Bookings, class_id=class_id, status=_status_booked)

    if minute in _cancellation_minutes:
        batch.push(Name_Bookings, class_id=class_id, status=_status_canceled)

    if minute == _waiting_started_minute:
        batch.incr(Name_Members_Waiting, _waiting_members, class_id=class_id)

    elif minute == _waiting_ended_minute:
        batch.decr(Name_Members_Waiting, _waiting_members, class_id=class_id)

    if minute == _offer_minute:
        batch.set(Name_Place_Offer, _offer_sent, class_id=class_id)

    elif minute == acceptance_minute:
        batch.set(Name_Place_Offer, _offer_accepted, class_id=class_id)

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports one minute of the traffic of the wellness company, invoked by a scheduler job.
    """
    name = 'demo.events.wellness.report-traffic'

    def handle(self) -> 'None':

        minute = get_minute(self.events, Company_Wellness)

        with self.events.batch() as batch:

            # Only one location receives a release while the portal is slow ..
            if minute == _release_started_minute:
                batch.set(Name_Portal_Release, _release_in_progress, location=_location_hillside)

            elif minute == _release_done_minute:
                batch.set(Name_Portal_Release, _release_done, location=_location_hillside)

            for location in _locations:

                # .. although each has a state of its releases from the beginning ..
                if minute == 0:
                    batch.set(Name_Portal_Release, _release_done, location=location)

                portal_calls = _get_portal_calls(location, minute)
                batch.push(Name_Portal_Calls, portal_calls)

            # .. the classes differ only in how soon the offer is accepted ..
            for class_id, acceptance_minute in _acceptance_minutes.items():
                _report_class(batch, class_id, acceptance_minute, minute)

            # .. and the next invocation reports the next minute.
            complete_minute(batch, Company_Wellness)

# ################################################################################################################################
# ################################################################################################################################

class CheckPortal(Service):
    """ Invoked when the portal is slow for many members of one location.
    """
    name = 'demo.events.wellness.check-portal'

    def handle(self) -> 'None':
        log_firing(self, 'Asked the administrators to check the portal')

# ################################################################################################################################
# ################################################################################################################################

class OfferPlaces(Service):
    """ Invoked when a class has free places that nobody takes while other members wait.
    """
    name = 'demo.events.wellness.offer-places'

    def handle(self) -> 'None':
        log_firing(self, 'Offered the free places to the other waiting members')

# ################################################################################################################################
# ################################################################################################################################
