# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The import and the removal of the Events demo - the services and the rules, deployed from their pickup directories,
# and the scheduler jobs that invoke the services that report traffic, imported through enmasse.

# stdlib
import os
from contextlib import closing
from logging import getLogger
from shutil import copyfile
from time import sleep

# Zato
from zato.common.api import Event_Rules
from zato.common.odb.model import GenericObject, Job, Service
from zato.common.typing_ import cast_
from zato.server.commands import CommandsFacade
from zato.server.demo_events.common import (
    Event_Names,
    Job_Names,
    Logistics_Services_File_Name,
    Rule_Names,
    Rules_File_Name,
    Service_Names,
    Wellness_Services_File_Name,
)

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, callable_, stranydict, strlist, strset
    from zato.server.base.parallel import ParallelServer

    any_ = any_
    callable_ = callable_
    ParallelServer = ParallelServer
    stranydict = stranydict
    strlist = strlist
    strset = strset

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# The enmasse file with the scheduler jobs, and the source file of the rules
_config_file_name = 'enmasse.yaml'
_rules_file_name  = 'demo.zrules'

# The source file of the services of each company and the file in the hot-deployment directory it is deployed as
_services_files = {
    'logistics.py': Logistics_Services_File_Name,
    'wellness.py':  Wellness_Services_File_Name,
}

# Services and rules are deployed by the listener of the pickup directories, and the import waits for them this long
_wait_steps = 400
_wait_step_seconds = 0.05

# ################################################################################################################################
# ################################################################################################################################

class EventsDemoError(Exception):
    """ Raised when a part of the Events demo cannot be imported or removed.
    """

# ################################################################################################################################
# ################################################################################################################################

def _wait_until_empty(get_names:'callable_') -> 'strlist':
    """ Waits until a function returns no names and returns the names that remain when the time is over.
    """
    # Our response to produce
    out:'strlist' = []

    for _ in range(_wait_steps):

        out = get_names()
        if not out:
            break

        sleep(_wait_step_seconds)

    return out

# ################################################################################################################################

def _get_source_path(file_name:'str') -> 'str':
    out = os.path.join(os.path.dirname(__file__), file_name)
    return out

# ################################################################################################################################

def _get_rules_path(server:'ParallelServer') -> 'str':
    """ Returns the path of the file of rules in the pickup directory of rules.
    """
    out = os.path.join(server.base_dir, 'pickup', 'incoming', Event_Rules.Directory, Rules_File_Name)
    return out

# ################################################################################################################################

def get_existing_event_rule_names(server:'ParallelServer', names:'strlist') -> 'strset':
    """ Returns which of the given rules are deployed.
    """
    rule_name_column = cast_('any_', GenericObject.name)

    with closing(server.odb.session()) as session:
        rows = session.query(GenericObject.name).\
            filter(rule_name_column.in_(names)).\
            filter(GenericObject.type_==Event_Rules.Type_Rule).\
            all()

    # Our response to produce
    out:'strset' = set()

    for (name,) in rows:
        out.add(name)

    return out

# ################################################################################################################################

def _deploy_services(server:'ParallelServer') -> 'None':
    """ Deploys the services and waits for all of them. The files are always written, so a rerun replaces
    an earlier version in place.
    """
    def _get_missing() -> 'strlist':
        out:'strlist' = []

        for service_name in Service_Names:
            if not server.service_store.is_deployed(service_name):
                out.append(service_name)

        return out

    pickup_directory = server.hot_deploy_config.pickup_dir

    for source_name, target_name in _services_files.items():
        source_path = _get_source_path(source_name)
        target_path = os.path.join(pickup_directory, target_name)
        _ = copyfile(source_path, target_path)

    if missing := _wait_until_empty(_get_missing):
        raise EventsDemoError(f'The services of the Events demo were not deployed from {pickup_directory} -> {missing}')

    logger.info('Deployed the services of the Events demo from %s', pickup_directory)

# ################################################################################################################################

def _import_jobs(server:'ParallelServer') -> 'None':
    """ Creates the scheduler jobs that invoke the services that report traffic.
    """
    facade = CommandsFacade()
    facade.init(server)

    config_path = _get_source_path(_config_file_name)
    result = facade.run_enmasse_sync_import(config_path)

    if not result.is_ok:
        stdout = result.stdout.strip()
        stderr = result.stderr.strip()
        raise EventsDemoError(f'The scheduler jobs of the Events demo were not imported, stdout={stdout}, stderr={stderr}')

# ################################################################################################################################

def _deploy_rules(server:'ParallelServer') -> 'None':
    """ Deploys the rules and waits for all of them.
    """
    def _get_missing() -> 'strlist':
        existing = get_existing_event_rule_names(server, Rule_Names)
        out:'strlist' = []

        for rule_name in Rule_Names:
            if rule_name not in existing:
                out.append(rule_name)

        return out

    source_path = _get_source_path(_rules_file_name)
    rules_path = _get_rules_path(server)
    _ = copyfile(source_path, rules_path)

    if missing := _wait_until_empty(_get_missing):
        raise EventsDemoError(f'The rules of the Events demo were not deployed from {rules_path} -> {missing}')

    logger.info('Deployed the rules of the Events demo from %s', rules_path)

# ################################################################################################################################

def import_demo_events(server:'ParallelServer') -> 'stranydict':
    """ Sets up the Events demo - its services, then the scheduler jobs that invoke them, then its rules,
    whose presence is therefore that of the whole demo.
    """
    _deploy_services(server)
    _import_jobs(server)
    _deploy_rules(server)

    out = {'is_ok': True}
    return out

# ################################################################################################################################

def _remove_rules(server:'ParallelServer') -> 'strlist':
    """ Deletes the rules and the definitions of names by deploying their file without any contents.
    """
    def _get_remaining() -> 'strlist':
        existing = get_existing_event_rule_names(server, Rule_Names)
        out = sorted(existing)

        return out

    rules_path = _get_rules_path(server)
    out = _get_remaining()

    if out:
        with open(rules_path, 'w') as rules_file:
            _ = rules_file.write('\n')

        if remaining := _wait_until_empty(_get_remaining):
            raise EventsDemoError(f'The rules of the Events demo were not deleted through {rules_path} -> {remaining}')

    if os.path.exists(rules_path):
        os.remove(rules_path)

    return out

# ################################################################################################################################

def _remove_services(server:'ParallelServer') -> 'strlist':
    """ Deletes the services along with the files they were deployed from.
    """
    pickup_directory = server.hot_deploy_config.pickup_dir

    for file_name in _services_files.values():
        file_path = os.path.join(pickup_directory, file_name)
        if os.path.exists(file_path):
            os.remove(file_path)

    service_name_column = cast_('any_', Service.name)

    with closing(server.odb.session()) as session:
        rows = session.query(Service.id, Service.name).\
            filter(service_name_column.in_(Service_Names)).\
            all()

    # Our response to produce
    out:'strlist' = []

    for service_id, service_name in rows:
        _ = server.invoke('zato.service.delete', {'id': service_id})
        out.append(service_name)

    return out

# ################################################################################################################################

def _remove_jobs(server:'ParallelServer') -> 'strlist':
    """ Deletes the scheduler jobs.
    """
    job_name_column = cast_('any_', Job.name)

    with closing(server.odb.session()) as session:
        rows = session.query(Job.id, Job.name).\
            filter(job_name_column.in_(Job_Names)).\
            all()

    # Our response to produce
    out:'strlist' = []

    for job_id, job_name in rows:
        _ = server.invoke('zato.scheduler.job.delete', {'id': job_id})
        out.append(job_name)

    return out

# ################################################################################################################################

def _remove_event_names(server:'ParallelServer') -> 'strlist':
    """ Deletes the events and the values with their past records.
    """
    # Our response to produce
    out:'strlist' = []

    for item in server.invoke(Event_Rules.Service_Name_Get_List, {}):
        name = item['name']

        if name in Event_Names:
            _ = server.invoke(Event_Rules.Service_Name_Delete, {'name': name})
            out.append(name)

    return out

# ################################################################################################################################

def remove_demo_events(server:'ParallelServer') -> 'stranydict':
    """ Removes what the Events demo created.
    """
    # Nothing reports traffic without the jobs, so they are deleted first ..
    deleted = _remove_jobs(server)

    # .. the rules follow, because they read the names and invoke the services ..
    deleted.extend(_remove_rules(server))
    deleted.extend(_remove_services(server))

    # .. and the names are deleted once nothing uses them.
    deleted.extend(_remove_event_names(server))

    out = {'deleted': deleted}
    return out

# ################################################################################################################################
# ################################################################################################################################
