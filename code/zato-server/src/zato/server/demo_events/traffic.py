# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# What the services of the Events demo report - the orders of each production batch, the states that they go through
# and the performance of couriers. All of it is random within the limits of what such a company has in one day.

# stdlib
from datetime import datetime
from random import choice, choices, randint, random, Random
from time import time

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import dictlist, stranydict, strlist

    intstrdict = dict[int, str]

    dictlist = dictlist
    intstrdict = intstrdict
    stranydict = stranydict
    strlist = strlist

# ################################################################################################################################
# ################################################################################################################################

# Each service makes this many steps with a delay after each one, which is 3 seconds in total
Steps = 10
Step_Seconds = 0.3

# The numbers of invoices and shipments begin with this one, and each batch has a range of its own
First_Number      = 100_000
Numbers_Per_Batch = 10

# How many batches remain before their invoices and shipments are archived, so all of them are on one page of the live stream
Batches_Kept = 2

# How many invoices and shipments one batch has during working hours, the lowest and the highest number
Invoices_Per_Batch  = (2, 5)
Shipments_Per_Batch = (3, 8)

# The shares of invoices that customers question and of shipments that the warehouse confirms too late
Unresolved_Share  = 0.08
Unconfirmed_Share = 0.04

# What happens to an invoice after it is sent, each course of events with its share of the invoices
Invoice_Courses = [
    [],
    ['delivered'],
    ['delivered', 'accepted'],
    ['delivered', 'accepted', 'paid'],
    ['delivered', 'rejected'],
    ['unresolved', 'resolved'],
]
Invoice_Course_Shares = [10, 20, 25, 25, 8, 12]

# Where a shipment travels after it is confirmed
Journey = ['in transit', 'at depot', 'delivered']

# The couriers, each with its share of the parcels
Couriers = {'DHX': 0.9, 'DPX': 0.7, 'GLX': 0.6, 'UPX': 0.5}
Regions  = ['North', 'East', 'South', 'West']

# The usual percentages of labels that fail and of deliveries that are late
Usual_Label_Failures  = 2
Usual_Late_Deliveries = 2

# An incident affects one courier for this long, and this is the share of such periods that have one
Incident_Seconds = 300
Incident_Share   = 0.4
Incident_Percent = (40, 60)

# The states of the connection to the warehouse that interrupt its usual one, with their weights
Link_Usual  = 'up'
Link_States = {'up': 80, 'slow': 10, 'busy': 8, 'maintenance': 2}

# ################################################################################################################################
# ################################################################################################################################

def get_activity(hour:'int') -> 'float':
    """ Returns what share of the traffic of working hours the company has in a given hour of a day.
    """
    if 7 <= hour < 18:
        out = 1.0
    elif 5 <= hour < 22:
        out = 0.6
    else:
        out = 0.35

    return out

# ################################################################################################################################

def _get_current_activity() -> 'float':
    now = datetime.now()

    out = get_activity(now.hour)
    return out

# ################################################################################################################################

def get_numbers(prefix:'str', batch:'int', count:'int') -> 'strlist':
    """ Returns the first numbers of the range that a batch has.
    """
    # Our response to produce
    out:'strlist' = []

    first = First_Number + batch * Numbers_Per_Batch

    for index in range(count):
        out.append(f'{prefix}-{first + index}')

    return out

# ################################################################################################################################

def _get_count(limits:'tuple[int, int]') -> 'int':
    """ Returns how many orders of one kind a batch has at this time of the day.
    """
    lowest, highest = limits
    count = randint(lowest, highest) * _get_current_activity()

    out = max(1, round(count))
    return out

# ################################################################################################################################

def new_invoices(batch:'int') -> 'dictlist':
    """ Returns the invoices of a new batch.
    """
    # Our response to produce
    out:'dictlist' = []

    count = _get_count(Invoices_Per_Batch)

    for invoice in get_numbers('INV', batch, count):
        is_unresolved = random() < Unresolved_Share
        out.append({'invoice': invoice, 'is_unresolved': is_unresolved})

    return out

# ################################################################################################################################

def new_shipments(batch:'int') -> 'dictlist':
    """ Returns the shipments of a new batch.
    """
    # Our response to produce
    out:'dictlist' = []

    count = _get_count(Shipments_Per_Batch)

    for shipment in get_numbers('SH', batch, count):
        is_unconfirmed = random() < Unconfirmed_Share
        out.append({'shipment': shipment, 'is_unconfirmed': is_unconfirmed})

    return out

# ################################################################################################################################

def get_couriers(now:'float') -> 'dictlist':
    """ Returns the performance of each courier at a given time. An incident is the same for the whole of its period.
    """
    # Our response to produce
    out:'dictlist' = []

    period = Random(int(now // Incident_Seconds))
    names = list(Couriers)

    has_incident = period.random() < Incident_Share
    affected = period.choice(names)
    affected_field = period.choice(['label_failures', 'late_deliveries'])
    percent = period.randint(*Incident_Percent)

    for courier in names:
        item:'stranydict' = {
            'courier': courier,
            'label_failures': Usual_Label_Failures,
            'late_deliveries': Usual_Late_Deliveries,
        }

        if has_incident:
            if courier == affected:
                item[affected_field] = percent

        out.append(item)

    return out

# ################################################################################################################################

def get_current_couriers() -> 'dictlist':
    now = time()

    out = get_couriers(now)
    return out

# ################################################################################################################################
# ################################################################################################################################

def get_invoice_states(is_unresolved:'bool') -> 'intstrdict':
    """ Returns the states of an invoice by the step in which each of them begins.
    """
    sent = randint(1, 3)
    out = {0: 'issued', sent: 'sent'}

    # The finance department has to look into this invoice, which takes longer than a moment ..
    if is_unresolved:
        questioned = sent + 1
        resolved = questioned + randint(4, 5)

        out[questioned] = 'unresolved'
        out[resolved] = 'resolved'

        return out

    # .. and any other one takes one of the usual courses, in which a questioned invoice is resolved at once.
    course, = choices(Invoice_Courses, Invoice_Course_Shares)

    for index, state in enumerate(course, 1):
        step = sent + index
        out[step] = state

    return out

# ################################################################################################################################

def get_shipment_states(is_unconfirmed:'bool') -> 'intstrdict':
    """ Returns the states of a shipment by the step in which each of them begins.
    """
    packed = 1
    sent   = 2

    if is_unconfirmed:
        confirmed = sent + randint(5, 6)
    else:
        confirmed = sent + 1

    out = {0: 'picked', packed: 'packed', sent: 'sent', confirmed: 'confirmed'}

    # The parcels that are confirmed in time travel as far as their distance lets them
    if not is_unconfirmed:
        length = randint(0, len(Journey))

        for index in range(length):
            step = confirmed + 2 * (index + 1)
            out[step] = Journey[index]

    return out

# ################################################################################################################################

def get_link_states() -> 'intstrdict':
    """ Returns the states of the connection to the warehouse by the step in which each of them begins.
    """
    states = list(Link_States)
    weights = list(Link_States.values())
    interruption, = choices(states, weights)

    begins = randint(1, 5)
    ends = begins + randint(1, 4)

    out = {0: Link_Usual, begins: interruption, ends: Link_Usual}
    return out

# ################################################################################################################################

def has_parcel(courier:'str') -> 'bool':
    """ Returns whether a courier has a parcel in the current step.
    """
    out = random() < Couriers[courier] * _get_current_activity()
    return out

# ################################################################################################################################

def is_affected(percent:'int') -> 'bool':
    """ Returns whether something that happens to a percentage of parcels happens to the current one.
    """
    out = random() * 100 < percent
    return out

# ################################################################################################################################

def new_region() -> 'str':
    out = choice(Regions)
    return out

# ################################################################################################################################

def new_delivery_hours(is_late:'bool') -> 'int':
    """ Returns how many hours a delivery took, which is more than two days for a late one.
    """
    if is_late:
        out = randint(49, 96)
    else:
        out = randint(16, 47)

    return out

# ################################################################################################################################
# ################################################################################################################################
