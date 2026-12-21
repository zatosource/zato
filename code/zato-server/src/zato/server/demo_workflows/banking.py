# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The banking services of the Workflows demo - the intake of card payments, and the steps of the workflows that call
# the identity check, the sanctions list, core banking, the fraud system, the treasury system, the card ledger
# and the notifications to customers. The importer deploys this file through the hot-deployment directory.

# stdlib
from datetime import date

# Zato
from zato.server.demo_workflows.common import code_of, new_id
from zato.server.service import Float, Int, Service

# ################################################################################################################################
# ################################################################################################################################

# The sort code of the accounts that core banking opens and the number of digits of an account number
_sort_code = '20-45-17'
_account_digits = 8

# The range of the fraud scores of payments and the lowest score that sends a payment to a review
_score_range = 100
_review_score = 85

# The exchange rates to the euro that the treasury system published today
_rates = {
    'USD': 1.0842,
    'GBP': 0.8571,
    'CHF': 0.9412,
    'PLN': 4.2915,
}

# The balance of a card account before the payments of the day
_opening_balance = 2500.0

# The digits after the decimal point of an amount in euro
_amount_digits = 2

# The workflow that a request to authorize a card payment starts
_card_payment = 'Card payment'

# ################################################################################################################################
# ################################################################################################################################

class VerifyIdentity(Service):
    """ Verifies the identity document of a customer and returns the id of the verification.
    """
    name = 'demo.banking.identity.verify-identity'

    input = 'customer_id', 'document_number'
    output = 'verification_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.verification_id = new_id('IDV-')
        self.response.payload.status = 'verified'

# ################################################################################################################################

class CheckSanctions(Service):
    """ Checks the name of a customer against the sanctions list and returns the number of the entries that match it.
    """
    name = 'demo.banking.compliance.check-sanctions'

    input = 'customer_id', 'full_name'
    output = 'screening_id', Int('match_count')

    def handle(self) -> 'None':
        self.response.payload.screening_id = new_id('SCR-')
        self.response.payload.match_count = 0

# ################################################################################################################################

class OpenAccount(Service):
    """ Opens the current account of an application and returns its sort code and its account number.
    """
    name = 'demo.banking.core.open-account'

    input = 'application_id', 'product'
    output = 'sort_code', 'account_number'

    def handle(self) -> 'None':

        application_code = code_of(self.request.input.application_id)
        account_number = str(application_code)[-_account_digits:]

        self.response.payload.sort_code = _sort_code
        self.response.payload.account_number = account_number.zfill(_account_digits)

# ################################################################################################################################

class PayWelcomeBonus(Service):
    """ Pays the welcome bonus of a new account into the account.
    """
    name = 'demo.banking.core.pay-welcome-bonus'

    input = 'account_number', Float('bonus')
    output = 'transaction_id', Float('amount')

    def handle(self) -> 'None':
        self.response.payload.transaction_id = new_id('TXN-')
        self.response.payload.amount = self.request.input.bonus

# ################################################################################################################################

class SendWelcomePack(Service):
    """ Sends the welcome pack of a new account to the customer.
    """
    name = 'demo.banking.notifications.send-welcome-pack'

    input = 'application_id', 'customer_id'
    output = 'message_id', 'channel'

    def handle(self) -> 'None':
        self.response.payload.message_id = new_id('MSG-')
        self.response.payload.channel = 'email'

# ################################################################################################################################

class AuthorizationRequested(Service):
    """ Accepts the request of the card processor to authorize a card payment, which starts the authorization
    of the payment, and returns the payment and the instance that authorizes it.
    """
    name = 'demo.banking.cards.authorization-requested'

    input = 'card_token', Float('amount'), 'currency', 'merchant'
    output = 'payment_id', 'instance_id'

    def handle(self) -> 'None':

        input = self.request.input
        payment_id = new_id('PAY-')

        message = {
            'payment_id': payment_id,
            'card_token': input.card_token,
            'amount': input.amount,
            'currency': input.currency,
        }

        instance_id = self.workflows[_card_payment].start(message)

        self.response.payload.payment_id = payment_id
        self.response.payload.instance_id = instance_id

# ################################################################################################################################

class ScorePayment(Service):
    """ Returns the fraud score of a card payment and whether the payment is allowed or sent to a review.
    """
    name = 'demo.banking.fraud.score-payment'

    input = 'payment_id', 'card_token', Float('amount')
    output = Int('score'), 'decision'

    def handle(self) -> 'None':

        payment_code = code_of(self.request.input.payment_id)
        score = payment_code % _score_range

        if score < _review_score:
            decision = 'allow'
        else:
            decision = 'review'

        self.response.payload.score = score
        self.response.payload.decision = decision

# ################################################################################################################################

class GetExchangeRate(Service):
    """ Returns the exchange rate of a currency to the euro that the treasury system published today.
    """
    name = 'demo.banking.treasury.get-exchange-rate'

    input = 'currency'
    output = Float('rate'), 'published_on'

    def handle(self) -> 'None':

        currency = self.request.input.currency

        if currency not in _rates:
            raise ValueError(f'The treasury system has not published the rate of {currency} today')

        self.response.payload.rate = _rates[currency]
        self.response.payload.published_on = date.today().isoformat()

# ################################################################################################################################

class ReserveFunds(Service):
    """ Reserves the amount of a card payment on the card account and returns the balance still available.
    """
    name = 'demo.banking.ledger.reserve-funds'

    input = 'payment_id', 'card_token', Float('amount')
    output = 'reservation_id', Float('available_balance')

    def handle(self) -> 'None':

        available_balance = _opening_balance - self.request.input.amount

        self.response.payload.reservation_id = new_id('RSV-')
        self.response.payload.available_balance = available_balance

# ################################################################################################################################

class CustomerScreened(Service):
    """ Records that the screening of a customer completed with no match.
    """
    name = 'demo.banking.onboarding.customer-screened'

    input = 'customer_id'
    output = 'customer_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.customer_id = self.request.input.customer_id
        self.response.payload.status = 'screened'

# ################################################################################################################################

class AmountConverted(Service):
    """ Records the amount of a card payment converted into euro at the exchange rate given.
    """
    name = 'demo.banking.cards.amount-converted'

    input = Float('amount'), Float('rate')
    output = Float('converted_amount')

    def handle(self) -> 'None':

        input = self.request.input

        self.response.payload.converted_amount = round(input.amount / input.rate, _amount_digits)

# ################################################################################################################################

class AccountReady(Service):
    """ Records that a new account is open and ready, for the system that sent the application to read its status.
    """
    name = 'demo.banking.onboarding.account-ready'

    input = 'application_id'
    output = 'application_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.application_id = self.request.input.application_id
        self.response.payload.status = 'ready'

# ################################################################################################################################

class PaymentAuthorized(Service):
    """ Records that a card payment is authorized, for the card processor that requested it to read its status.
    """
    name = 'demo.banking.cards.payment-authorized'

    input = 'payment_id'
    output = 'payment_id', 'status'

    def handle(self) -> 'None':
        self.response.payload.payment_id = self.request.input.payment_id
        self.response.payload.status = 'authorized'

# ################################################################################################################################
# ################################################################################################################################
