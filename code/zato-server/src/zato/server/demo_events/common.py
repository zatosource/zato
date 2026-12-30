# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The names of the objects that the Events demo consists of, which the importer and the remover refer to them through.

# ################################################################################################################################
# ################################################################################################################################

# The file that the services are deployed from in the hot-deployment directory
Services_File_Name = 'demo_events_logistics.py'

# The file that the rules are deployed from in the pickup directory of rules
Rules_File_Name = 'demo_events.zrules'

# The scheduler job that invokes the service that reports the traffic
Job_Logistics = 'demo.events.logistics'

Job_Names = [Job_Logistics]

# The rules, as the file of rules names them
Rule_Invoice_Unresolved = 'Unresolved Peppol invoices'
Rule_Shipment_Lost      = 'Unconfirmed shipments'
Rule_Labels_Fail        = 'Courier label failures'
Rule_Late_Deliveries    = 'Courier delivery delays'

Rule_Names = [Rule_Invoice_Unresolved, Rule_Shipment_Lost, Rule_Labels_Fail, Rule_Late_Deliveries]

# The service that invokes in parallel the ones that report the traffic
Service_Report_Traffic   = 'demo.events.logistics.report-traffic'
Service_Report_Warehouse = 'demo.events.logistics.report-warehouse'
Service_Report_Invoice   = 'demo.events.logistics.report-invoice'
Service_Report_Shipment  = 'demo.events.logistics.report-shipment'
Service_Report_Courier   = 'demo.events.logistics.report-courier'
Service_Archive_Batches  = 'demo.events.logistics.archive-batches'

# The services that the rules invoke
Service_Escalate_Invoice = 'demo.events.logistics.escalate-invoice'
Service_Find_Shipment    = 'demo.events.logistics.find-shipment'
Service_Report_Labels    = 'demo.events.logistics.report-labels'
Service_Report_Delays    = 'demo.events.logistics.report-delays'

Service_Names = [
    Service_Report_Traffic,
    Service_Report_Warehouse,
    Service_Report_Invoice,
    Service_Report_Shipment,
    Service_Report_Courier,
    Service_Archive_Batches,
    Service_Escalate_Invoice,
    Service_Find_Shipment,
    Service_Report_Labels,
    Service_Report_Delays,
]

# The events and the values that the services report
Event_Names = [
    'logistics.labels',
    'logistics.deliveries',
    'logistics.invoices.sent',
    'logistics.invoice',
    'logistics.shipment',
    'logistics.production.batch',
    'logistics.warehouse.link',
    'logistics.invoice.escalations',
    'logistics.shipment.searches',
    'logistics.label.reports',
    'logistics.delay.inquiries',
]

# ################################################################################################################################
# ################################################################################################################################
