# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from typing import NamedTuple
from urllib.parse import urlencode

# Django
from django.http import HttpResponse, HttpResponseServerError
from django.urls import reverse

# Zato
from zato.common.api import Groups
from zato.common.json_internal import dumps

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, strdict

    any_ = any_
    strdict = strdict

# ################################################################################################################################
# ################################################################################################################################

class ObjectType(NamedTuple):
    """ How objects of one type are shown and where their listing is.
    """
    chip: 'str'
    family: 'str'
    url_name: 'str'
    parameters: 'strdict'
    url_args: 'tuple[str, ...]' = ()

# ################################################################################################################################
# ################################################################################################################################

def _generic(chip:'str', family:'str', url_name:'str', type_:'str') -> 'ObjectType':
    """ A type of generic connections, whose listing requires the type on input.
    """
    out = ObjectType(chip, family, url_name, {'type_': type_})
    return out

# ################################################################################################################################

def _http_soap(chip:'str', family:'str', connection:'str', transport:'str') -> 'ObjectType':
    """ A type of REST or SOAP objects which all share one listing.
    """
    parameters = {'connection': connection, 'transport': transport}

    out = ObjectType(chip, family, 'http-soap', parameters)
    return out

# ################################################################################################################################

_object_types = {
    'service': ObjectType('Service', 'service', 'service', {}),

    'channel-plain_http':           _http_soap('REST channel', 'channel', 'channel', 'plain_http'),
    'channel-soap':                 _http_soap('SOAP channel', 'channel', 'channel', 'soap'),
    'channel-amqp':                 ObjectType('AMQP channel', 'channel', 'channel-amqp', {}),
    'channel-azure-service-bus':    ObjectType('Azure channel', 'channel', 'channel-azure-service-bus', {}),
    'channel-hl7-mllp':             _generic('HL7 channel', 'channel', 'channel-hl7-mllp', 'channel-hl7-mllp'),
    'channel-ibm-mq':               _generic('IBM MQ channel', 'channel', 'channel-ibm-mq', 'channel-ibm-mq'),
    'channel-kafka':                _generic('Kafka channel', 'channel', 'channel-kafka', 'channel-kafka'),
    'gateway-mcp':                  _generic('MCP gateway', 'ai', 'gateway-mcp', 'gateway-mcp'),

    'outgoing-plain_http':          _http_soap('REST outgoing', 'outgoing', 'outgoing', 'plain_http'),
    'outgoing-soap':                ObjectType('SOAP outgoing', 'outgoing', 'out-soap', {}),
    'outconn-amqp':                 ObjectType('AMQP outgoing', 'outgoing', 'out-amqp', {}),
    'outconn-azure-service-bus':    ObjectType('Azure outgoing', 'outgoing', 'out-azure-service-bus', {}),
    'outconn-es':                   _generic('ElasticSearch', 'data', 'out-es', 'outconn-es'),
    'outconn-ftp':                  _generic('FTP', 'file', 'out-ftp', 'outconn-ftp'),
    'outconn-graphql':              _generic('GraphQL', 'outgoing', 'out-graphql', 'outconn-graphql'),
    'outconn-grpc':                 _generic('gRPC', 'outgoing', 'out-grpc', 'outconn-grpc'),
    'outconn-hl7-fhir':             _generic('HL7 FHIR', 'outgoing', 'outgoing-hl7-fhir', 'outconn-hl7-fhir'),
    'outconn-hl7-mllp':             _generic('HL7 outgoing', 'outgoing', 'outgoing-hl7-mllp', 'outconn-hl7-mllp'),
    'outconn-ibm-mq':               _generic('IBM MQ outgoing', 'outgoing', 'out-ibm-mq', 'outconn-ibm-mq'),
    'outconn-kafka':                _generic('Kafka outgoing', 'outgoing', 'out-kafka', 'outconn-kafka'),
    'outconn-ldap':                 _generic('LDAP', 'outgoing', 'out-ldap', 'outconn-ldap'),
    'outconn-llm':                  _generic('LLM', 'ai', 'out-llm', 'outconn-llm'),
    'outconn-mongodb':              _generic('MongoDB', 'data', 'out-mongodb', 'outconn-mongodb'),
    'outconn-odata':                _generic('OData', 'outgoing', 'out-odata', 'outconn-odata'),
    'outconn-odoo':                 ObjectType('Odoo', 'outgoing', 'out-odoo', {}),
    'outconn-sap':                  _generic('SAP', 'outgoing', 'out-sap', 'outconn-sap'),
    'outconn-sftp':                 _generic('SFTP', 'file', 'out-sftp', 'outconn-sftp'),
    'outconn-smb':                  _generic('SMB', 'file', 'out-smb', 'outconn-smb'),
    'outconn-sql':                  ObjectType('SQL', 'outgoing', 'out-sql', {}),
    'email-imap':                   ObjectType('IMAP', 'messaging', 'email-imap', {}),
    'email-smtp':                   ObjectType('SMTP', 'messaging', 'email-smtp', {}),
    'chat-slack':                   _generic('Slack', 'messaging', 'chat-slack', 'chat-slack'),
    'chat-microsoft-teams':         _generic('Teams', 'messaging', 'chat-microsoft-teams', 'chat-microsoft-teams'),
    'cloud-aws':                    _generic('AWS', 'cloud', 'cloud-aws', 'cloud-aws'),
    'cloud-confluence':             _generic('Confluence', 'cloud', 'cloud-confluence', 'cloud-confluence'),
    'cloud-jira':                   _generic('Jira', 'cloud', 'cloud-jira', 'cloud-jira'),
    'cloud-microsoft-365':          _generic('Microsoft 365', 'cloud', 'cloud-microsoft-365', 'cloud-microsoft-365'),
    'cloud-microsoft-fabric':       _generic('Fabric', 'cloud', 'cloud-microsoft-fabric', 'cloud-microsoft-fabric'),
    'cloud-microsoft-power-automate': _generic(
        'Power Automate', 'cloud', 'cloud-microsoft-power-automate', 'cloud-microsoft-power-automate'),
    'cloud-salesforce':             _generic('Salesforce', 'cloud', 'cloud-salesforce', 'cloud-salesforce'),
    'keysight-vision':              ObjectType('Keysight', 'vendor', 'vendors-keysight-vision', {}),

    'security-apikey':              ObjectType('API key', 'security', 'security-apikey', {}),
    'security-basic_auth':          ObjectType('Basic Auth', 'security', 'security-basic-auth', {}),
    'security-oauth':               ObjectType('Bearer token', 'security', 'security-oauth-outconn-client-credentials', {}),
    'security-spnego':              ObjectType('Kerberos', 'security', 'security-spnego', {}),
    'security-mtls':                ObjectType('mTLS', 'security', 'security-mtls', {}),
    'security-ntlm':                ObjectType('NTLM', 'security', 'security-ntlm', {}),
    'security-wss':                 ObjectType('WS-Security', 'security', 'security-wss', {}),
    'group':                        ObjectType('Group', 'security', 'groups', {}, (Groups.Type.API_Clients,)),
    'quota-tier':                   ObjectType('Quota tier', 'security', 'security-tier', {}),

    'pubsub-topic':                 ObjectType('Topic', 'pubsub', 'pubsub-topic', {}),
    'pubsub-permission':            ObjectType('Permission', 'pubsub', 'pubsub-permission', {}),
    'pubsub-subscription':          ObjectType('Subscription', 'pubsub', 'pubsub-subscription', {}),

    'scheduler-job':                ObjectType('Scheduler job', 'scheduler', 'scheduler', {}),
    'on-prem-gateway':              ObjectType('On-prem gateway', 'system', 'on-prem-gateway', {}),
}

# ################################################################################################################################
# ################################################################################################################################

def objects(req:'any_') -> 'HttpResponse':
    """ Returns all the objects that the command palette searches by name.
    """
    response = req.zato.client.invoke('zato.object-names.get-list')

    if not response.ok:
        out = HttpResponseServerError(response.details)
        return out

    items = []

    for item in response.data:

        # Objects of types without a page in the menu are not returned
        if object_type := _object_types.get(item['object_type']):

            path = reverse(object_type.url_name, args=object_type.url_args)

            parameters = dict(object_type.parameters)
            parameters['query'] = item['query']
            query_string = urlencode(parameters)

            items.append({
                'name':   item['name'],
                'chip':   object_type.chip,
                'family': object_type.family,
                'url':    f'{path}?{query_string}',
            })

    body = dumps({'items': items})

    out = HttpResponse(body, content_type='application/json')
    return out

# ################################################################################################################################
# ################################################################################################################################
