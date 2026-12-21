# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The workflows of the Workflows demo - two telecommunications and two banking processes, half of them started
# through REST channels and half through MCP gateways, each of them calling a workflow of its own. The server imports
# the services, channels, gateways and security definitions named here, and the Workflows screens of the Dashboard
# show the workflows, their versions, variables, channels and instances while the demo is imported.

# stdlib
import re

# Zato
from zato.common.util.gateway import get_mcp_group_name

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import stranydict, strdictlist, strlist

    # Dummy assignments to satisfy type checkers
    stranydict = stranydict
    strdictlist = strdictlist
    strlist = strlist

# ################################################################################################################################
# ################################################################################################################################

# The types of the channels that start the workflows of the demo
Channel_Type_REST = 'rest'
Channel_Type_MCP  = 'mcp'

# The security definition of the REST channels and its API key
REST_Security_Name   = 'demo.workflows.rest'
REST_Security_Header = 'X-API-Key'
REST_Security_Key    = 'workflows-demo'

# The security definition of the MCP gateways and its static bearer token
MCP_Security_Name  = 'demo.workflows.mcp'
MCP_Security_Token = 'workflows-demo'

# The files in the hot-deployment directory that the services of each domain are deployed from
Telco_Services_File_Name   = 'demo_workflows_telco.py'
Banking_Services_File_Name = 'demo_workflows_banking.py'

# The service that the mark of a step names in the rows of a workflow
_service_mark_pattern = re.compile(r'\|\s*service\s+(\S+)')

# The engine documents of each workflow, which the designer writes and the installer of the demo deploys - the Mermaid
# diagram and the TOML document of the properties, both named after the workflow in lowercase with hyphens for spaces
Documents_Directory_Name   = 'documents'
Document_Diagram_Suffix    = '.mmd'
Document_Properties_Suffix = '.toml'

# ################################################################################################################################
# ################################################################################################################################

# The workflows of the demo, each with its model as the Workflows screens read it - the participants and the rows of its
# calls - its state, the people who changed it, its versions, its variables, the errors that its steps fail with,
# the fields of the messages it receives, the business key of its instances and the number of its instances.
# A workflow started from outside has the channel that starts it, with the services behind the channel, and a called
# workflow has the name of the workflow that calls it. Every workflow ends by invoking a service of Zato with its result.
Workflows:'strdictlist' = [
    {
        'name': 'Broadband order',
        'domain': 'telco',
        'state': 'deployed',
        'changedBy': 'Maria Johnson',
        'versionBase': '',
        'instanceCount': 28,
        'businessKey': {'name': 'order', 'prefix': 'BBO-', 'start': 48100},
        'participants': 'Zato\nBroadband order | workflow\nInventory\nLine activation | called\nBilling\nCustomer | actor',
        'rows': (
            'Place order | 1 > 2 | async | bind order_id > order_id set | bind customer_id > customer_id set '
                '| bind address > address set | bind plan > plan set\n'
            'Reserve port | 2 > 3 | service demo.telco.inventory.reserve-port | input order_id = order_id '
                '| input address = address | bind port_id > port_id set\n'
            'Port reserved | 3 > 2 | reply\n'
            'Line activation | 2 > 4 | input order_id = order_id | input port_id = port_id\n'
            'Line active | 4 > 2 | reply\n'
            'Start billing | 2 > 5 | async | service demo.telco.billing.start-billing | input order_id = order_id '
                '| input plan = plan\n'
            'Send confirmation | 2 > 6 | async | service demo.telco.notifications.send-order-completed '
                '| input order_id = order_id | input customer_id = customer_id\n'
            'Order completed | 2 > 1 | async | message | service demo.telco.crm.order-completed | input order_id = order_id'
        ),
        'declarations': [
            {'path': 'Place order.order_id', 'type': 'text'},
            {'path': 'Place order.customer_id', 'type': 'text'},
            {'path': 'Place order.address', 'type': 'text'},
            {'path': 'Place order.plan', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Reserve port', 'code': 'inventory.no_free_port', 'message': 'No free port on the access node of the address'},
            {'step': 'Start billing', 'code': None, 'message': 'Connection to billing.internal:443 timed out after 30 s'},
        ],
        'variables': [
            {'name': 'orders', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 412, 'expiry': '24h',
                'notify': False},
            {'name': 'order_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'customer_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'address', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'plan', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'port_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 2, 'state': 'current', 'changes': {'added': ['Send confirmation'], 'removed': [], 'renamed': []}},
            {'daysAgo': 18, 'state': 'running', 'changes': None},
        ],
        'calledBy': None,
        'channel': {
            'type': Channel_Type_REST,
            'name': 'Orders API',
            'settings': {
                'method': 'POST',
                'path': '/workflow/broadband-order',
                'security': REST_Security_Name,
                'data_format': 'json',
                'groups': '[]',
                'responds': 'instance_id',
                'business_key': 'order',
            },
            'services': [],
        },
    },
    {
        'name': 'Line activation',
        'domain': 'telco',
        'state': 'deployed',
        'changedBy': 'Maria Johnson',
        'versionBase': '',
        'instanceCount': 24,
        'businessKey': {'name': 'order', 'prefix': 'BBO-', 'start': 48100},
        'participants': 'Zato\nLine activation | workflow\nProvisioning',
        'rows': (
            'Activate line | 1 > 2 | async | bind order_id > order_id set | bind port_id > port_id set\n'
            'Request activation | 2 > 3 | async | service demo.telco.provisioning.request-activation '
                '| input order_id = order_id | input port_id = port_id\n'
            'Line activated | 3 > 2 | async | message | match order_id = order_id | bind status > status set\n'
            "Retry activation | 2 > 3 | opt [status != 'active'] | async | service demo.telco.provisioning.retry-activation "
                '| input order_id = order_id | input port_id = port_id | end\n'
            'Line active | 2 > 1 | async | message | service demo.telco.crm.line-active | input order_id = order_id'
        ),
        'declarations': [
            {'path': 'Activate line.order_id', 'type': 'text'},
            {'path': 'Activate line.port_id', 'type': 'text'},
            {'path': 'Line activated.order_id', 'type': 'text'},
            {'path': 'Line activated.status', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Request activation', 'code': 'provisioning.port_in_use',
                'message': 'The reserved port is in use by another line'},
        ],
        'variables': [
            {'name': 'activations', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 395, 'expiry': '24h',
                'notify': False},
            {'name': 'status', 'scope': 'instance', 'type': 'text', 'initial': 'requested', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'order_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'port_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 4, 'state': 'current', 'changes': {'added': ['Retry activation'], 'removed': [], 'renamed': []}},
            {'daysAgo': 21, 'state': 'running', 'changes': None},
        ],
        'calledBy': 'Broadband order',
        'channel': None,
    },
    {
        'name': 'Port-out protection',
        'domain': 'telco',
        'state': 'deployed',
        'changedBy': 'Robert Brown',
        'versionBase': '',
        'instanceCount': 24,
        'businessKey': {'name': 'phone', 'prefix': '+1215555', 'start': 1040},
        'participants': 'Zato\nPort-out protection | workflow\nClearinghouse\nAccount takeover | called',
        'rows': (
            'SIM swapped | 1 > 2 | async | bind msisdn > msisdn set | bind sim > sim set\n'
            'Port-out requested | 1 > 2 | async | match msisdn = msisdn | bind port > port set\n'
            "Account takeover | 2 > 4 | alt [within(24h, sim == 'swapped' then port == 'requested')] | input msisdn = msisdn\n"
            'Takeover stopped | 4 > 2 | reply\n'
            'Approve port-out | 2 > 3 | else | service demo.telco.clearinghouse.approve-port-out | input msisdn = msisdn\n'
            'Port-out approved | 3 > 2 | reply | end\n'
            'Request handled | 2 > 1 | async | message | service demo.telco.crm.port-out-request-handled '
                '| input msisdn = msisdn'
        ),
        'declarations': [
            {'path': 'SIM swapped.msisdn', 'type': 'text'},
            {'path': 'SIM swapped.sim', 'type': 'text'},
            {'path': 'Port-out requested.msisdn', 'type': 'text'},
            {'path': 'Port-out requested.port', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Approve port-out', 'code': 'clearinghouse.request_closed',
                'message': 'The clearinghouse already completed the port-out request'},
        ],
        'variables': [
            {'name': 'takeovers', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 3, 'expiry': '24h',
                'notify': True},
            {'name': 'sim', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '', 'notify': False},
            {'name': 'port', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '', 'notify': False},
            {'name': 'msisdn', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 5, 'state': 'current', 'changes': {'added': ['Account takeover'], 'removed': ['Suspend port-out'],
                'renamed': []}},
            {'daysAgo': 26, 'state': 'retired', 'changes': None},
        ],
        'calledBy': None,
        'channel': {
            'type': Channel_Type_MCP,
            'name': 'Fraud agent',
            'settings': {
                'path': '/mcp/port-out-protection',
                'security': MCP_Security_Name,
                'tool': 'port-out-protection',
                'description': 'Reports a SIM swap or a port-out request of a phone number',
                'effect': 'read_write',
                'responds': 'instance_id',
                'business_key': 'phone',
            },
            'services': ['demo.telco.crm.sim-swapped', 'demo.telco.crm.port-out-requested'],
        },
    },
    {
        'name': 'Account takeover',
        'domain': 'telco',
        'state': 'deployed',
        'changedBy': 'Robert Brown',
        'versionBase': '',
        'instanceCount': 6,
        'businessKey': {'name': 'phone', 'prefix': '+1215555', 'start': 1040},
        'participants': 'Zato\nAccount takeover | workflow\nClearinghouse\nFraud system\nSubscriber | actor',
        'rows': (
            'Stop takeover | 1 > 2 | async | bind msisdn > msisdn set\n'
            'Suspend port-out | 2 > 3 | service demo.telco.clearinghouse.suspend-port-out | input msisdn = msisdn\n'
            'Port-out suspended | 3 > 2 | reply\n'
            'Report takeover | 2 > 4 | async | service demo.telco.fraud.report-suspected-takeover | input msisdn = msisdn\n'
            'Send security alert | 2 > 5 | async | service demo.telco.notifications.send-security-alert '
                '| input msisdn = msisdn\n'
            'Takeover stopped | 2 > 1 | async | message | service demo.telco.crm.takeover-stopped | input msisdn = msisdn'
        ),
        'declarations': [
            {'path': 'Stop takeover.msisdn', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Suspend port-out', 'code': 'clearinghouse.request_closed',
                'message': 'The clearinghouse already completed the port-out request'},
            {'step': 'Report takeover', 'code': None, 'message': 'The fraud system returned HTTP 503 Service Unavailable'},
        ],
        'variables': [
            {'name': 'alerts', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 3, 'expiry': '24h',
                'notify': True},
            {'name': 'msisdn', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 5, 'state': 'current', 'changes': None},
        ],
        'calledBy': 'Port-out protection',
        'channel': None,
    },
    {
        'name': 'Account opening',
        'domain': 'banking',
        'state': 'deployed',
        'changedBy': 'Anna Miller',
        'versionBase': '',
        'instanceCount': 30,
        'businessKey': {'name': 'application', 'prefix': 'ACC-', 'start': 2210},
        'participants': 'Zato\nAccount opening | workflow\nCustomer screening | called\nCore banking\nCustomer | actor',
        'rows': (
            'Apply for account | 1 > 2 | async | bind application_id > application_id set '
                '| bind customer_id > customer_id set | bind product > product set | bind full_name > full_name set '
                '| bind document_number > document_number set\n'
            'Customer screening | 2 > 3 | input customer_id = customer_id | input full_name = full_name '
                '| input document_number = document_number\n'
            'Customer screened | 3 > 2 | reply\n'
            'Open account | 2 > 4 | service demo.banking.core.open-account | input application_id = application_id '
                '| input product = product | bind account_number > account_number set\n'
            'Account opened | 4 > 2 | reply\n'
            'Pay welcome bonus | 2 > 4 | opt [budget >= bonus] | async | service demo.banking.core.pay-welcome-bonus '
                '| input account_number = account_number | input bonus = bonus | end\n'
            'Send welcome pack | 2 > 5 | async | service demo.banking.notifications.send-welcome-pack '
                '| input application_id = application_id | input customer_id = customer_id\n'
            'Account ready | 2 > 1 | async | message | service demo.banking.onboarding.account-ready '
                '| input application_id = application_id'
        ),
        'declarations': [
            {'path': 'Apply for account.application_id', 'type': 'text'},
            {'path': 'Apply for account.customer_id', 'type': 'text'},
            {'path': 'Apply for account.product', 'type': 'text'},
            {'path': 'Apply for account.full_name', 'type': 'text'},
            {'path': 'Apply for account.document_number', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Open account', 'code': None, 'message': 'The core banking system returned HTTP 502 Bad Gateway'},
            {'step': 'Pay welcome bonus', 'code': 'core.budget_exhausted',
                'message': 'The budget of the welcome bonus is exhausted'},
        ],
        'variables': [
            {'name': 'applications', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 37, 'expiry': '24h',
                'notify': False},
            {'name': 'budget', 'scope': 'workflow', 'type': 'float', 'initial': '100000', 'value': 41200, 'expiry': '',
                'notify': True},
            {'name': 'bonus', 'scope': 'instance', 'type': 'float', 'initial': '100', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'application_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'customer_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'product', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'full_name', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'document_number', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'account_number', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 3, 'state': 'current', 'changes': {'added': ['Pay welcome bonus'], 'removed': [], 'renamed': []}},
            {'daysAgo': 14, 'state': 'running', 'changes': None},
        ],
        'calledBy': None,
        'channel': {
            'type': Channel_Type_REST,
            'name': 'Accounts API',
            'settings': {
                'method': 'POST',
                'path': '/workflow/account-opening',
                'security': REST_Security_Name,
                'data_format': 'json',
                'groups': '[]',
                'responds': 'instance_id',
                'business_key': 'application',
            },
            'services': [],
        },
    },
    {
        'name': 'Customer screening',
        'domain': 'banking',
        'state': 'deployed',
        'changedBy': 'Anna Miller',
        'versionBase': '',
        'instanceCount': 26,
        'businessKey': {'name': 'application', 'prefix': 'ACC-', 'start': 2210},
        'participants': 'Zato\nCustomer screening | workflow\nIdentity check\nSanctions list',
        'rows': (
            'Screen customer | 1 > 2 | async | bind customer_id > customer_id set | bind full_name > full_name set '
                '| bind document_number > document_number set\n'
            'Verify identity | 2 > 3 | service demo.banking.identity.verify-identity | input customer_id = customer_id '
                '| input document_number = document_number\n'
            'Identity verified | 3 > 2 | reply\n'
            'Check sanctions | 2 > 4 | service demo.banking.compliance.check-sanctions | input customer_id = customer_id '
                '| input full_name = full_name\n'
            'No match found | 4 > 2 | reply\n'
            'Customer screened | 2 > 1 | async | message | service demo.banking.onboarding.customer-screened '
                '| input customer_id = customer_id'
        ),
        'declarations': [
            {'path': 'Screen customer.customer_id', 'type': 'text'},
            {'path': 'Screen customer.full_name', 'type': 'text'},
            {'path': 'Screen customer.document_number', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Verify identity', 'code': 'identity.document_expired',
                'message': 'The identity document of the customer has expired'},
        ],
        'variables': [
            {'name': 'screenings', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 52, 'expiry': '24h',
                'notify': False},
            {'name': 'customer_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'full_name', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'document_number', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 8, 'state': 'current', 'changes': {'added': ['Check sanctions'], 'removed': [], 'renamed': []}},
            {'daysAgo': 30, 'state': 'retired', 'changes': None},
        ],
        'calledBy': 'Account opening',
        'channel': None,
    },
    {
        'name': 'Card payment',
        'domain': 'banking',
        'state': 'deployed',
        'changedBy': 'Jane Doe',
        'versionBase': '',
        'instanceCount': 22,
        'businessKey': {'name': 'payment', 'prefix': 'PAY-', 'start': 77300},
        'participants': 'Zato\nCard payment | workflow\nFraud system\nCurrency conversion | called\nCard ledger',
        'rows': (
            'Authorization requested | 1 > 2 | async | bind payment_id > payment_id set | bind card_token > card_token set '
                '| bind amount > amount set | bind currency > currency set\n'
            'Score payment | 2 > 3 | service demo.banking.fraud.score-payment | input payment_id = payment_id '
                '| input card_token = card_token | input amount = amount\n'
            'Payment scored | 3 > 2 | reply\n'
            "Currency conversion | 2 > 4 | opt [currency != 'EUR'] | input amount = amount | input currency = currency\n"
            'Amount converted | 4 > 2 | reply | end\n'
            'Reserve funds | 2 > 5 | service demo.banking.ledger.reserve-funds | input payment_id = payment_id '
                '| input card_token = card_token | input amount = amount\n'
            'Funds reserved | 5 > 2 | reply\n'
            'Payment authorized | 2 > 1 | async | message | service demo.banking.cards.payment-authorized '
                '| input payment_id = payment_id'
        ),
        'declarations': [
            {'path': 'Authorization requested.payment_id', 'type': 'text'},
            {'path': 'Authorization requested.card_token', 'type': 'text'},
            {'path': 'Authorization requested.amount', 'type': 'float'},
            {'path': 'Authorization requested.currency', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Reserve funds', 'code': 'ledger.insufficient_funds', 'message': 'The card account has insufficient funds'},
            {'step': 'Score payment', 'code': None, 'message': 'The fraud system returned HTTP 503 Service Unavailable'},
        ],
        'variables': [
            {'name': 'payments', 'scope': 'workflow', 'type': 'integer', 'initial': '0', 'value': 1840, 'expiry': '24h',
                'notify': False},
            {'name': 'currency', 'scope': 'instance', 'type': 'text', 'initial': 'EUR', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'payment_id', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'card_token', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'amount', 'scope': 'instance', 'type': 'float', 'initial': '0', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 1, 'state': 'current', 'changes': {'added': [], 'removed': [],
                'renamed': [['Check fraud', 'Score payment']]}},
            {'daysAgo': 9, 'state': 'running', 'changes': None},
        ],
        'calledBy': None,
        'channel': {
            'type': Channel_Type_MCP,
            'name': 'Card processor',
            'settings': {
                'path': '/mcp/card-payment',
                'security': MCP_Security_Name,
                'tool': 'card-payment',
                'description': 'Authorizes a card payment',
                'effect': 'read_write',
                'responds': 'instance_id',
                'business_key': 'payment',
            },
            'services': ['demo.banking.cards.authorization-requested'],
        },
    },
    {
        'name': 'Currency conversion',
        'domain': 'banking',
        'state': 'deployed',
        'changedBy': 'Jane Doe',
        'versionBase': '',
        'instanceCount': 9,
        'businessKey': {'name': 'payment', 'prefix': 'PAY-', 'start': 77300},
        'participants': 'Zato\nCurrency conversion | workflow\nTreasury',
        'rows': (
            'Convert amount | 1 > 2 | async | bind amount > amount set | bind currency > currency set\n'
            'Get exchange rate | 2 > 3 | service demo.banking.treasury.get-exchange-rate | input currency = currency '
                '| bind rate > rate set\n'
            'Rate returned | 3 > 2 | reply\n'
            'Amount converted | 2 > 1 | async | message | service demo.banking.cards.amount-converted '
                '| input amount = amount | input rate = rate'
        ),
        'declarations': [
            {'path': 'Convert amount.amount', 'type': 'float'},
            {'path': 'Convert amount.currency', 'type': 'text'},
        ],
        'errors': [
            {'step': 'Get exchange rate', 'code': 'treasury.rate_not_published',
                'message': 'The treasury system has not published the rate of the day'},
        ],
        'variables': [
            {'name': 'rate', 'scope': 'workflow', 'type': 'float', 'initial': '', 'value': 1.0842, 'expiry': '24h',
                'notify': True},
            {'name': 'amount', 'scope': 'instance', 'type': 'float', 'initial': '0', 'value': None, 'expiry': '',
                'notify': False},
            {'name': 'currency', 'scope': 'instance', 'type': 'text', 'initial': '', 'value': None, 'expiry': '',
                'notify': False},
        ],
        'versions': [
            {'daysAgo': 6, 'state': 'current', 'changes': None},
        ],
        'calledBy': 'Card payment',
        'channel': None,
    },
]

# ################################################################################################################################
# ################################################################################################################################

def get_workflow_names() -> 'strlist':
    """ Returns the names of the workflows of the demo.
    """
    out:'strlist' = []

    for workflow in Workflows:
        out.append(workflow['name'])

    return out

# ################################################################################################################################

def get_workflow(name:'str') -> 'stranydict':
    """ Returns the workflow of the demo of the name given.
    """
    for workflow in Workflows:
        if workflow['name'] == name:
            out = workflow
            break
    else:
        raise KeyError(f'No workflow of the demo is named `{name}`')

    return out

# ################################################################################################################################

def get_starting_workflow(workflow:'stranydict') -> 'stranydict':
    """ Returns the workflow whose channel starts a workflow - the workflow itself, or the workflow that calls it.
    """
    called_by = workflow['calledBy']

    if called_by is None:
        out = workflow
    else:
        out = get_workflow(called_by)

    return out

# ################################################################################################################################

def get_document_file_stem(name:'str') -> 'str':
    """ Returns the name of the files of the engine documents of a workflow, without their suffixes.
    """
    out = name.lower().replace(' ', '-')
    return out

# ################################################################################################################################

def get_deployment_order() -> 'strdictlist':
    """ Returns the workflows in the order of their deployment - each called workflow before the workflow
    that calls it.
    """
    called:'strdictlist' = []
    calling:'strdictlist' = []

    for workflow in Workflows:
        if workflow['calledBy'] is None:
            calling.append(workflow)
        else:
            called.append(workflow)

    out = called + calling
    return out

# ################################################################################################################################

def get_channel_object_name(workflow:'stranydict') -> 'str':
    """ Returns the name of the REST channel or of the MCP gateway that starts a workflow - the name of the workflow
    and the name of its channel, as the Workflows screens name the objects of their channels.
    """
    channel = workflow['channel']

    out = f'{workflow["name"]}.{channel["name"]}'
    return out

# ################################################################################################################################

def get_channel_object_names(channel_type:'str') -> 'strlist':
    """ Returns the names of the REST channels or of the MCP gateways of the workflows of the demo.
    """
    out:'strlist' = []

    for workflow in Workflows:
        channel = workflow['channel']
        if channel is None:
            continue
        if channel['type'] == channel_type:
            name = get_channel_object_name(workflow)
            out.append(name)

    return out

# ################################################################################################################################

def get_mcp_group_names() -> 'strlist':
    """ Returns the names of the security groups of the MCP gateways of the workflows of the demo.
    """
    out:'strlist' = []

    for name in get_channel_object_names(Channel_Type_MCP):
        group_name = get_mcp_group_name(name)
        out.append(group_name)

    return out

# ################################################################################################################################

def get_service_names() -> 'strlist':
    """ Returns the names of the services of the demo - the services behind the channels and the services that
    the steps of the workflows invoke, each name once, in the order of the workflows.
    """
    out:'strlist' = []

    for workflow in Workflows:

        channel = workflow['channel']
        step_services = _service_mark_pattern.findall(workflow['rows'])

        if channel is None:
            channel_services = []
        else:
            channel_services = channel['services']

        for name in channel_services + step_services:
            if name not in out:
                out.append(name)

    return out

# ################################################################################################################################
# ################################################################################################################################
