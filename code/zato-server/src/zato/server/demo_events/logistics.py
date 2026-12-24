# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The logistics services of the Events demo - the traffic of parcel companies and of a warehouse, and the services
# that the rules over that traffic invoke. The importer deploys this file through the hot-deployment directory.

# Zato
from zato.server.demo_events.common import Company_Logistics, complete_minute, Cycle_Minutes, get_minute, log_firing, \
    Name_Delay_Announced, Name_Deliveries, Name_Shipment, Name_Warehouse_Link
from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, strdictlist

    any_ = any_
    strdictlist = strdictlist

# ################################################################################################################################
# ################################################################################################################################

# The parcel companies, each with whether it announced its delays
_parcel_companies = {
    'Northern Parcels': False,
    'Coastal Express': True,
}

_regions = ['North', 'East', 'South', 'West']

_status_on_time = 'on time'
_status_late    = 'late'

# Most deliveries of a cycle are made in its first minutes, and fewer afterwards
_busy_minutes          = 9
_deliveries_when_busy  = 30
_deliveries_when_quiet = 4

# The minute with one late delivery in one region, and the first of the minutes in which every delivery is late
_single_late_minute = 4
_all_late_minute    = 17

# The states of a shipment and of the connection to the warehouse
_state_sent      = 'sent'
_state_confirmed = 'confirmed'
_state_up        = 'up'
_state_down      = 'down'

# The connection to the warehouse does not work between these minutes, and no shipment is sent then
_link_down_minute = 3
_link_up_minute   = 5

# The connection works at the beginning of a cycle and again after its outage
_link_up_minutes = [0, _link_up_minute]

# One shipment is sent in each minute and confirmed in the next one, with these exceptions. The outage delays
# the confirmations of the first two, and the last one is lost and found later.
_confirmation_minutes = {
    0: 12,
    2: 5,
    6: 18,
}

# ################################################################################################################################
# ################################################################################################################################

def _is_link_down(minute:'int') -> 'bool':
    out = _link_down_minute <= minute < _link_up_minute
    return out

# ################################################################################################################################

def _get_shipment_id(sent_minute:'int') -> 'str':
    """ Returns the id of the shipment that is sent in a minute, the same in each cycle.
    """
    out = f'SH-{sent_minute:02}'
    return out

# ################################################################################################################################

def _get_deliveries(company:'str', minute:'int') -> 'strdictlist':
    """ Returns the deliveries that a parcel company makes in a minute.
    """
    # Our response to produce
    out:'strdictlist' = []

    if minute < _busy_minutes:
        count = _deliveries_when_busy
    else:
        count = _deliveries_when_quiet

    for idx in range(count):

        if minute >= _all_late_minute:
            status = _status_late
        else:
            status = _status_on_time

        region = _regions[idx % len(_regions)]
        out.append({'company': company, 'region': region, 'status': status})

    if minute == _single_late_minute:
        out[0]['status'] = _status_late

    return out

# ################################################################################################################################

def _report_shipments(batch:'any_', minute:'int') -> 'None':
    """ Sends the shipment of a minute and confirms the earlier ones that are due in it.
    """
    for sent_minute in range(Cycle_Minutes):

        if _is_link_down(sent_minute):
            continue

        if sent_minute in _confirmation_minutes:
            confirmation_minute = _confirmation_minutes[sent_minute]
        else:
            confirmation_minute = (sent_minute + 1) % Cycle_Minutes

        shipment_id = _get_shipment_id(sent_minute)

        if minute == sent_minute:
            batch.set(Name_Shipment, _state_sent, shipment=shipment_id)

        elif minute == confirmation_minute:
            batch.set(Name_Shipment, _state_confirmed, shipment=shipment_id)

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports one minute of the traffic of the logistics company, invoked by a scheduler job.
    """
    name = 'demo.events.logistics.report-traffic'

    def handle(self) -> 'None':

        minute = get_minute(self.events, Company_Logistics)

        with self.events.batch() as batch:

            # The connection fails once in a cycle ..
            if minute in _link_up_minutes:
                batch.set(Name_Warehouse_Link, _state_up)

            elif minute == _link_down_minute:
                batch.set(Name_Warehouse_Link, _state_down)

            _report_shipments(batch, minute)

            # .. each parcel company makes the same deliveries, and only one of them announced its delays ..
            for company, is_announced in _parcel_companies.items():

                if minute == 0:
                    batch.set(Name_Delay_Announced, is_announced, company=company)

                deliveries = _get_deliveries(company, minute)
                batch.push(Name_Deliveries, deliveries)

            # .. and the next invocation reports the next minute.
            complete_minute(batch, Company_Logistics)

# ################################################################################################################################
# ################################################################################################################################

class ReportDelays(Service):
    """ Invoked when the deliveries of one parcel company are late in several regions.
    """
    name = 'demo.events.logistics.report-delays'

    def handle(self) -> 'None':
        log_firing(self, 'Asked the parcel company about its delays')

# ################################################################################################################################
# ################################################################################################################################

class FindShipment(Service):
    """ Invoked when the warehouse did not confirm a shipment although the connection to it worked.
    """
    name = 'demo.events.logistics.find-shipment'

    def handle(self) -> 'None':
        log_firing(self, 'Asked the warehouse to find the shipment')

# ################################################################################################################################
# ################################################################################################################################
