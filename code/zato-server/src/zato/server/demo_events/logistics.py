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

# One shipment is sent each minute and confirmed in the next one, except for these, which are confirmed later
Confirmed_Later = {5: 'SH-02', 12: 'SH-00', 18: 'SH-06'}

# The minutes in which the shipment of the previous minute is not confirmed
Not_Confirmed = [1, 3, 4, 5, 7]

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

            # The connection to the warehouse does not work for two minutes ..
            if minute in (0, 5):
                batch.set('logistics.warehouse.link', 'up')

            elif minute == 3:
                batch.set('logistics.warehouse.link', 'down')

            # .. during which no shipment is sent ..
            if minute not in (3, 4):
                batch.set('logistics.shipment', 'sent', shipment=f'SH-{minute:02}')

            if minute not in Not_Confirmed:
                previous_minute = (minute - 1) % 20
                batch.set('logistics.shipment', 'confirmed', shipment=f'SH-{previous_minute:02}')

            if minute in Confirmed_Later:
                batch.set('logistics.shipment', 'confirmed', shipment=Confirmed_Later[minute])

            # .. only one of the parcel companies announces its delays ..
            if minute == 0:
                batch.set('logistics.delay.announced', False, company='Northern Parcels')
                batch.set('logistics.delay.announced', True, company='Coastal Express')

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
