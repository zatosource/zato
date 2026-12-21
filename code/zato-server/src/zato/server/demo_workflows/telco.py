# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The telecommunications services of the Workflows demo - the intake of broadband orders, SIM swaps and port-out
# requests, and the steps of the workflows that call inventory, provisioning, billing, the number portability
# clearinghouse, the fraud system and the notifications to customers. The importer deploys this file through
# the hot-deployment directory.

# stdlib
from datetime import date, timedelta

# Zato
from zato.server.demo_workflows.common import code_of, new_id
from zato.server.service import Int, Service

# ################################################################################################################################
# ################################################################################################################################

# The access nodes that serve the addresses of the orders, the line cards of each node and the ports of each card
_access_nodes = ['OLT-PHL-04', 'OLT-PHL-11', 'OLT-CAM-02', 'OLT-NWK-07']
_cards_per_node = 8
_ports_per_card = 16

# The number of days from the start of billing to the first invoice
_first_invoice_days = 30

# ################################################################################################################################
# ################################################################################################################################

class PlaceOrder(Service):
    """ Accepts a broadband order of a customer for the address and the plan given.
    """
    name = 'demo.telco.crm.place-order'

    input = 'customer_id', 'address', 'plan'
    output = 'order_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.order_id = new_id('BBO-')
        self.response.payload.status = 'accepted'

# ################################################################################################################################

class ReservePort(Service):
    """ Reserves a port on the access node that serves the address of an order.
    """
    name = 'demo.telco.inventory.reserve-port'

    input = 'order_id', 'address'
    output = 'port_id', 'access_node'

    def handle(self) -> 'None':

        # The address decides the access node ..
        address_code = code_of(self.request.input.address)
        node_index = address_code % len(_access_nodes)
        access_node = _access_nodes[node_index]

        # .. and the order decides the card and the port on it.
        order_code = code_of(self.request.input.order_id)
        card = order_code % _cards_per_node + 1
        port = order_code % _ports_per_card + 1

        self.response.payload.port_id = f'{access_node}/{card}/{port}'
        self.response.payload.access_node = access_node

# ################################################################################################################################

class RequestActivation(Service):
    """ Requests the activation of the line of an order on its reserved port.
    """
    name = 'demo.telco.provisioning.request-activation'

    input = 'order_id', 'port_id'
    output = 'activation_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.activation_id = new_id('ACT-')
        self.response.payload.status = 'requested'

# ################################################################################################################################

class RetryActivation(Service):
    """ Requests the activation of the line of an order once more, after the first request did not activate it in time.
    """
    name = 'demo.telco.provisioning.retry-activation'

    input = 'order_id', 'port_id'
    output = 'activation_id', 'status', Int('attempt')

    def handle(self) -> 'None':
        self.response.payload.activation_id = new_id('ACT-')
        self.response.payload.status = 'requested'
        self.response.payload.attempt = 2

# ################################################################################################################################

class StartBilling(Service):
    """ Opens the billing account of an order and returns the date of its first invoice.
    """
    name = 'demo.telco.billing.start-billing'

    input = 'order_id', 'plan'
    output = 'billing_account', 'first_invoice_date'

    def handle(self) -> 'None':

        first_invoice_date = date.today() + timedelta(days=_first_invoice_days)

        self.response.payload.billing_account = new_id('BA-')
        self.response.payload.first_invoice_date = first_invoice_date.isoformat()

# ################################################################################################################################

class SendOrderCompleted(Service):
    """ Tells the customer that the line of the order is active.
    """
    name = 'demo.telco.notifications.send-order-completed'

    input = 'order_id', 'customer_id'
    output = 'message_id', 'channel'

    def handle(self) -> 'None':
        self.response.payload.message_id = new_id('MSG-')
        self.response.payload.channel = 'email'

# ################################################################################################################################

class SIMSwapped(Service):
    """ Records that the SIM card of a phone number was swapped.
    """
    name = 'demo.telco.crm.sim-swapped'

    input = 'msisdn', 'iccid'
    output = 'msisdn', 'sim'

    def handle(self) -> 'None':
        self.response.payload.msisdn = self.request.input.msisdn
        self.response.payload.sim = 'swapped'

# ################################################################################################################################

class PortOutRequested(Service):
    """ Records that another operator requested a port-out of a phone number through the clearinghouse.
    """
    name = 'demo.telco.crm.port-out-requested'

    input = 'msisdn', 'recipient_operator'
    output = 'msisdn', 'port'

    def handle(self) -> 'None':
        self.response.payload.msisdn = self.request.input.msisdn
        self.response.payload.port = 'requested'

# ################################################################################################################################

class SuspendPortOut(Service):
    """ Suspends the port-out request of a phone number at the clearinghouse.
    """
    name = 'demo.telco.clearinghouse.suspend-port-out'

    input = 'msisdn'
    output = 'request_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.request_id = new_id('NP-')
        self.response.payload.status = 'suspended'

# ################################################################################################################################

class ApprovePortOut(Service):
    """ Approves the port-out request of a phone number at the clearinghouse.
    """
    name = 'demo.telco.clearinghouse.approve-port-out'

    input = 'msisdn'
    output = 'request_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.request_id = new_id('NP-')
        self.response.payload.status = 'approved'

# ################################################################################################################################

class ReportSuspectedTakeover(Service):
    """ Opens a case in the fraud system for a phone number whose account appears to be taken over.
    """
    name = 'demo.telco.fraud.report-suspected-takeover'

    input = 'msisdn'
    output = 'case_id', 'priority'

    def handle(self) -> 'None':
        self.response.payload.case_id = new_id('FR-')
        self.response.payload.priority = 'high'

# ################################################################################################################################

class SendSecurityAlert(Service):
    """ Tells the subscriber that a port-out of the phone number was stopped after a recent SIM swap.
    """
    name = 'demo.telco.notifications.send-security-alert'

    input = 'msisdn'
    output = 'message_id', 'channel'

    def handle(self) -> 'None':
        self.response.payload.message_id = new_id('MSG-')
        self.response.payload.channel = 'sms'

# ################################################################################################################################

class LineActive(Service):
    """ Records that the line of a broadband order is active.
    """
    name = 'demo.telco.crm.line-active'

    input = 'order_id'
    output = 'order_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.order_id = self.request.input.order_id
        self.response.payload.status = 'active'

# ################################################################################################################################

class TakeoverStopped(Service):
    """ Records that a suspected takeover of a phone number was stopped.
    """
    name = 'demo.telco.crm.takeover-stopped'

    input = 'msisdn'
    output = 'msisdn', 'status'

    def handle(self) -> 'None':
        self.response.payload.msisdn = self.request.input.msisdn
        self.response.payload.status = 'stopped'

# ################################################################################################################################

class OrderCompleted(Service):
    """ Records that a broadband order is complete, for the system that placed it to read the status of the order.
    """
    name = 'demo.telco.crm.order-completed'

    input = 'order_id'
    output = 'order_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.order_id = self.request.input.order_id
        self.response.payload.status = 'completed'

# ################################################################################################################################

class PortOutRequestHandled(Service):
    """ Records how a port-out request of a phone number was handled, for the system that reported it to read.
    """
    name = 'demo.telco.crm.port-out-request-handled'

    input = 'msisdn'
    output = 'msisdn', 'status'

    def handle(self) -> 'None':
        self.response.payload.msisdn = self.request.input.msisdn
        self.response.payload.status = 'handled'

# ################################################################################################################################
# ################################################################################################################################
