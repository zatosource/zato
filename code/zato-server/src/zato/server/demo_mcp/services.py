# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The executive reporting services of the MCP healthcare demo, each of which the demo MCP gateway exposes as one tool.

# Zato
from zato.server.demo_mcp.common import SQL_Finance, SQL_Warehouse, SQL_Workforce
from zato.server.demo_mcp.measures import (
    add_daily_statuses,
    assess,
    Correlated_Measure,
    get_daily_correlations,
    get_daily_statistics,
    get_report,
    list_measures,
)
from zato.server.demo_mcp.queries import (
    get_care_flow,
    get_daily_care_flow,
    get_facilities,
    get_finance,
    get_quality,
    get_workforce,
)
from zato.server.demo_mcp.reporting import (
    add_care_flow_measures,
    add_facility_details,
    add_finance_measures,
    add_quality_measures,
    add_workforce_measures,
    Default_Days,
    Default_Facility,
    get_period,
    get_period_rows,
    group_facilities,
    require_rows,
    resolve_days,
    summarize_care_flow,
    summarize_finance,
    summarize_quality,
    summarize_workforce,
)
from zato.server.service import Int, Service

# ################################################################################################################################
# ################################################################################################################################

class GetScorecard(Service):
    """ Returns the executive healthcare scorecard - care flow, quality, workforce and finance - for the current period
    and the preceding period of the same length. Omit facility_code for the whole network or pass one of the codes
    HC-01 to HC-08. Pass days for a period from 1 to 28 days, 7 by default. The assessment gives each measure its
    definition, its current and previous value, the change, whether the change is an improvement and, for a measure
    with a target, whether the current value meets the target. healthcare.list-facilities returns the code
    of each facility with its name, city and region.
    """
    name = 'healthcare.get-scorecard'

    input = '-facility_code', Int('-days')

    def handle(self) -> 'None':

        days          = resolve_days(self.request.input.days or Default_Days)
        facility_code = self.request.input.facility_code
        period        = get_period(days)

        warehouse = self.out.sql[SQL_Warehouse]
        finance   = self.out.sql[SQL_Finance]
        workforce = self.out.sql[SQL_Workforce]

        current_care, previous_care             = get_period_rows(warehouse, get_care_flow, facility_code, period)
        current_quality, previous_quality       = get_period_rows(warehouse, get_quality, facility_code, period)
        current_workforce, previous_workforce   = get_period_rows(workforce, get_workforce, facility_code, period)
        current_finance, previous_finance       = get_period_rows(finance, get_finance, facility_code, period)

        facilities = get_facilities(warehouse)

        self.response.payload = {
            'period': period,
            'facility_count': len(current_care),
            'facilities': facilities,
            'assessment': {
                'care_flow': assess(summarize_care_flow, current_care, previous_care),
                'quality': assess(summarize_quality, current_quality, previous_quality),
                'workforce': assess(summarize_workforce, current_workforce, previous_workforce),
                'finance': assess(summarize_finance, current_finance, previous_finance),
            },
        }

# ################################################################################################################################

class TrackCareFlow(Service):
    """ Reports referrals, first appointments, discharges, waiting patients, waiting time and capacity use
    for the current period and the preceding period of the same length. Omit facility_code for the whole network
    or pass one of the codes HC-01 to HC-08. Pass days for a period from 1 to 28 days, 7 by default.
    The assessment gives each measure its definition, its current and previous value, the change, whether the change
    is an improvement and, for a measure with a target, whether the current value meets the target.
    For the figures of each day, use healthcare.get-daily-care-flow. healthcare.list-facilities returns the code
    of each facility with its name, city and region.
    """
    name = 'healthcare.track-care-flow'

    input = '-facility_code', Int('-days')

    def handle(self) -> 'None':

        days          = resolve_days(self.request.input.days or Default_Days)
        facility_code = self.request.input.facility_code
        period        = get_period(days)

        warehouse = self.out.sql[SQL_Warehouse]
        facilities = get_facilities(warehouse)

        current, previous = get_period_rows(warehouse, get_care_flow, facility_code, period)
        current           = add_facility_details(current, facilities)
        previous          = add_facility_details(previous, facilities)
        current           = add_care_flow_measures(current)
        previous          = add_care_flow_measures(previous)

        self.response.payload = get_report(period, facility_code, facilities, summarize_care_flow, current, previous)

# ################################################################################################################################

class GetDailyCareFlow(Service):
    """ Returns one row per day of referrals, first appointments, discharges, waiting patients, median waiting time
    and capacity use for one facility, with the average, minimum and maximum of each measure, the number of days
    that meet and miss each target, and the correlation of the median waiting time with each other measure,
    which names a relationship only when the correlation is statistically significant. Pass facility_code,
    one of the codes HC-01 to HC-08, HC-01 by default, and days for a period from 1 to 28 days, 7 by default.
    healthcare.list-facilities returns the code of each facility with its name, city and region.
    """
    name = 'healthcare.get-daily-care-flow'

    input = '-facility_code', Int('-days')

    def handle(self) -> 'None':

        days          = resolve_days(self.request.input.days or Default_Days)
        facility_code = self.request.input.facility_code or Default_Facility
        period        = get_period(days)

        since = period['current_since']
        until = period['current_until']

        warehouse  = self.out.sql[SQL_Warehouse]
        facilities = get_facilities(warehouse)

        # The breakdown covers the current period only ..
        rows = get_daily_care_flow(warehouse, facility_code, since, until)
        require_rows(rows, facility_code)

        # .. its figures are computed from the rows ..
        statistics   = get_daily_statistics(rows)
        correlations = get_daily_correlations(rows)

        # .. and each row states whether its own values meet their targets.
        rows = add_daily_statuses(rows)

        self.response.payload = {
            'period': {
                'days': days,
                'since': since,
                'until': until,
            },
            'facility': facilities[facility_code],
            'statistics': statistics,
            f'{Correlated_Measure}_correlations': correlations,
            'rows': rows,
        }

# ################################################################################################################################

class ReviewQuality(Service):
    """ Reports care outcomes, safety events, complaints and overdue actions for the current period
    and the preceding period of the same length. Omit facility_code for the whole network or pass one of the codes
    HC-01 to HC-08. Pass days for a period from 1 to 28 days, 7 by default. The assessment gives each measure
    its definition, its current and previous value, the change, whether the change is an improvement and,
    for a measure with a target, whether the current value meets the target. healthcare.list-facilities returns
    the code of each facility with its name, city and region.
    """
    name = 'healthcare.review-quality'

    input = '-facility_code', Int('-days')

    def handle(self) -> 'None':

        days          = resolve_days(self.request.input.days or Default_Days)
        facility_code = self.request.input.facility_code
        period        = get_period(days)

        warehouse = self.out.sql[SQL_Warehouse]
        facilities = get_facilities(warehouse)

        current, previous = get_period_rows(warehouse, get_quality, facility_code, period)
        current           = add_facility_details(current, facilities)
        previous          = add_facility_details(previous, facilities)
        current           = add_quality_measures(current)
        previous          = add_quality_measures(previous)

        self.response.payload = get_report(period, facility_code, facilities, summarize_quality, current, previous)

# ################################################################################################################################

class AssessWorkforce(Service):
    """ Reports staffing coverage, absence, agency work and vacancies for the current period and the preceding period
    of the same length. Omit facility_code for the whole network or pass one of the codes HC-01 to HC-08.
    Pass days for a period from 1 to 28 days, 7 by default. The assessment gives each measure its definition,
    its current and previous value, the change, whether the change is an improvement and, for a measure
    with a target, whether the current value meets the target. healthcare.list-facilities returns the code
    of each facility with its name, city and region.
    """
    name = 'healthcare.assess-workforce'

    input = '-facility_code', Int('-days')

    def handle(self) -> 'None':

        days          = resolve_days(self.request.input.days or Default_Days)
        facility_code = self.request.input.facility_code
        period        = get_period(days)

        warehouse = self.out.sql[SQL_Warehouse]
        workforce = self.out.sql[SQL_Workforce]
        facilities = get_facilities(warehouse)

        current, previous = get_period_rows(workforce, get_workforce, facility_code, period)
        current           = add_facility_details(current, facilities)
        previous          = add_facility_details(previous, facilities)
        current           = add_workforce_measures(current)
        previous          = add_workforce_measures(previous)

        self.response.payload = get_report(period, facility_code, facilities, summarize_workforce, current, previous)

# ################################################################################################################################

class TrackFinance(Service):
    """ Reports contract delivery, care registration, billing and operating margin for the current period
    and the preceding period of the same length. Monetary amounts have no currency recorded. Omit facility_code
    for the whole network or pass one of the codes HC-01 to HC-08. Pass days for a period from 1 to 28 days,
    7 by default. The assessment gives each measure its definition, its current and previous value, the change,
    whether the change is an improvement and, for a measure with a target, whether the current value meets the target.
    healthcare.list-facilities returns the code of each facility with its name, city and region.
    """
    name = 'healthcare.track-finance'

    input = '-facility_code', Int('-days')

    def handle(self) -> 'None':

        days          = resolve_days(self.request.input.days or Default_Days)
        facility_code = self.request.input.facility_code
        period        = get_period(days)

        warehouse = self.out.sql[SQL_Warehouse]
        finance   = self.out.sql[SQL_Finance]
        facilities = get_facilities(warehouse)

        current, previous = get_period_rows(finance, get_finance, facility_code, period)
        current           = add_facility_details(current, facilities)
        previous          = add_facility_details(previous, facilities)
        current           = add_finance_measures(current)
        previous          = add_finance_measures(previous)

        self.response.payload = get_report(period, facility_code, facilities, summarize_finance, current, previous)

# ################################################################################################################################

class ListFacilities(Service):
    """ Returns every healthcare facility with its code, name, city, region and service capacity. The code is
    the value the facility_code parameter of the other healthcare tools takes.
    """
    name = 'healthcare.list-facilities'

    def handle(self) -> 'None':

        warehouse  = self.out.sql[SQL_Warehouse]
        facilities = get_facilities(warehouse)

        self.response.payload = {
            'facilities': list(facilities.values()),
        }

# ################################################################################################################################

class ListRegions(Service):
    """ Returns every region with the code and name of each facility in it. The healthcare tools report
    by facility code, and a regional figure is obtained by calling them for the facilities of the region.
    """
    name = 'healthcare.list-regions'

    def handle(self) -> 'None':

        warehouse  = self.out.sql[SQL_Warehouse]
        facilities = get_facilities(warehouse)

        self.response.payload = {
            'regions': group_facilities(facilities, 'region'),
        }

# ################################################################################################################################

class ListCities(Service):
    """ Returns every city with its region and the code and name of each facility in it. The healthcare tools
    report by facility code, and a city figure is obtained by calling them for the facilities of the city.
    """
    name = 'healthcare.list-cities'

    def handle(self) -> 'None':

        warehouse  = self.out.sql[SQL_Warehouse]
        facilities = get_facilities(warehouse)

        self.response.payload = {
            'cities': group_facilities(facilities, 'city', 'region'),
        }

# ################################################################################################################################

class ListMeasures(Service):
    """ Returns every measure the healthcare tools report - its name, its group, the tool that reports it,
    its definition, whether a higher or a lower value is better and, for a measure with a target, the target
    and whether the target is a minimum or a maximum.
    """
    name = 'healthcare.list-measures'

    def handle(self) -> 'None':

        self.response.payload = {
            'measures': list_measures(),
        }

# ################################################################################################################################
# ################################################################################################################################
