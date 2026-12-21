# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

import logging
from contextlib import closing

logger = logging.getLogger(__name__)

default_interval_value = 0

# The name of the service of a job that a workflow handles, as the scheduler receives it
No_Service_Name = ''

class SchedulerODBAdapter:

    def __init__(self, odb):
        self.odb = odb

    def get_scheduler_jobs(self):
        from zato.common.odb.model import Job, IntervalBasedJob
        from zato.common.util.sql import parse_instance_opaque_attr

        with closing(self.odb.session()) as session:
            jobs = session.query(Job).all()

            result = {}
            for job in jobs:
                entry = {
                    'name': job.name,
                    'is_active': job.is_active,
                    'job_type': job.job_type,
                    'service': job.service.name if job.service else No_Service_Name,
                    'workflow': job.workflow_name,
                    'start_date': job.start_date.isoformat() if job.start_date else '',
                    'extra': job.extra or '',
                }

                opaque = parse_instance_opaque_attr(job)
                entry.update(opaque)

                interval = session.query(IntervalBasedJob).filter_by(job_id=job.id).first()
                if interval:
                    entry['weeks'] = interval.weeks if interval.weeks is not None else default_interval_value
                    entry['days'] = interval.days if interval.days is not None else default_interval_value
                    entry['hours'] = interval.hours if interval.hours is not None else default_interval_value
                    entry['minutes'] = interval.minutes if interval.minutes is not None else default_interval_value
                    entry['seconds'] = interval.seconds if interval.seconds is not None else default_interval_value
                    entry['repeats'] = interval.repeats

                result[job.id] = entry

        return result
