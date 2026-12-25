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

# The minute in which a member accepts the offer of a free place in each class
Accepted_In = {'yoga-monday': 16, 'pilates-friday': 10}

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports one minute of the traffic of a member portal and of the bookings of classes, invoked by a scheduler job.
    """
    name = 'demo.events.wellness.report-traffic'

    def handle(self) -> 'None':

        minutes = self.events.get('demo_minutes', company='wellness')

        if minutes is None:
            minutes = 0

        minute = minutes % 20

        with self.events.batch() as batch:

            # Only one location receives a release of the portal while the portal is slow ..
            if minute == 0:
                batch.set('demo_portal_release', 'done', location='Riverside')
                batch.set('demo_portal_release', 'done', location='Hillside')

            if minute == 9:
                batch.set('demo_portal_release', 'in progress', location='Hillside')

            if minute == 18:
                batch.set('demo_portal_release', 'done', location='Hillside')

            # .. twelve members of each location call the portal, one of whom has a poor connection once ..
            for location in ('Riverside', 'Hillside'):
                for idx in range(12):

                    member = f'{location}-{idx + 1}'
                    duration = 3.0 if minute in (10, 11, 12) else 0.4

                    if minute == 4:
                        if idx == 0:
                            duration = 5.0

                    batch.push('demo_portal_calls', location=location, member=member, duration=duration)

            # .. the classes differ only in how soon the offer of a free place is accepted ..
            for class_id, accepted_in in Accepted_In.items():

                batch.push('demo_bookings', class_id=class_id, status='booked')

                if minute in (5, 6, 7):
                    batch.push('demo_bookings', class_id=class_id, status='canceled')

                if minute == 3:
                    batch.incr('demo_members_waiting', 3, class_id=class_id)

                elif minute == 19:
                    batch.decr('demo_members_waiting', 3, class_id=class_id)

                if minute == 8:
                    batch.set('demo_place_offer', 'sent', class_id=class_id)

                elif minute == accepted_in:
                    batch.set('demo_place_offer', 'accepted', class_id=class_id)

            # .. and the next invocation reports the next minute.
            batch.incr('demo_minutes', company='wellness')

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
        self.events.incr('demo_portal_checks', location=location)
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
        class_id = self.request.input.key or 'yoga-monday'
        self.events.incr('demo_places_offered', class_id=class_id)
        self.logger.info('Offered the free places in `%s` to the other waiting members', class_id)

# ################################################################################################################################
# ################################################################################################################################
