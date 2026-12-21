# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from contextlib import closing

# Zato
from zato.common.api import CONNECTION, FileTransfer, GENERIC, KAFKA, URL_TYPE, Workflow_Handler
from zato.common.odb.model import GenericConn, HTTPSOAP, Job
from zato.common.util.sql import parse_instance_opaque_attr
from zato.common.util.workflow_handler import validate_handler, validate_handler_keys
from zato.common.worker_slot import is_config_process
from zato.server.queue_bridge.recv import parse_routing
from zato.server.service.internal import AdminService
from zato.server.workflow_query import check_workflow_in_process, query_workflow_is_deployed

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.common.typing_ import any_, anylist, stranydict, strdictlist
    from zato.server.service import Service

# ################################################################################################################################
# ################################################################################################################################

def ensure_workflow_is_deployed(service:'Service', workflow_name:'str') -> 'None':
    """ Rejects the name of a workflow that is not deployed. Without the workflow engine in the server,
    the service that checks it does not exist and every workflow is rejected.
    """
    service_store = service.server.service_store

    if not service_store.is_deployed(Workflow_Handler.Service_Check):
        msg = f'Workflow `{workflow_name}` cannot be a handler because the workflow engine is not installed'
        raise Exception(msg)

    # The engine runs in the worker only, so the config process asks the worker ..
    if is_config_process():
        is_deployed = query_workflow_is_deployed(service.server, workflow_name)

    # .. and any other process checks it in its own engine.
    else:
        is_deployed = check_workflow_in_process(service.server, workflow_name)

    if not is_deployed:
        msg = f'Workflow `{workflow_name}` is not deployed'
        raise Exception(msg)

# ################################################################################################################################

def ensure_handler(service:'Service', service_name:'any_', workflow_name:'any_', object_description:'str') -> 'None':
    """ Rejects an object that does not name exactly one of a service and a workflow, or that names a workflow
    which is not deployed.
    """
    validate_handler(service_name, workflow_name, object_description)

    if workflow_name:
        ensure_workflow_is_deployed(service, workflow_name)

# ################################################################################################################################

def ensure_handler_keys(service:'Service', data:'stranydict', object_description:'str') -> 'None':
    """ Rejects a dictionary that does not have exactly one of the keys of a service and of a workflow,
    or whose workflow is not deployed.
    """
    validate_handler_keys(data, object_description)

    if workflow_name := data.get(Workflow_Handler.Key_Workflow):
        ensure_workflow_is_deployed(service, workflow_name)

# ################################################################################################################################

def ensure_handler_list(service:'Service', data_list:'anylist', object_description:'str') -> 'None':
    """ Applies ensure_handler_keys to each dictionary of a list, e.g. to the routing rules of a Kafka channel.
    """
    for data in data_list:
        ensure_handler_keys(service, data, object_description)

# ################################################################################################################################
# ################################################################################################################################

# The type of each channel that refers to a workflow, by its transport
_channel_ref_type = {
    URL_TYPE.PLAIN_HTTP: Workflow_Handler.Ref_Channel_REST,
    URL_TYPE.SOAP: Workflow_Handler.Ref_Channel_SOAP,
}

# The types of the connections that have file transfer schedules
_file_transfer_conn_types = tuple(FileTransfer.Scheduler.Job_Prefix)

# ################################################################################################################################
# ################################################################################################################################

def _new_reference(object_type:'str', name:'str', detail:'str') -> 'stranydict':
    """ Returns one object that refers to a workflow - its type, its name and the part of it that names the workflow.
    """
    out = {
        'object_type': object_type,
        'name': name,
        'detail': detail,
    }

    return out

# ################################################################################################################################
# ################################################################################################################################

class GetReferences(AdminService):
    """ Returns the REST and SOAP channels, the scheduler jobs, the Kafka channels, the file transfer schedules
    and the HL7 MLLP channels that name a workflow as their handler, and the workflow tools of MCP gateways that start it.
    """
    name = Workflow_Handler.Service_Get_References

    input = 'workflow_name'

    def _get_channel_references(self, session:'SASession', workflow_name:'str') -> 'strdictlist':
        """ Returns the REST and SOAP channels handled by the workflow.
        """
        out:'strdictlist' = []

        query = session.query(HTTPSOAP.name, HTTPSOAP.transport).\
            filter(HTTPSOAP.connection==CONNECTION.CHANNEL).\
            filter(HTTPSOAP.workflow_name==workflow_name).\
            order_by(HTTPSOAP.name)

        for item in query.all():
            reference = _new_reference(_channel_ref_type[item.transport], item.name, '')
            out.append(reference)

        return out

    def _get_job_references(self, session:'SASession', workflow_name:'str') -> 'strdictlist':
        """ Returns the scheduler jobs handled by the workflow.
        """
        out:'strdictlist' = []

        query = session.query(Job.name).\
            filter(Job.workflow_name==workflow_name).\
            order_by(Job.name)

        for item in query.all():
            reference = _new_reference(Workflow_Handler.Ref_Scheduler_Job, item.name, '')
            out.append(reference)

        return out

    def _get_kafka_references(self, session:'SASession', workflow_name:'str') -> 'strdictlist':
        """ Returns the Kafka channels handled by the workflow, either themselves or through one of their routing rules.
        """
        out:'strdictlist' = []

        query = session.query(GenericConn.name, GenericConn.opaque1).\
            filter(GenericConn.type_==GENERIC.CONNECTION.TYPE.CHANNEL_KAFKA).\
            order_by(GenericConn.name)

        for item in query.all():
            opaque = parse_instance_opaque_attr(item)

            # The channel itself may be handled by the workflow ..
            if opaque[Workflow_Handler.Key_Workflow] == workflow_name:
                reference = _new_reference(Workflow_Handler.Ref_Channel_Kafka, item.name, '')
                out.append(reference)

            # .. and so may each of its routing rules.
            rules = parse_routing(opaque[KAFKA.Consumer.Field_Routing])

            for idx, rule in enumerate(rules, 1):
                if rule[KAFKA.Routing.Key_Workflow] == workflow_name:
                    reference = _new_reference(Workflow_Handler.Ref_Channel_Kafka, item.name, f'Routing rule {idx}')
                    out.append(reference)

        return out

    def _get_file_transfer_references(self, session:'SASession', workflow_name:'str') -> 'strdictlist':
        """ Returns the file transfer schedules handled by the workflow, each with the name of its connection.
        """
        out:'strdictlist' = []

        query = session.query(GenericConn.name, GenericConn.opaque1).\
            filter(GenericConn.type_.in_(_file_transfer_conn_types)).\
            order_by(GenericConn.name)

        for item in query.all():
            opaque = parse_instance_opaque_attr(item)

            # A connection without schedules has no list of them
            if FileTransfer.Scheduler.Schedules_Field not in opaque:
                continue

            # A schedule has only the key of its own handler
            for schedule in opaque[FileTransfer.Scheduler.Schedules_Field]:
                if Workflow_Handler.Key_Workflow in schedule:
                    if schedule[Workflow_Handler.Key_Workflow] == workflow_name:
                        reference = _new_reference(Workflow_Handler.Ref_File_Transfer_Schedule, schedule['name'], item.name)
                        out.append(reference)

        return out

    def _get_mllp_references(self, session:'SASession', workflow_name:'str') -> 'strdictlist':
        """ Returns the HL7 MLLP channels handled by the workflow.
        """
        out:'strdictlist' = []

        query = session.query(GenericConn.name, GenericConn.opaque1).\
            filter(GenericConn.type_==GENERIC.CONNECTION.TYPE.CHANNEL_HL7_MLLP).\
            order_by(GenericConn.name)

        for item in query.all():
            opaque = parse_instance_opaque_attr(item)

            # A channel saved without a workflow has no key of one
            if Workflow_Handler.Key_Workflow in opaque:
                if opaque[Workflow_Handler.Key_Workflow] == workflow_name:
                    reference = _new_reference(Workflow_Handler.Ref_Channel_HL7_MLLP, item.name, '')
                    out.append(reference)

        return out

    def _get_mcp_references(self, session:'SASession', workflow_name:'str') -> 'strdictlist':
        """ Returns the workflow tools that start the workflow, each with the name of its MCP gateway.
        """
        out:'strdictlist' = []

        query = session.query(GenericConn.name, GenericConn.opaque1).\
            filter(GenericConn.type_==GENERIC.CONNECTION.TYPE.GATEWAY_MCP).\
            order_by(GenericConn.name)

        for item in query.all():
            opaque = parse_instance_opaque_attr(item)

            # A gateway saved without workflow tools has no list of them
            if Workflow_Handler.Key_Tools in opaque:
                for workflow_tool in opaque[Workflow_Handler.Key_Tools]:
                    if workflow_tool[Workflow_Handler.Tool_Key_Workflow] == workflow_name:
                        tool_name = workflow_tool[Workflow_Handler.Tool_Key_Name]
                        reference = _new_reference(Workflow_Handler.Ref_MCP_Workflow_Tool, tool_name, item.name)
                        out.append(reference)

        return out

    def handle(self) -> 'None':

        workflow_name = self.request.input.workflow_name
        out:'strdictlist' = []

        with closing(self.odb.session()) as session:
            out.extend(self._get_channel_references(session, workflow_name))
            out.extend(self._get_job_references(session, workflow_name))
            out.extend(self._get_kafka_references(session, workflow_name))
            out.extend(self._get_file_transfer_references(session, workflow_name))
            out.extend(self._get_mllp_references(session, workflow_name))
            out.extend(self._get_mcp_references(session, workflow_name))

        self.response.payload = out

# ################################################################################################################################
# ################################################################################################################################
