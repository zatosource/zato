# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The reporting periods, the percentages and the totals that the services of the MCP healthcare demo report.

# stdlib
from datetime import date, timedelta

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist, anytuple, stranydict

# ################################################################################################################################
# ################################################################################################################################

# How many days each reporting period covers unless a request says otherwise
Default_Days = 7
_max_days    = 28

# The facility of the daily breakdown unless a request names another one
Default_Facility = 'HC-01'

# ################################################################################################################################
# ################################################################################################################################

def resolve_days(days:'int') -> 'int':
    """ Returns a valid reporting-period length.
    """
    if days < 1:
        raise Exception('The reporting period must contain at least one day')

    if days > _max_days:
        raise Exception(f'The reporting period cannot exceed {_max_days} days')

    out = days
    return out

# ################################################################################################################################

def get_period(days:'int') -> 'anydict':
    """ Returns the current reporting period and the preceding period of the same length.
    """
    current_until  = date.today()
    current_since  = current_until - timedelta(days=days - 1)
    previous_until = current_since - timedelta(days=1)
    previous_since = previous_until - timedelta(days=days - 1)

    out = {
        'days': days,
        'current_since': current_since.isoformat(),
        'current_until': current_until.isoformat(),
        'previous_since': previous_since.isoformat(),
        'previous_until': previous_until.isoformat(),
    }
    return out

# ################################################################################################################################

def _get_percentage(numerator:'float', denominator:'float') -> 'float':
    """ Returns one number as a percentage of another.
    """
    if denominator == 0:
        out = 100.0
    else:
        out = round(numerator * 100 / denominator, 1)

    return out

# ################################################################################################################################
# ################################################################################################################################

def add_facility_details(rows:'anylist', facilities:'stranydict') -> 'anylist':
    """ Adds facility names and regions to reporting rows.
    """
    for row in rows:
        facility = facilities[row['facility_code']]
        row['facility_name'] = facility['name']
        row['region'] = facility['region']

    out = rows
    return out

# ################################################################################################################################

def add_care_flow_measures(rows:'anylist') -> 'anylist':
    """ Adds care-flow percentages to facility rows.
    """
    for row in rows:
        row['referral_conversion_percent'] = _get_percentage(row['first_appointments'], row['referrals'])

    out = rows
    return out

# ################################################################################################################################

def add_quality_measures(rows:'anylist') -> 'anylist':
    """ Adds quality percentages to facility rows.
    """
    for row in rows:
        row['positive_outcome_percent'] = _get_percentage(row['positive_outcomes'], row['outcome_assessments'])

    out = rows
    return out

# ################################################################################################################################

def add_workforce_measures(rows:'anylist') -> 'anylist':
    """ Adds workforce percentages to facility rows.
    """
    for row in rows:
        row['staffing_percent'] = _get_percentage(row['worked_hours'], row['planned_hours'])
        row['absence_percent'] = _get_percentage(row['absence_hours'], row['planned_hours'])
        row['agency_percent'] = _get_percentage(row['agency_hours'], row['worked_hours'])

    out = rows
    return out

# ################################################################################################################################

def add_finance_measures(rows:'anylist') -> 'anylist':
    """ Adds financial percentages to facility rows.
    """
    for row in rows:
        margin_value = row['delivered_value'] - row['operating_cost']

        row['plan_percent'] = _get_percentage(row['delivered_value'], row['contract_value'])
        row['registration_percent'] = _get_percentage(row['registered_value'], row['delivered_value'])
        row['billing_percent'] = _get_percentage(row['billed_value'], row['registered_value'])
        row['margin_percent'] = _get_percentage(margin_value, row['delivered_value'])

    out = rows
    return out

# ################################################################################################################################

def require_rows(rows:'anylist', facility_code:'str') -> 'None':
    """ Requires the requested reporting scope to contain data.
    """
    if rows:
        return

    raise Exception(f'No reporting data found for facility code `{facility_code}`')

# ################################################################################################################################

def _sum(rows:'anylist', field_name:'str') -> 'float':
    """ Returns the sum of one numeric field.
    """
    out = 0.0

    for row in rows:
        out += row[field_name]

    return out

# ################################################################################################################################

def _average(rows:'anylist', field_name:'str') -> 'float':
    """ Returns the average of one numeric field.
    """
    total = _sum(rows, field_name)

    out = round(total / len(rows), 1)
    return out

# ################################################################################################################################

def summarize_care_flow(rows:'anylist') -> 'anydict':
    """ Returns network-level care-flow measures from facility rows.
    """
    referrals          = _sum(rows, 'referrals')
    first_appointments = _sum(rows, 'first_appointments')

    out = {
        'referrals': referrals,
        'first_appointments': first_appointments,
        'referral_conversion_percent': _get_percentage(first_appointments, referrals),
        'discharges': _sum(rows, 'discharges'),
        'waiting_patients': _sum(rows, 'waiting_patients'),
        'median_wait_days': _average(rows, 'median_wait_days'),
        'capacity_used_percent': _average(rows, 'capacity_used_percent'),
    }
    return out

# ################################################################################################################################

def summarize_quality(rows:'anylist') -> 'anydict':
    """ Returns network-level quality measures from facility rows.
    """
    assessments       = _sum(rows, 'outcome_assessments')
    positive_outcomes = _sum(rows, 'positive_outcomes')

    out = {
        'safety_events': _sum(rows, 'safety_events'),
        'complaints': _sum(rows, 'complaints'),
        'outcome_assessments': assessments,
        'positive_outcome_percent': _get_percentage(positive_outcomes, assessments),
        'overdue_actions': _sum(rows, 'overdue_actions'),
    }
    return out

# ################################################################################################################################

def summarize_workforce(rows:'anylist') -> 'anydict':
    """ Returns network-level workforce measures from facility rows.
    """
    planned_hours = _sum(rows, 'planned_hours')
    worked_hours  = _sum(rows, 'worked_hours')
    absence_hours = _sum(rows, 'absence_hours')
    agency_hours  = _sum(rows, 'agency_hours')

    out = {
        'planned_hours': planned_hours,
        'worked_hours': worked_hours,
        'staffing_percent': _get_percentage(worked_hours, planned_hours),
        'absence_percent': _get_percentage(absence_hours, planned_hours),
        'agency_percent': _get_percentage(agency_hours, worked_hours),
        'vacancies': _sum(rows, 'vacancies'),
    }
    return out

# ################################################################################################################################

def summarize_finance(rows:'anylist') -> 'anydict':
    """ Returns network-level financial measures from facility rows.
    """
    contract_value   = _sum(rows, 'contract_value')
    delivered_value  = _sum(rows, 'delivered_value')
    registered_value = _sum(rows, 'registered_value')
    billed_value     = _sum(rows, 'billed_value')
    operating_cost   = _sum(rows, 'operating_cost')
    margin_value     = delivered_value - operating_cost

    out = {
        'contract_value': contract_value,
        'delivered_value': delivered_value,
        'registered_value': registered_value,
        'billed_value': billed_value,
        'operating_cost': operating_cost,
        'plan_percent': _get_percentage(delivered_value, contract_value),
        'registration_percent': _get_percentage(registered_value, delivered_value),
        'billing_percent': _get_percentage(billed_value, registered_value),
        'margin_percent': _get_percentage(margin_value, delivered_value),
    }
    return out

# ################################################################################################################################

def get_period_rows(
    connection:'any_',
    getter:'any_',
    facility_code:'str',
    period:'anydict',
    ) -> 'anytuple':
    """ Returns current and previous reporting rows through the given measure function.
    """
    current = getter(
        connection,
        facility_code,
        period['current_since'],
        period['current_until'],
    )
    previous = getter(
        connection,
        facility_code,
        period['previous_since'],
        period['previous_until'],
    )

    require_rows(current, facility_code)
    require_rows(previous, facility_code)

    out = current, previous
    return out

# ################################################################################################################################

def group_facilities(facilities:'stranydict', key:'str', *extra_keys:'str') -> 'anylist':
    """ Returns the facilities grouped by one of their attributes, each group with the code and name of its facilities.
    """
    groups:'stranydict' = {}

    for facility in facilities.values():

        value = facility[key]

        # The first facility of a group creates the group and copies the attributes the group shares ..
        if value not in groups:

            group:'anydict' = {key: value}

            for extra_key in extra_keys:
                group[extra_key] = facility[extra_key]

            group['facilities'] = []
            groups[value] = group

        # .. and each facility is added to its group.
        group_facilities = groups[value]['facilities']
        group_facilities.append({'code': facility['code'], 'name': facility['name']})

    out = [groups[value] for value in sorted(groups)]
    return out

# ################################################################################################################################
# ################################################################################################################################
