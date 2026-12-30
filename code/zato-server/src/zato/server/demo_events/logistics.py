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
from zato.server.demo_events import traffic
from zato.server.service import Bool, Int, Service

# ################################################################################################################################
# ################################################################################################################################

class ReportTraffic(Service):
    """ Reports everything that happens in the company with a new production batch, invoked by a scheduler job.
    """
    name = 'demo.events.logistics.report-traffic'

    def handle(self) -> 'None':

        # Each batch has the number after the previous one ..
        batch = self.events.get('logistics.production.batch')
        if batch is None:
            batch = 0

        batch += 1
        self.events.set('logistics.production.batch', batch)

        # .. its invoices and shipments are new, while the ones of earlier batches expire on their own ..
        warehouse = spawn(self.invoke, 'demo.events.logistics.report-warehouse')

        invoices = []
        shipments = []
        couriers = []

        for invoice in traffic.new_invoices(batch):
            invoices.append(spawn(self.invoke, 'demo.events.logistics.report-invoice', invoice))

        for shipment in traffic.new_shipments(batch):
            shipments.append(spawn(self.invoke, 'demo.events.logistics.report-shipment', shipment))

        for courier in traffic.get_current_couriers():
            couriers.append(spawn(self.invoke, 'demo.events.logistics.report-courier', courier))

        # .. everything is reported at the same time ..
        _ = joinall([warehouse, *invoices, *shipments, *couriers], raise_error=True)

        # .. and the response has the outcome of each invocation.
        self.response.payload = {
            'batch': batch,
            'warehouse': warehouse.value,
            'invoices': [task.value for task in invoices],
            'shipments': [task.value for task in shipments],
            'couriers': [task.value for task in couriers],
        }

# ################################################################################################################################
# ################################################################################################################################

class ReportWarehouse(Service):
    """ Reports the state of the connection to the warehouse.
    """
    name = 'demo.events.logistics.report-warehouse'

    def handle(self) -> 'None':

        states = traffic.get_link_states()

        for step in range(traffic.Steps):
            if step in states:
                self.events.set('logistics.warehouse.link', states[step], expiry=traffic.Link_Expiry)

            sleep(traffic.Step_Seconds)

        self.response.payload = {
            'warehouse': 'WH-01',
            'link': traffic.Link_Usual,
            'history': list(states.values()),
        }

# ################################################################################################################################
# ################################################################################################################################

class ReportInvoice(Service):
    """ Reports the states of one Peppol invoice.
    """
    name = 'demo.events.logistics.report-invoice'
    input = '-invoice', Bool('-is_unresolved')

    def handle(self) -> 'None':

        invoice = self.request.input.invoice or 'INV-100001'
        is_unresolved = self.request.input.is_unresolved or False
        states = traffic.get_invoice_states(is_unresolved)

        for step in range(traffic.Steps):
            if step in states:
                self.events.set('logistics.invoice', states[step], invoice=invoice, expiry=traffic.Order_Expiry)

                if states[step] == 'sent':
                    self.events.push('logistics.invoices.sent', invoice=invoice)

            sleep(traffic.Step_Seconds)

        history = list(states.values())

        self.response.payload = {
            'invoice': invoice,
            'network': 'Peppol',
            'status': history[-1],
            'history': history,
        }

# ################################################################################################################################
# ################################################################################################################################

class ReportShipment(Service):
    """ Reports the states of one shipment.
    """
    name = 'demo.events.logistics.report-shipment'
    input = '-shipment', Bool('-is_unconfirmed')

    def handle(self) -> 'None':

        shipment = self.request.input.shipment or 'SH-100001'
        is_unconfirmed = self.request.input.is_unconfirmed or False
        states = traffic.get_shipment_states(is_unconfirmed)

        for step in range(traffic.Steps):
            if step in states:
                self.events.set('logistics.shipment', states[step], shipment=shipment, expiry=traffic.Order_Expiry)

            sleep(traffic.Step_Seconds)

        history = list(states.values())

        self.response.payload = {
            'shipment': shipment,
            'warehouse': 'WH-01',
            'status': history[-1],
            'history': history,
        }

# ################################################################################################################################
# ################################################################################################################################

class ReportCourier(Service):
    """ Reports the labels and the deliveries of one courier.
    """
    name = 'demo.events.logistics.report-courier'
    input = '-courier', Int('-label_failures'), Int('-late_deliveries')

    def handle(self) -> 'None':

        courier = self.request.input.courier or 'GLX'
        label_failures = self.request.input.label_failures or traffic.Usual_Label_Failures
        late_deliveries = self.request.input.late_deliveries or traffic.Usual_Late_Deliveries

        labels = {'printed': 0, 'failed': 0}
        deliveries = {'on time': 0, 'late': 0}

        for _ in range(traffic.Steps):
            if traffic.has_parcel(courier):
                is_late = traffic.is_affected(late_deliveries)
                region = traffic.new_region()
                hours = traffic.new_delivery_hours(is_late)

                label = 'failed' if traffic.is_affected(label_failures) else 'printed'
                delivery = 'late' if is_late else 'on time'

                self.events.push('logistics.labels', courier=courier, status=label)
                self.events.push('logistics.deliveries', courier=courier, region=region, status=delivery, hours=hours)

                labels[label] += 1
                deliveries[delivery] += 1

            sleep(traffic.Step_Seconds)

        self.response.payload = {
            'courier': courier,
            'labels': labels,
            'deliveries': deliveries,
        }

# ################################################################################################################################
# ################################################################################################################################

class EscalateInvoice(Service):
    """ Invoked by a rule when an invoice remains unresolved although other invoices are sent.
    """
    name = 'demo.events.logistics.escalate-invoice'

    def handle(self) -> 'None':
        self.events.incr('logistics.invoice.escalations')
        self.logger.info('Asked the finance department to check the unresolved invoices')

        self.response.payload = {
            'department': 'Finance',
            'request': 'Check the unresolved invoices',
            'status': 'accepted',
        }

# ################################################################################################################################
# ################################################################################################################################

class FindShipment(Service):
    """ Invoked by a rule when the warehouse did not confirm a shipment.
    """
    name = 'demo.events.logistics.find-shipment'

    # The key of the rule is the shipment
    input = '-key'

    def handle(self) -> 'None':
        shipment = self.request.input.key or 'SH-100001'
        self.events.incr('logistics.shipment.searches')
        self.logger.info('Asked the warehouse to find shipment `%s`', shipment)

        self.response.payload = {
            'warehouse': 'WH-01',
            'request': 'Find the shipment',
            'shipment': shipment,
            'status': 'accepted',
        }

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

        self.response.payload = {
            'courier': courier,
            'request': 'Explain the label failures',
            'status': 'accepted',
        }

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

        self.response.payload = {
            'courier': courier,
            'request': 'Explain the late deliveries',
            'status': 'accepted',
        }

# ################################################################################################################################
# ################################################################################################################################
