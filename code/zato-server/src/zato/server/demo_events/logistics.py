# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The services of the Events demo, which report the logistics of a manufacturing company.
# Each invoice, shipment and courier is reported by an invocation of its own and all of them run in parallel.

# gevent
from gevent import joinall, sleep, spawn

# Zato
from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

# Each invocation makes this many steps with a delay after each one, which is 3 seconds in total
Steps = 10
Step_Seconds = 0.3

# What changes in which step
Warehouse_Link = {0: 'up', 1: 'slow', 2: 'busy', 3: 'up', 9: 'maintenance'}
Resolved       = {0: 'issued', 1: 'sent', 2: 'unresolved', 4: 'resolved'}
Unresolved     = {0: 'issued', 1: 'sent', 3: 'unresolved'}
Confirmed      = {0: 'picked', 1: 'packed', 2: 'sent', 3: 'confirmed', 5: 'in transit', 7: 'at depot', 9: 'delivered'}
Lost           = {0: 'picked', 1: 'packed', 3: 'sent', 9: 'confirmed'}

Invoices  = {'INV-2041': Resolved, 'INV-2042': Unresolved, 'INV-2043': Resolved, 'INV-2044': Resolved, 'INV-2045': Resolved}
Shipments = {'SH-0417': Confirmed, 'SH-0418': Confirmed, 'SH-0419': Lost, 'SH-0420': Confirmed, 'SH-0421': Confirmed}

# The step from which the labels of a courier fail, if they do
Couriers = {'DHX': None, 'DPX': None, 'GLX': 4, 'UPX': None}
Regions  = ['North', 'East', 'South', 'West']

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports everything that happens in the company, invoked by a scheduler job.
    """
    name = 'demo.events.logistics.report-traffic'

    def handle(self) -> 'None':

        tasks = [spawn(self.invoke, 'demo.events.logistics.report-warehouse')]

        for invoice in Invoices:
            tasks.append(spawn(self.invoke, 'demo.events.logistics.report-invoice', {'invoice': invoice}))

        for shipment in Shipments:
            tasks.append(spawn(self.invoke, 'demo.events.logistics.report-shipment', {'shipment': shipment}))

        for courier in Couriers:
            tasks.append(spawn(self.invoke, 'demo.events.logistics.report-courier', {'courier': courier}))

        _ = joinall(tasks, raise_error=True)

# ################################################################################################################################
# ################################################################################################################################

class ReportWarehouse(Service):
    """ Reports the state of the connection to the warehouse.
    """
    name = 'demo.events.logistics.report-warehouse'

    def handle(self) -> 'None':

        for step in range(Steps):
            if step in Warehouse_Link:
                self.events.set('logistics.warehouse.link', Warehouse_Link[step])

            sleep(Step_Seconds)

# ################################################################################################################################
# ################################################################################################################################

class ReportInvoice(Service):
    """ Reports the states of one Peppol invoice.
    """
    name = 'demo.events.logistics.report-invoice'
    input = '-invoice'

    def handle(self) -> 'None':

        invoice = self.request.input.invoice or 'INV-2042'
        states = Invoices[invoice]

        for step in range(Steps):
            if step in states:
                self.events.set('logistics.invoice', states[step], invoice=invoice)

                if states[step] == 'sent':
                    self.events.push('logistics.invoices.sent', invoice=invoice)

            sleep(Step_Seconds)

# ################################################################################################################################
# ################################################################################################################################

class ReportShipment(Service):
    """ Reports the states of one shipment.
    """
    name = 'demo.events.logistics.report-shipment'
    input = '-shipment'

    def handle(self) -> 'None':

        shipment = self.request.input.shipment or 'SH-0419'
        states = Shipments[shipment]

        for step in range(Steps):
            if step in states:
                self.events.set('logistics.shipment', states[step], shipment=shipment)

            sleep(Step_Seconds)

# ################################################################################################################################
# ################################################################################################################################

class ReportCourier(Service):
    """ Reports the labels and the deliveries of one courier.
    """
    name = 'demo.events.logistics.report-courier'
    input = '-courier'

    def handle(self) -> 'None':

        courier = self.request.input.courier or 'GLX'
        fails_from = Couriers[courier]

        for step in range(Steps):
            region = Regions[step % 4]
            is_failing = fails_from is not None and step >= fails_from

            label = 'failed' if is_failing else 'printed'
            delivery = 'late' if is_failing else 'on time'

            self.events.push('logistics.labels', courier=courier, status=label)
            self.events.push('logistics.deliveries', courier=courier, region=region, status=delivery, hours=20 + step)

            sleep(Step_Seconds)

# ################################################################################################################################
# ################################################################################################################################

class EscalateInvoice(Service):
    """ Invoked by a rule when an invoice remains unresolved although other invoices are sent.
    """
    name = 'demo.events.logistics.escalate-invoice'

    def handle(self) -> 'None':
        self.events.incr('logistics.invoice.escalations')
        self.logger.info('Asked the finance department to check the unresolved invoices')

# ################################################################################################################################
# ################################################################################################################################

class FindShipment(Service):
    """ Invoked by a rule when the warehouse did not confirm a shipment.
    """
    name = 'demo.events.logistics.find-shipment'

    # The key of the rule is the shipment
    input = '-key'

    def handle(self) -> 'None':
        shipment = self.request.input.key or 'SH-0419'
        self.events.incr('logistics.shipment.searches', shipment=shipment)
        self.logger.info('Asked the warehouse to find shipment `%s`', shipment)

# ################################################################################################################################
# ################################################################################################################################

class ReportLabels(Service):
    """ Invoked by a rule when the labels of one courier fail.
    """
    name = 'demo.events.logistics.report-labels'

    # The key of the rule is the courier
    input = '-key'

    def handle(self) -> 'None':
        courier = self.request.input.key or 'GLX'
        self.events.incr('logistics.label.reports', courier=courier)
        self.logger.info('Asked `%s` about its labels', courier)

# ################################################################################################################################
# ################################################################################################################################

class ReportDelays(Service):
    """ Invoked by a rule when the deliveries of one courier are late.
    """
    name = 'demo.events.logistics.report-delays'

    # The key of the rule is the courier
    input = '-key'

    def handle(self) -> 'None':
        courier = self.request.input.key or 'GLX'
        self.events.incr('logistics.delay.inquiries', courier=courier)
        self.logger.info('Asked `%s` about its delays', courier)

# ################################################################################################################################
# ################################################################################################################################
