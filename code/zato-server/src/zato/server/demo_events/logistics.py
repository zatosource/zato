# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The logistics services of the Events demo. The same 20 minutes of traffic repeat, and each rule fires once in them.

# Zato
from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

# The connection to the warehouse does not work for two minutes, during which no shipment is sent
Warehouse_Link = {0: 'up', 2: 'slow', 3: 'down', 4: 'reconnecting', 5: 'up', 18: 'busy', 19: 'maintenance'}
Not_Sent = [3, 4]

# The states of a shipment, one in each minute, until the warehouse receives it and since the warehouse confirmed it
Until_Sent      = ['picked', 'packed', 'sent']
Since_Confirmed = ['confirmed', 'in transit', 'at depot', 'out for delivery', 'delivered']

# One shipment is sent each minute and confirmed in the next one, except for these, which are confirmed later
Confirmed_Later = {'SH-00': 12, 'SH-02': 5, 'SH-06': 18}

# Only one of the parcel companies publishes the announcement of its delays
Announcements = {
    'Northern Parcels': {2: 'drafted', 6: 'reviewed', 11: 'rejected', 14: 'postponed'},
    'Coastal Express':  {5: 'withdrawn', 8: 'drafted', 10: 'reviewed', 12: 'approved', 14: 'published'},
}

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports one minute of the traffic of parcel companies and of a warehouse, invoked by a scheduler job.
    """
    name = 'demo.events.logistics.report-traffic'

    def handle(self) -> 'None':

        minutes = self.events.get('logistics.minutes')

        if minutes is None:
            minutes = 0

        minute = minutes % 20

        with self.events.batch() as batch:

            # The connection to the warehouse changes its state ..
            if minute in Warehouse_Link:
                batch.set('logistics.warehouse.link', Warehouse_Link[minute])

            # .. each shipment moves on to its next state ..
            for sent_in in range(20):

                if sent_in in Not_Sent:
                    continue

                shipment = f'SH-{sent_in:02}'
                confirmed_in = sent_in + 1

                if shipment in Confirmed_Later:
                    confirmed_in = Confirmed_Later[shipment]

                for idx, state in enumerate(Until_Sent, sent_in - 2):
                    if minute == idx % 20:
                        batch.set('logistics.shipment', state, shipment=shipment)

                for idx, state in enumerate(Since_Confirmed, confirmed_in):
                    if minute == idx % 20:
                        batch.set('logistics.shipment', state, shipment=shipment)

            # .. the parcel companies work on the announcements of their delays ..
            for company, states in Announcements.items():
                if minute in states:
                    batch.set('logistics.delay.announcement', states[minute], company=company)

            # .. most deliveries take place early, and the last ones are late ..
            count = 30 if minute < 9 else 4

            for company in ('Northern Parcels', 'Coastal Express'):
                for idx in range(count):

                    region = ('North', 'East', 'South', 'West')[idx % 4]
                    is_late = minute >= 17 or (minute == 4 and idx == 0)
                    status = 'late' if is_late else 'on time'

                    batch.push('logistics.deliveries', company=company, region=region, status=status)

            # .. and the next invocation reports the next minute.
            batch.incr('logistics.minutes')

# ################################################################################################################################
# ################################################################################################################################

class ReportDelays(Service):
    """ Invoked by a rule when the deliveries of one parcel company are late in several regions.
    """
    name = 'demo.events.logistics.report-delays'

    # The key of the rule is the company
    input = '-key'

    def handle(self) -> 'None':
        company = self.request.input.key or 'Northern Parcels'
        self.events.incr('logistics.delay.inquiries', company=company)
        self.logger.info('Asked `%s` about its delays', company)

# ################################################################################################################################
# ################################################################################################################################

class FindShipment(Service):
    """ Invoked by a rule when the warehouse did not confirm a shipment although the connection to it worked.
    """
    name = 'demo.events.logistics.find-shipment'

    # The key of the rule is the shipment
    input = '-key'

    def handle(self) -> 'None':
        shipment = self.request.input.key or 'SH-06'
        self.events.incr('logistics.shipment.searches', shipment=shipment)
        self.logger.info('Asked the warehouse to find shipment `%s`', shipment)

# ################################################################################################################################
# ################################################################################################################################
