# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The import and the removal of the Workflows demo - the services of its workflows, the workflows themselves deployed
# into the workflow engine, and the REST channels and MCP gateways that start them, with the API key, bearer token
# and security groups of those channels, imported through enmasse.

# stdlib
import os
from contextlib import closing
from logging import getLogger
from shutil import copyfile
from time import sleep

# Zato
from zato.common.api import CONNECTION, GENERIC, Groups, Workflow_Handler
from zato.common.demo.workflows import Banking_Services_File_Name, Channel_Type_MCP, Channel_Type_REST, \
    Document_Diagram_Suffix, Document_Properties_Suffix, Documents_Directory_Name, get_channel_object_name, \
    get_channel_object_names, get_deployment_order, get_document_file_stem, get_mcp_group_names, get_service_names, \
    get_starting_workflow, MCP_Security_Name, REST_Security_Name, Telco_Services_File_Name, Workflows
from zato.common.odb.model import GenericConn, GenericObject, HTTPSOAP, SecurityBase, Service
from zato.common.typing_ import cast_
from zato.server.commands import CommandsFacade

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, stranydict, strintdict, strlist, strset
    from zato.server.base.parallel import ParallelServer

    any_ = any_
    ParallelServer = ParallelServer
    stranydict = stranydict
    strintdict = strintdict
    strlist = strlist
    strset = strset

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# The enmasse file with the security definitions, the security groups, the REST channels and the MCP gateways
_config_file_name = 'enmasse.yaml'

# The source file of the services of each domain and the file in the hot-deployment directory it is deployed as
_services_files = {
    'telco.py':   Telco_Services_File_Name,
    'banking.py': Banking_Services_File_Name,
}

# Hot deploy brings the services up on its own, so the import waits for them rather than assuming they are there -
# this is how long it waits.
_wait_steps = 200
_wait_step_seconds = 0.05

# ################################################################################################################################
# ################################################################################################################################

def _ensure_services(server:'ParallelServer') -> 'bool':
    """ Deploys the services and waits for all of them to come up. The files are always written,
    so a rerun replaces an earlier version in place.
    """
    package_directory = os.path.dirname(__file__)
    pickup_directory = server.hot_deploy_config.pickup_dir

    for source_name, target_name in _services_files.items():
        source_path = os.path.join(package_directory, source_name)
        target_path = os.path.join(pickup_directory, target_name)
        _ = copyfile(source_path, target_path)

    service_names = get_service_names()
    service_count = len(service_names)
    steps_left = _wait_steps

    while steps_left:

        deployed_count = 0

        for service_name in service_names:
            if server.service_store.is_deployed(service_name):
                deployed_count += 1

        if deployed_count == service_count:
            logger.info('Deployed the services of the Workflows demo to %s', pickup_directory)
            return True

        sleep(_wait_step_seconds)
        steps_left -= 1

    logger.warning('The services of the Workflows demo did not deploy from %s', pickup_directory)
    return False

# ################################################################################################################################
# ################################################################################################################################

def _read_document(path:'str') -> 'str':
    """ Returns the text of an engine document of a workflow.
    """
    with open(path) as document_file:
        out = document_file.read()

    return out

# ################################################################################################################################

def _deploy_workflows(server:'ParallelServer') -> 'None':
    """ Deploys each workflow into the workflow engine as its Mermaid diagram with its properties, each called workflow
    before the workflow that calls it. A workflow deployed before with the same documents keeps its version.
    """
    documents_directory = os.path.join(os.path.dirname(__file__), Documents_Directory_Name)

    for workflow in get_deployment_order():

        name = workflow['name']
        stem = get_document_file_stem(name)

        diagram_path = os.path.join(documents_directory, stem + Document_Diagram_Suffix)
        properties_path = os.path.join(documents_directory, stem + Document_Properties_Suffix)

        request = {
            'diagram': _read_document(diagram_path),
            'properties': _read_document(properties_path),
        }

        response = server.invoke(Workflow_Handler.Service_Deploy, request)
        logger.info('Deployed workflow `%s` of the Workflows demo as version %s', name, response['version'])

# ################################################################################################################################

def import_demo_workflows(server:'ParallelServer') -> 'stranydict':
    """ Sets up the Workflows demo - its services, then its workflows, then its security definitions,
    security groups, REST channels and MCP gateways.
    """

    # The steps of the workflows invoke the services, so the services are deployed first ..
    services_deployed = _ensure_services(server)

    # .. the REST channels are handled by the workflows, so the workflows are deployed next ..
    if services_deployed:
        _deploy_workflows(server)

    # .. and everything else is imported through enmasse.
    config_path = os.path.join(os.path.dirname(__file__), _config_file_name)

    facade = CommandsFacade()
    facade.init(server)

    result = facade.run_enmasse_sync_import(config_path)

    if not result.is_ok:
        logger.warning('Workflows demo: enmasse failed, stdout=%s, stderr=%s', result.stdout.strip(), result.stderr.strip())

    out = {
        'services_deployed': services_deployed,
        'is_ok': result.is_ok,
    }

    return out

# ################################################################################################################################

def remove_demo_workflows(server:'ParallelServer') -> 'stranydict':
    """ Removes what the Workflows demo created.
    """
    rest_names = get_channel_object_names(Channel_Type_REST)
    gateway_names = get_channel_object_names(Channel_Type_MCP)
    group_names = get_mcp_group_names()
    service_names = get_service_names()

    http_name_column = cast_('any_', HTTPSOAP.name)
    gateway_name_column = cast_('any_', GenericConn.name)
    group_name_column = cast_('any_', GenericObject.name)
    service_name_column = cast_('any_', Service.name)

    with closing(server.odb.session()) as session:

        rest_rows = session.query(HTTPSOAP.id, HTTPSOAP.name).\
            filter(http_name_column.in_(rest_names)).\
            filter(HTTPSOAP.connection==CONNECTION.CHANNEL).\
            all()

        gateway_rows = session.query(GenericConn.id, GenericConn.name).\
            filter(gateway_name_column.in_(gateway_names)).\
            filter(GenericConn.type_==GENERIC.CONNECTION.TYPE.GATEWAY_MCP).\
            all()

        group_rows = session.query(GenericObject.id, GenericObject.name).\
            filter(group_name_column.in_(group_names)).\
            filter(GenericObject.type_==Groups.Type.Group_Parent).\
            filter(GenericObject.subtype==Groups.Type.API_Clients).\
            all()

        rest_security_rows = session.query(SecurityBase.id, SecurityBase.name).\
            filter(SecurityBase.name==REST_Security_Name).\
            all()

        mcp_security_rows = session.query(SecurityBase.id, SecurityBase.name).\
            filter(SecurityBase.name==MCP_Security_Name).\
            all()

        service_rows = session.query(Service.id, Service.name).\
            filter(service_name_column.in_(service_names)).\
            all()

    deleted:'strlist' = []

    # The REST channels and the gateways go first, the gateways together with their own REST channels ..
    for channel_id, channel_name in rest_rows:
        _ = server.invoke('zato.http-soap.delete', {'id': channel_id})
        deleted.append(channel_name)

    for gateway_id, gateway_name in gateway_rows:
        _ = server.invoke('zato.generic.connection.delete', {'id': gateway_id})
        deleted.append(gateway_name)

    # .. the groups follow once no gateway uses them ..
    for group_id, group_name in group_rows:
        _ = server.invoke('zato.groups.delete', {'id': group_id})
        deleted.append(group_name)

    # .. then the API key and the bearer token ..
    for security_id, security_name in rest_security_rows:
        _ = server.invoke('zato.security.apikey.delete', {'id': security_id})
        deleted.append(security_name)

    for security_id, security_name in mcp_security_rows:
        _ = server.invoke('zato.security.oauth.delete', {'id': security_id})
        deleted.append(security_name)

    # .. the files of the services ..
    pickup_directory = server.hot_deploy_config.pickup_dir

    for file_name in _services_files.values():
        file_path = os.path.join(pickup_directory, file_name)
        if os.path.exists(file_path):
            os.remove(file_path)

    # .. and the services themselves, once nothing invokes them.
    for service_id, service_name in service_rows:
        _ = server.invoke('zato.service.delete', {'id': service_id})
        deleted.append(service_name)

    out = {'deleted': deleted}
    return out

# ################################################################################################################################
# ################################################################################################################################

def _get_channel_ids(server:'ParallelServer') -> 'strintdict':
    """ Returns the id of each REST channel and of each MCP gateway of the demo that exists, by its name.
    """
    rest_names = get_channel_object_names(Channel_Type_REST)
    gateway_names = get_channel_object_names(Channel_Type_MCP)

    http_name_column = cast_('any_', HTTPSOAP.name)
    gateway_name_column = cast_('any_', GenericConn.name)

    with closing(server.odb.session()) as session:

        rest_rows = session.query(HTTPSOAP.id, HTTPSOAP.name).\
            filter(http_name_column.in_(rest_names)).\
            filter(HTTPSOAP.connection==CONNECTION.CHANNEL).\
            all()

        gateway_rows = session.query(GenericConn.id, GenericConn.name).\
            filter(gateway_name_column.in_(gateway_names)).\
            filter(GenericConn.type_==GENERIC.CONNECTION.TYPE.GATEWAY_MCP).\
            all()

    # Our response to produce
    out:'strintdict' = {}

    for object_id, object_name in rest_rows + gateway_rows:
        out[object_name] = object_id

    return out

# ################################################################################################################################

def get_existing_workflow_names(server:'ParallelServer', names:'strlist') -> 'strset':
    """ Returns the names of the workflows of the demo whose REST channel or MCP gateway exists, a called workflow
    by the channel of the workflow that calls it.
    """
    channel_ids = _get_channel_ids(server)

    # Our response to produce
    out:'strset' = set()

    for workflow in Workflows:
        if workflow['name'] in names:
            starting_workflow = get_starting_workflow(workflow)
            object_name = get_channel_object_name(starting_workflow)
            if object_name in channel_ids:
                out.add(workflow['name'])

    return out

# ################################################################################################################################

def get_existing_service_names(server:'ParallelServer', names:'strlist') -> 'strset':
    """ Returns the names of the services of the demo that are deployed.
    """
    service_name_column = cast_('any_', Service.name)

    with closing(server.odb.session()) as session:
        rows = session.query(Service.name).\
            filter(service_name_column.in_(names)).\
            all()

    # Our response to produce
    out:'strset' = set()

    for (name,) in rows:
        out.add(name)

    return out

# ################################################################################################################################

def get_demo_workflows_state(server:'ParallelServer') -> 'stranydict':
    """ Returns whether the Workflows demo is imported and the id of each of its REST channels and MCP gateways
    that exists, by its name - what the Workflows screens of the Dashboard show the demo from.
    """
    channel_ids = _get_channel_ids(server)

    first_workflow = Workflows[0]
    presence_name = get_channel_object_name(first_workflow)

    out = {
        'is_present': presence_name in channel_ids,
        'channel_ids': channel_ids,
    }

    return out

# ################################################################################################################################
# ################################################################################################################################
