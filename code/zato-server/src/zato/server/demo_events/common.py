# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The names of the objects that the Events demo consists of, which the importer and the remover refer to them through.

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

# The events and the values that the services report
Event_Names = [
    'demo_deliveries',
    'demo_delay_announced',
    'demo_shipment',
    'demo_warehouse_link',
    'demo_portal_calls',
    'demo_portal_release',
    'demo_bookings',
    'demo_members_waiting',
    'demo_place_offer',
    'demo_minutes',
    'demo_delay_inquiries',
    'demo_shipment_searches',
    'demo_portal_checks',
    'demo_places_offered',
]

# ################################################################################################################################
# ################################################################################################################################
