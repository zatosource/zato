# -*- coding: utf-8 -*-

"""
Copyright (C) 2023, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import sys
from copy import deepcopy

# Bunch
from zato.common.ext.bunch import Bunch, bunchify

# lxml
from lxml.etree import _Element as EtreeElement
from lxml.objectify import ObjectifiedElement

# Zato
from zato.common.api import IMAPAttachment, IMAPMessage, simple_types
from zato.common.marshal_.api import Model
from zato.common.model.file_transfer_ import FileTransferItem
from zato.common.json_internal import loads
from zato.common.soap.message import SOAPMessage, to_plain_dict
from zato.common.typing_ import cast_
from zato.common.util.api import make_repr
from zato.common.util.http_ import get_form_data as util_get_form_data
from zato.edifact import parse_edifact, wire_text_from
from zato.hl7v2.base import HL7Message
from zato.server.generic.api.outconn_sdk import ConnectorContainer, type_prefix as sdk_type_prefix

# Zato
from zato.input_output import ServiceInput

# ################################################################################################################################
# ################################################################################################################################

if 0:

    # stdlib
    from logging import Logger

    # Arrow
    from arrow import Arrow

    # Kombu
    from kombu.message import Message as KombuAMQPMessage

    # Zato
    from zato.common.odb.api import PoolStore
    from zato.common.typing_ import any_, anydictnone, anylistnone, callable_, stranydict, strnone
    from zato.edifact import EDIInterchange
    from zato.server.base.config_manager import ConfigManager
    from zato.server.config import ConfigDict, ConfigStore
    from zato.server.connection.chat.discord import DiscordClient
    from zato.server.connection.chat.slack import SlackClient
    from zato.server.connection.cloud.aws import AWSClient
    from zato.server.connection.cloud.microsoft_365 import Microsoft365Client
    from zato.server.connection.cloud.microsoft_fabric import MicrosoftFabricClient
    from zato.server.connection.cloud.microsoft_power_automate import MicrosoftPowerAutomateClient
    from zato.server.connection.cloud.microsoft_teams import MicrosoftTeamsClient
    from zato.server.connection.email import EMailAPI
    from zato.server.connection.facade import GraphQLFacade, KafkaFacade
    from zato.server.generic.api.outconn_llm import OutconnLLMWrapper
    from zato.server.service import AMQPFacade, Service

    # Zato
    from zato.input_output import IOProcessor

    callable_ = callable_
    strnone = strnone
    AMQPFacade = AMQPFacade
    Arrow = Arrow
    AWSClient = AWSClient
    Microsoft365Client = Microsoft365Client
    MicrosoftPowerAutomateClient = MicrosoftPowerAutomateClient
    MicrosoftTeamsClient = MicrosoftTeamsClient
    DiscordClient = DiscordClient
    SlackClient = SlackClient
    ConfigDict = ConfigDict
    ConfigManager = ConfigManager
    ConfigStore = ConfigStore
    EDIInterchange = EDIInterchange
    IOProcessor = IOProcessor
    EMailAPI = EMailAPI
    GraphQLFacade = GraphQLFacade
    KafkaFacade = KafkaFacade
    KombuAMQPMessage = KombuAMQPMessage
    Logger = Logger
    OutconnLLMWrapper = OutconnLLMWrapper
    PoolStore = PoolStore
    Service = Service

# ################################################################################################################################
# ################################################################################################################################

NOT_GIVEN = 'ZATO_NOT_GIVEN'

# ################################################################################################################################
# ################################################################################################################################

direct_payload = simple_types + (EtreeElement, ObjectifiedElement)

# The module of the FHIR R4 resources, of which a payload can be a Bundle only once some code has imported it
_fhir_resources_module = 'zato.fhir.r4_0_1.resources'

# ################################################################################################################################
# ################################################################################################################################

def _is_fhir_bundle(payload:'any_') -> 'bool':
    """ Returns True if the payload is a FHIR R4 Bundle.
    """
    out = False

    if _fhir_resources_module in sys.modules:
        fhir_resources = sys.modules[_fhir_resources_module]
        out = isinstance(payload, fhir_resources.Bundle)

    return out

# ################################################################################################################################
# ################################################################################################################################

class HTTPRequestData:
    """ Data regarding an HTTP request.
    """
    __slots__ = 'method', 'GET', 'POST', 'path', 'params', 'user_agent', 'headers', '_request_ctx'

    def __init__(self, _Bunch=Bunch):
        self.method = None # type: str
        self.GET = _Bunch()
        self.POST = _Bunch()
        self.path = None # type: str
        self.params = _Bunch()
        self.user_agent = ''
        self.headers = _Bunch()
        self._request_ctx = None # type: dict

    def init(self, request_ctx=None):
        self._request_ctx = request_ctx or {}
        self.method = request_ctx.get('REQUEST_METHOD') # type: str
        self.GET.update(request_ctx.get('zato.http.GET', {})) # type: dict
        self.POST.update(request_ctx.get('zato.http.POST', {}))
        self.path = request_ctx.get('PATH_INFO') # type: str
        self.params.update(request_ctx.get('zato.http.path_params', {}))
        self.user_agent = request_ctx.get('HTTP_USER_AGENT')
        self._extract_headers()

    def _extract_headers(self):
        for key, value in self._request_ctx.items():
            if key.startswith('HTTP_'):
                header_name = key[5:].replace('_', '-').lower()
                self.headers[header_name] = value

    def get_form_data(self) -> 'stranydict':
        return util_get_form_data(self._request_ctx)

    def __repr__(self):
        return make_repr(self)

    def to_dict(self) -> 'stranydict':
        return {
            'method': self.method,
            'GET': dict(self.GET),
            'POST': dict(self.POST),
            'path': self.path,
            'params': dict(self.params),
            'user_agent': self.user_agent,
            'headers': dict(self.headers),
        }

# ################################################################################################################################

class AMQPRequestData:
    """ Data regarding an AMQP request.
    """
    __slots__ = ('msg', 'ack', 'reject')

    def __init__(self, msg):
        # type: (KombuAMQPMessage)
        self.msg = msg
        self.ack = msg.ack
        self.reject = msg.reject

# ################################################################################################################################

class QueueRequestData:
    """ What a service's get_queue_response hook knows about the message a channel with the queue on has just stored.
    """
    __slots__ = ('msg_id',)

    def __init__(self) -> 'None':
        self.msg_id = ''

    def __repr__(self) -> 'str':
        return make_repr(self)

# ################################################################################################################################

class Request:
    """ Wraps a service request and adds some useful meta-data.
    """
    payload: 'any_'
    raw: 'any_'

    __slots__ = ('service', 'logger', 'payload', 'raw', 'input', 'cid', 'data_format', 'transport',
        'encrypt_func', 'encrypt_secrets', 'bytes_to_str_encoding', '_request_ctx', 'channel_params',
        'merge_channel_params', 'http', 'amqp', 'soap', 'queue', 'enforce_string_encoding', 'headers', '_edifact')

    def __init__(
        self,
        service, # type: Service
        data_format=None, # type: strnone
        transport=None    # type: strnone
    ) -> 'None':
        self.service = service
        self.logger = cast_('Logger', None) # This is populated in a service's update_handle
        self.payload = ''
        self.raw = ''
        self.input = None # type: any_
        self.cid = cast_('str', None)
        self.data_format = cast_('str', data_format)
        self.transport = cast_('str', transport)
        self.http = HTTPRequestData()
        self._request_ctx = cast_('stranydict', None)
        self.channel_params = cast_('stranydict', {})
        self.merge_channel_params = True
        self.amqp = cast_('AMQPRequestData', None)
        self.soap = None # type: any_

        # The message a channel with the queue on stored, empty in every other invocation
        self.queue = QueueRequestData()

        # Message headers from queue bridge channels (e.g. IBM MQ MQMD and MQRFH2 fields)
        self.headers = {} # type: stranydict
        self.encrypt_func = None
        self.encrypt_secrets = True
        self.bytes_to_str_encoding = cast_('str', None)

        # The parsed EDIFACT interchange, populated on first access
        self._edifact:'EDIInterchange | None' = None

# ################################################################################################################################

    def init(
        self,
        is_io,       # type: bool
        cid,          # type: str
        io_processor,          # type: IOProcessor | None
        data_format,  # type: str
        transport,    # type: str
        request_ctx, # type: stranydict
        encrypt_func  # type: callable_
    ) -> 'None':
        """ Initializes the object with an invocation-specific data.
        """
        self.input = ServiceInput()
        self.encrypt_func = encrypt_func

        # A service that forwards its own input to another one hands over a ServiceInput,
        # which is read as the dict of the fields it contains.
        if isinstance(self.payload, ServiceInput):
            self.payload = self.payload.to_dict()

        # The operation element that a SOAP channel hands over is read as the dict of its children, so the input
        # is built of the same shape as from any other channel. The payload keeps the message for dot access.
        if isinstance(self.payload, SOAPMessage):
            payload = to_plain_dict(self.payload)
        else:
            payload = self.payload

        # The bundle a C-CDA channel made of the document it received, the messages, attachments and files
        # that the IMAP and file transfer schedulers hand over, a model instance a publisher sent to a topic
        # and an HL7 v2 message an MLLP channel parsed on input are each the input as it is, whatever the service declares
        if isinstance(payload, (FileTransferItem, HL7Message, IMAPAttachment, IMAPMessage, Model)) or \
            _is_fhir_bundle(payload):
            self.input = payload

        elif is_io:

            parsed = io_processor.parse_input(payload or {}, data_format, extra=self.channel_params, service=self.service)

            if isinstance(parsed, Model):
                self.input = parsed
            else:
                if isinstance(parsed, dict):
                    self.input.update(parsed)
                for param, value in self.channel_params.items():
                    if param not in self.input:
                        self.input[param] = value

        # There is no I/O declaration - the parsed payload itself becomes the input.
        else:

            # A dict means parsed JSON or a SOAP body - it is exposed through input directly ..
            if isinstance(payload, dict):
                self.input.update(payload)

                # .. with channel params merged in without overriding the payload ..
                if self.merge_channel_params:
                    for param, value in self.channel_params.items():
                        if param not in self.input:
                            self.input[param] = value

            # .. a list is parsed JSON as well and it becomes the input as it is ..
            elif isinstance(payload, list):
                self.input = payload

            # .. raw text or bytes are the input exactly as received, e.g. EDIFACT or ER7 ..
            elif isinstance(payload, (str, bytes)) and payload:
                self.input = payload

            # .. and with no payload at all, the input contains channel params only.
            else:
                if self.merge_channel_params:
                    self.input.update(self.channel_params)

# ################################################################################################################################

    @property
    def raw_request(self) -> 'any_':
        return self.raw

# ################################################################################################################################

    @raw_request.setter
    def raw_request(self, value:'any_') -> 'any_':
        self.raw = value

# ################################################################################################################################

    @property
    def text(self) -> 'any_':
        return self.raw

# ################################################################################################################################

    @text.setter
    def text(self, value:'any_') -> 'any_':
        self.raw = value

# ################################################################################################################################

    @property
    def edifact(self) -> 'EDIInterchange':
        """ The incoming EDIFACT interchange, parsed on first access from whatever the channel delivered.
        """
        if self._edifact is None:
            self._edifact = self._get_edifact()

        return self._edifact

# ################################################################################################################################

    def _get_edifact(self) -> 'EDIInterchange':
        wire_text = wire_text_from(self.raw, self.payload)
        out = parse_edifact(wire_text)

        return out

# ################################################################################################################################

    def to_bunch(self):
        """ Returns a bunchified (converted into bunch.Bunch) version of self.raw,
        deep copied if it's a dict (or a subclass). Note that it makes sense to use this method
        only with dicts or JSON input.
        """
        # We have a dict
        if isinstance(self.raw, dict):
            return bunchify(deepcopy(self.raw))

        # Must be a JSON input, raises exception when attempting to load it if it's not
        return bunchify(loads(self.raw))

    # Backward-compatibility
    bunchified = to_bunch

# ################################################################################################################################
# ################################################################################################################################

class Outgoing:
    """ A container for various outgoing connections a service can access. This in fact is a thin wrapper around data
    fetched from the service's config manager.
    """
    __slots__ = ('amqp', 'graphql', 'kafka', 'odoo', 'plain_http', 'rest', 'soap', 'sql', 'ldap', '_config_manager')

    def __init__(self, amqp=None, graphql=None, kafka=None, odoo=None, plain_http=None, soap=None, sql=None,
            ldap=None, config_manager=None):

        self.amqp = cast_('AMQPFacade', amqp)

        self.graphql = cast_('GraphQLFacade', graphql)

        self.kafka = cast_('KafkaFacade', kafka)

        self.odoo = cast_('ConfigDict', odoo)

        self.rest = cast_('ConfigDict', plain_http)
        self.plain_http = self.rest

        self.soap  = cast_('ConfigDict', soap)
        self.sql   = cast_('PoolStore', sql)

        self.ldap = cast_('stranydict', ldap)

        self._config_manager = cast_('ConfigManager', config_manager)

    def __getattr__(self, name:'str') -> 'any_':
        """ Resolves attribute names that are not built-in containers as hot-deployed connector types,
        e.g. self.out.crm reaches connections of the outconn-crm type registered through the SDK.
        """

        # Names of the class's own attributes never resolve to connector types - this also prevents
        # recursion when the config manager slot itself is looked up below.
        if name.startswith('_'):
            raise AttributeError(name)

        # E.g. the crm attribute points to the outconn-crm type.
        type_ = sdk_type_prefix + name.replace('_', '-')

        # Connections of a registered type are accessed through their container ..
        if type_ in self._config_manager.sdk_connector_types:
            out = ConnectorContainer(self._config_manager.generic_conn_api[type_])
            return out

        # .. anything else is a genuine miss.
        raise AttributeError(name)

# ################################################################################################################################
# ################################################################################################################################

class Cloud:
    """ A container for cloud-related connections a service can establish.
    """
    __slots__ = 'confluence', 'jira', 'ms365'

    confluence: 'stranydict'
    jira: 'stranydict'
    ms365: 'MS365Shim'

    def __init__(self) -> 'None':
        self.ms365 = MS365Shim()

# ################################################################################################################################
# ################################################################################################################################

class MS365ConnShim:
    """ A thin shim that lets the old Microsoft 365 API run on top of Microsoft365Client - it covers
    item.conn, conn.client(), the with statement and client.refresh(), all of which map to the same client.
    """
    __slots__ = ('impl',)

    impl: 'Microsoft365Client'

    def __init__(self, impl:'Microsoft365Client') -> 'None':
        self.impl = impl

    @property
    def conn(self) -> 'MS365ConnShim':
        # The old API read .conn on the item returned by .get() - it all maps to the same object now.
        return self

    def client(self) -> 'MS365ConnShim':
        # The old API obtained a new client from the connection - it all maps to the same object now.
        return self

    def __enter__(self) -> 'MS365ConnShim':
        return self

    def __exit__(self, *ignored_args:'any_') -> 'None':
        pass

    def refresh(self) -> 'None':
        # Tokens are renewed automatically by Microsoft365Client so there is nothing to do here.
        pass

# ################################################################################################################################
# ################################################################################################################################

class MS365Shim:
    """ A thin shim that translates the old self.cloud.ms365[name] access into self.microsoft.cloud[name].
    """
    __slots__ = ('microsoft_cloud',)

    microsoft_cloud: 'MicrosoftCloudFacade'

    def get(self, name:'str') -> 'MS365ConnShim':
        client = self.microsoft_cloud[name]
        return MS365ConnShim(client)

    def __getitem__(self, name:'str') -> 'MS365ConnShim':
        return self.get(name)

# ################################################################################################################################
# ################################################################################################################################

class MicrosoftCloudFacade:
    """ The API through which Microsoft cloud connections are accessed by their names,
    e.g. self.microsoft.cloud['My Connection'].
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'Microsoft365Client':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

# ################################################################################################################################
# ################################################################################################################################

class MicrosoftPowerPlatformFacade:
    """ The API through which Microsoft Power Platform connections are accessed by their names,
    e.g. self.microsoft.power_platform['My Connection'].
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'MicrosoftPowerAutomateClient':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

# ################################################################################################################################
# ################################################################################################################################

class MicrosoftFabricFacade:
    """ The API through which Microsoft Fabric connections are accessed by their names,
    e.g. self.microsoft.fabric['My Connection'].
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'MicrosoftFabricClient':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

# ################################################################################################################################
# ################################################################################################################################

class MicrosoftTeamsFacade:
    """ The API through which Microsoft Teams connections are accessed by their names,
    e.g. self.microsoft.teams.send('My Teams', to='My Team/General', text='Hello').
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'MicrosoftTeamsClient':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

    def send(self, name:'str', to:'str', text:'str') -> 'stranydict':
        """ Sends a message through the named connection. The target is either 'Team name/Channel name'
        for channels or a chat ID for chats with people and groups. The text is HTML, which is how rich content is sent.
        """
        client = self[name]

        out = client.send(to, text)
        return out

# ################################################################################################################################
# ################################################################################################################################

class Microsoft:
    """ A container for Microsoft connections a service can establish.
    """
    __slots__ = 'cloud', 'fabric', 'power_platform', 'teams'

    cloud: 'MicrosoftCloudFacade'
    fabric: 'MicrosoftFabricFacade'
    power_platform: 'MicrosoftPowerPlatformFacade'
    teams: 'MicrosoftTeamsFacade'

    def __init__(self) -> 'None':
        self.cloud = MicrosoftCloudFacade()
        self.fabric = MicrosoftFabricFacade()
        self.power_platform = MicrosoftPowerPlatformFacade()
        self.teams = MicrosoftTeamsFacade()

# ################################################################################################################################
# ################################################################################################################################

class AWSFacade:
    """ The API through which AWS connections are accessed by their names, e.g. self.aws['My AWS'].
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'AWSClient':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

# ################################################################################################################################
# ################################################################################################################################

class LLMFacade:
    """ The API through which LLM connections are accessed by their names, e.g. self.llm['My OpenAI'].
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'OutconnLLMWrapper':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back its wrapper, whose invoke, chat and ping check a client out of the queue internally.
        out = item.conn
        return out

# ################################################################################################################################
# ################################################################################################################################

class SlackFacade:
    """ The API through which Slack connections are accessed by their names,
    e.g. self.slack.send('My Slack', channel='#general', text='Hello').
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'SlackClient':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

    def send(self, name:'str', channel:'str', text:'str', blocks:'anylistnone'=None) -> 'stranydict':
        """ Sends a message through the named connection to a channel, person or group. The text may use
        Slack's rich formatting (mrkdwn) and blocks, if given, contain Block Kit content.
        """
        client = self[name]

        out = client.send(channel, text, blocks)
        return out

# ################################################################################################################################
# ################################################################################################################################

class DiscordFacade:
    """ The API through which Discord connections are accessed by their names,
    e.g. self.discord.send('My Discord', 'Hello', channel_id='1234567890123456789').
    """
    __slots__ = ('conn_dict',)

    conn_dict: 'stranydict'

    def __getitem__(self, name:'str') -> 'DiscordClient':

        # Look up the connection's configuration ..
        item = self.conn_dict[name]

        # .. and hand back the client that its wrapper maintains.
        out = item.conn.shared_client
        return out

    def send(
        self,
        name:'str',
        content:'str',
        channel_id:'str'='',
        embeds:'anylistnone'=None,
        files:'anylistnone'=None,
        allowed_mentions:'anydictnone'=None,
        ) -> 'stranydict':
        """ Sends a message through the named connection to a channel, or to the connection's default channel
        if none is given. Embeds, if given, are Discord embed objects and files are (file name, content) tuples.
        Mentions in the content notify no one unless allowed_mentions says otherwise.
        """
        client = self[name]

        out = client.send(content, channel_id, embeds, files, allowed_mentions)
        return out

    def send_direct(
        self,
        name:'str',
        user_id:'str',
        content:'str',
        embeds:'anylistnone'=None,
        files:'anylistnone'=None,
        ) -> 'stranydict':
        """ Sends a direct message through the named connection to a person identified by their user ID.
        """
        client = self[name]

        out = client.send_direct(user_id, content, embeds, files)
        return out

# ################################################################################################################################
# ################################################################################################################################
