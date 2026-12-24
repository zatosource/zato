# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The names of the objects that the Events demo consists of and the cycle in which its services report traffic.
# The importer, the remover and the deployed services all refer to the objects through these names.

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

    any_ = any_

# ################################################################################################################################
# ################################################################################################################################

# The files that the services are deployed from in the hot-deployment directory
Logistics_Services_File_Name = 'demo_events_logistics.py'
Wellness_Services_File_Name  = 'demo_events_wellness.py'

# The file that the rules are deployed from in the pickup directory of rules
Rules_File_Name = 'demo_events.zrules'

# The scheduler jobs, one for each company
Job_Logistics = 'demo.events.logistics'
Job_Wellness  = 'demo.events.wellness'

Job_Names = [Job_Logistics, Job_Wellness]

# The rules, as the file of rules names them
Rule_Late_Deliveries = 'Deliveries late in several regions'
Rule_Shipment_Lost   = 'Shipment lost'
Rule_Slow_Portal     = 'Portal slow for many members'
Rule_Free_Places     = 'Free places that nobody takes'

Rule_Names = [Rule_Late_Deliveries, Rule_Shipment_Lost, Rule_Slow_Portal, Rule_Free_Places]

# The services that report the traffic of the companies
Service_Logistics_Traffic = 'demo.events.logistics.report-traffic'
Service_Wellness_Traffic  = 'demo.events.wellness.report-traffic'

# The services that the rules invoke
Service_Report_Delays = 'demo.events.logistics.report-delays'
Service_Find_Shipment = 'demo.events.logistics.find-shipment'
Service_Check_Portal  = 'demo.events.wellness.check-portal'
Service_Offer_Places  = 'demo.events.wellness.offer-places'

Service_Names = [
    Service_Logistics_Traffic,
    Service_Wellness_Traffic,
    Service_Report_Delays,
    Service_Find_Shipment,
    Service_Check_Portal,
    Service_Offer_Places,
]

# The events and the values of the logistics company
Name_Deliveries      = 'demo_deliveries'
Name_Delay_Announced = 'demo_delay_announced'
Name_Shipment        = 'demo_shipment'
Name_Warehouse_Link  = 'demo_warehouse_link'

# The events and the values of the wellness company
Name_Portal_Calls    = 'demo_portal_calls'
Name_Portal_Release  = 'demo_portal_release'
Name_Bookings        = 'demo_bookings'
Name_Members_Waiting = 'demo_members_waiting'
Name_Place_Offer     = 'demo_place_offer'

# The number of minutes that a company has reported so far
Name_Minutes = 'demo_minutes'

Event_Names = [
    Name_Deliveries,
    Name_Delay_Announced,
    Name_Shipment,
    Name_Warehouse_Link,
    Name_Portal_Calls,
    Name_Portal_Release,
    Name_Bookings,
    Name_Members_Waiting,
    Name_Place_Offer,
    Name_Minutes,
]

# The companies, as the keys of the numbers of their minutes
Company_Logistics = 'logistics'
Company_Wellness  = 'wellness'

# The length of the cycle. Each invocation of a service that reports traffic reports one minute of it.
Cycle_Minutes = 20

# ################################################################################################################################
# ################################################################################################################################

def get_minute(events:'any_', company:'str') -> 'int':
    """ Returns the minute of the cycle that a company reports now, from 0 to 19.
    """
    minutes = events.get(Name_Minutes, company=company)

    # A company that has not reported anything is at the beginning of the cycle
    if minutes is None:
        minutes = 0

    out = minutes % Cycle_Minutes
    return out

# ################################################################################################################################

def complete_minute(batch:'any_', company:'str') -> 'None':
    """ Counts a minute as reported, in the same call that reports its traffic.
    """
    batch.incr(Name_Minutes, company=company)

# ################################################################################################################################

def log_firing(service:'any_', text:'str') -> 'None':
    """ Writes to the log what a service did about a firing that a rule invoked it with.
    """
    firing = service.request.payload
    service.logger.info('%s -> rule `%s`, key `%s`, values %s', text, firing['rule'], firing['key'], firing['values'])

# ################################################################################################################################
# ################################################################################################################################
