# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The wellness services of the Events demo. The same 20 minutes of traffic repeat, and each rule fires once in them.

# Zato
from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

# Only one location receives a release of the portal while the portal is slow
Releases = {
    'Riverside': {0: 'done', 2: 'planned', 4: 'approved', 6: 'built', 8: 'postponed', 18: 'in progress'},
    'Hillside':  {0: 'done', 3: 'planned', 5: 'approved', 7: 'built', 9: 'in progress', 18: 'verified'},
}

# The classes differ in how soon a member accepts the offer of a free place
Offers = {
    'yoga-monday': {
        5: 'drafted', 7: 'approved', 8: 'sent', 9: 'delivered', 11: 'opened', 14: 'reminded', 16: 'accepted',
        17: 'confirmed', 19: 'closed',
    },
    'pilates-friday': {
        5: 'drafted', 7: 'approved', 8: 'sent', 9: 'delivered', 10: 'accepted', 12: 'confirmed', 15: 'closed',
    },
}

# How many members begin to wait for a place in each class, and how many stop waiting
Joined = {3: 2, 5: 1, 9: 3}
Left   = {12: 1, 16: 2, 19: 3}

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports one minute of the traffic of a member portal and of the bookings of classes, invoked by a scheduler job.
    """
    name = 'demo.events.wellness.report-traffic'

    def handle(self) -> 'None':

        minutes = self.events.get('wellness.minutes')

        if minutes is None:
            minutes = 0

        minute = minutes % 20

        with self.events.batch() as batch:

            # The release of the portal moves on to its next state in each location ..
            for location, states in Releases.items():

                if minute in states:
                    batch.set('wellness.portal.release', states[minute], location=location)

                # .. twelve members of each location call the portal, one of whom has a poor connection once ..
                for idx in range(12):

                    member = f'{location}-{idx + 1}'
                    duration = 3.0 if minute in (10, 11, 12) else 0.4

                    if minute == 4:
                        if idx == 0:
                            duration = 5.0

                    batch.push('wellness.portal.calls', location=location, member=member, duration=duration)

            # .. members book the classes, cancel them and wait for places in them ..
            for course, states in Offers.items():

                batch.push('wellness.bookings', course=course, status='booked')

                if minute in (5, 6, 7):
                    batch.push('wellness.bookings', course=course, status='canceled')

                if minute in Joined:
                    batch.incr('wellness.members.waiting', Joined[minute], course=course)

                if minute in Left:
                    batch.decr('wellness.members.waiting', Left[minute], course=course)

                # .. the offer of a free place moves on to its next state ..
                if minute in states:
                    batch.set('wellness.place.offer', states[minute], course=course)

            # .. and the next invocation reports the next minute.
            batch.incr('wellness.minutes')

# ################################################################################################################################
# ################################################################################################################################

class CheckPortal(Service):
    """ Invoked by a rule when the portal is slow for many members of one location.
    """
    name = 'demo.events.wellness.check-portal'

    # The key of the rule is the location
    input = '-key'

    def handle(self) -> 'None':
        location = self.request.input.key or 'Riverside'
        self.events.incr('wellness.portal.checks', location=location)
        self.logger.info('Asked the administrators to check the portal in `%s`', location)

# ################################################################################################################################
# ################################################################################################################################

class OfferPlaces(Service):
    """ Invoked by a rule when a class has free places that nobody takes while other members wait.
    """
    name = 'demo.events.wellness.offer-places'

    # The key of the rule is the class
    input = '-key'

    def handle(self) -> 'None':
        course = self.request.input.key or 'yoga-monday'
        self.events.incr('wellness.places.offered', course=course)
        self.logger.info('Offered the free places in `%s` to the other waiting members', course)

# ################################################################################################################################
# ################################################################################################################################
