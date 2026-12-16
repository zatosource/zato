# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The configuration of Kafka channels and outgoing Kafka connections - the normalization of what the ODB, enmasse
# and the Dashboard store, and the configuration that the Kafka engine of the worker runs a connection with.

# Zato
from zato.common.api import HTTP_SOAP, KAFKA, OAuth, SEC_DEF_TYPE
from zato.common.bearer_token import normalize_scopes
from zato.common.util.api import as_bool
from zato.server.generic.api.channel_kafka import channel_bool_config_keys, channel_config_defaults, channel_int_config_keys
from zato.server.generic.api.outconn_kafka import outconn_bool_config_keys, outconn_config_defaults, outconn_int_config_keys

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anytuple, stranydict, strlist, strnone
    from zato.server.base.config_manager import ConfigManager

# ################################################################################################################################
# ################################################################################################################################

_consumer = KAFKA.Consumer
_producer = KAFKA.Producer

# The text fields of a channel whose empty value means the default
_channel_text_config_keys = (_consumer.Field_Auto_Offset_Reset,)

# The numeric fields of a channel whose zero means the default, a limit of zero would pause the consumer at all times
_channel_positive_config_keys = (_consumer.Field_Max_In_Flight,)

# The text fields of an outgoing connection whose empty value means the default
_outconn_text_config_keys = (_producer.Field_Compression, _producer.Field_Acks)

# The numeric fields of an outgoing connection whose zero means the default, a timeout of zero would fail every send
_outconn_positive_config_keys = (_producer.Field_Send_Timeout,)

# The separators of the topics of a channel typed in the Dashboard
_topic_line_separator = '\n'
_topic_separator = ','

# The value of a text field that the connection does not use
_empty_text = ''

# The OAuth scope sent to the token endpoint when the definition has none
_default_oauth_scope = ''

# The prefix of the static member ID of a channel's consumer, the name of the environment, if any,
# the name of the server and the channel's ID follow
_group_instance_prefix = 'zato'

# ################################################################################################################################
# ################################################################################################################################

def _normalize_kafka_config(
    config:'stranydict',
    *,
    defaults:'stranydict',
    int_keys:'anytuple',
    bool_keys:'anytuple',
    text_keys:'anytuple',
    positive_keys:'anytuple',
    ) -> 'None':
    """ Fills in defaults for fields the create path did not supply and makes integers and booleans
    out of fields that arrive as strings from opaque storage.
    """

    # Apply a default for every field that is missing or None ..
    for key, default in defaults.items():
        if config.get(key) is None:
            config[key] = default

    # .. make sure numeric fields are integers, an empty string takes the default ..
    for key in int_keys:
        value = config[key]
        if isinstance(value, str):
            if value:
                config[key] = int(value)
            else:
                config[key] = defaults[key]

    # .. make sure boolean fields are booleans ..
    for key in bool_keys:
        value = config[key]
        if isinstance(value, str):
            if value:
                config[key] = as_bool(value)
            else:
                config[key] = defaults[key]

    # .. an empty text field takes the default ..
    for key in text_keys:
        if not config[key]:
            config[key] = defaults[key]

    # .. and so does a numeric field that cannot be zero.
    for key in positive_keys:
        if not config[key]:
            config[key] = defaults[key]

# ################################################################################################################################

def parse_topics(config:'stranydict') -> 'strlist':
    """ The topics of a channel, out of a list or out of a text with one topic per line or with topics separated
    by commas, without blank entries. A channel without the list has its single topic.
    """
    out:'strlist' = []

    topics = config[_consumer.Field_Topics]

    # A list may still contain blank entries, e.g. from a trailing newline in a form ..
    if isinstance(topics, list):
        topics = _topic_line_separator.join(topics)

    # .. each line may name several topics ..
    for line in topics.split(_topic_line_separator):
        for topic in line.split(_topic_separator):
            topic = topic.strip()
            if topic:
                out.append(topic)

    # .. and a channel created before the list existed has its one topic.
    if not out:
        if topic := config['topic'].strip():
            out.append(topic)

    return out

# ################################################################################################################################

def normalize_channel_config(config:'stranydict') -> 'None':
    """ Normalizes the configuration of a Kafka channel in place.
    """
    _normalize_kafka_config(
        config,
        defaults=channel_config_defaults,
        int_keys=channel_int_config_keys,
        bool_keys=channel_bool_config_keys,
        text_keys=_channel_text_config_keys,
        positive_keys=_channel_positive_config_keys,
    )

    config[_consumer.Field_Topics] = parse_topics(config)

    # A channel never has a queue in front of it.
    config[HTTP_SOAP.Queue.Field_Use_Queue] = False

# ################################################################################################################################

def normalize_outgoing_config(config:'stranydict') -> 'None':
    """ Normalizes the configuration of an outgoing Kafka connection in place.
    """
    _normalize_kafka_config(
        config,
        defaults=outconn_config_defaults,
        int_keys=outconn_int_config_keys,
        bool_keys=outconn_bool_config_keys,
        text_keys=_outconn_text_config_keys,
        positive_keys=_outconn_positive_config_keys,
    )

# ################################################################################################################################
# ################################################################################################################################

def _enrich_basic_auth(config_manager:'ConfigManager', security:'stranydict', conn_name:'str', security_id:'int') -> 'None':
    """ Fills in the SASL username and password from a Basic Auth definition.
    """
    sec_def = config_manager.basic_auth_get_by_id(security_id)
    security['username'] = sec_def['username']
    security['password'] = sec_def['password']

# ################################################################################################################################

def _enrich_oauth(config_manager:'ConfigManager', security:'stranydict', conn_name:'str', security_id:'int') -> 'None':
    """ Fills in the OAuth client credentials and token endpoint from a Bearer token definition.
    """
    sec_def = config_manager.oauth_get_by_id(security_id)

    # Kafka clients authenticate with a client secret only, so a definition that signs assertions cannot be used here
    if sec_def.get('client_auth_method') == OAuth.Client_Auth_Method.Private_Key_JWT:
        raise Exception(f'Kafka connection `{conn_name}` cannot use bearer token definition `{sec_def["name"]}` ' + \
            'because it authenticates with a private key JWT and Kafka supports client secrets only')

    if scopes := sec_def.get('scopes'):
        scopes = normalize_scopes(scopes)
    else:
        scopes = _default_oauth_scope

    security['oauth_token_url'] = sec_def['auth_server_url']
    security['oauth_client_id'] = sec_def['username']
    security['oauth_client_secret'] = sec_def['password']
    security['oauth_scope'] = scopes

# ################################################################################################################################

_enrich_by_auth_type = {
    SEC_DEF_TYPE.BASIC_AUTH: _enrich_basic_auth,
    SEC_DEF_TYPE.OAUTH: _enrich_oauth,
}

# ################################################################################################################################
# ################################################################################################################################

def _as_text(value:'strnone') -> 'str':
    """ A text column of the ODB, which is NULL for a connection that does not use it.
    """
    if value is None:
        value = _empty_text

    return value

# ################################################################################################################################

def _as_path(value:'str') -> 'strnone':
    """ The path of a TLS file, or None for a connection without the file.
    """
    if value:
        out = value
    else:
        out = None

    return out

# ################################################################################################################################

def build_security_config(config_manager:'ConfigManager', config:'any_') -> 'stranydict':
    """ The TLS and SASL settings of a connection, with the credentials of its security definition, if it has one.
    """
    out:'stranydict' = {
        'ssl': config['ssl'],
        'ssl_ca_file': _as_path(config['ssl_ca_file']),
        'ssl_cert_file': _as_path(config['ssl_cert_file']),
        'ssl_key_file': _as_path(config['ssl_key_file']),
        'ssl_key_password': config[KAFKA.Field_SSL_Key_Password],
        'sasl_mechanism': config['sasl_mechanism'],
        'username': _as_text(config['username']),
        'password': _as_text(config['secret']),
        'oauth_token_url': _empty_text,
        'oauth_client_id': _empty_text,
        'oauth_client_secret': _empty_text,
        'oauth_scope': _empty_text,
    }

    # Connections without a security definition have no such key.
    if security_id := config.get('security_id'):
        enrich_func = _enrich_by_auth_type[config['auth_type']]
        enrich_func(config_manager, out, config['name'], security_id)

    return out

# ################################################################################################################################

def get_group_instance_id(env_name:'str', server_name:'str', channel_id:'int') -> 'str':
    """ The static member ID of a channel's consumer, the same in every worker that the server starts.
    The name of the environment from Zato_Env_Name keeps apart the IDs of environments whose servers and channels
    have the same names and IDs and that use the same Kafka cluster and consumer group.
    """
    if env_name:
        out = f'{_group_instance_prefix}.{env_name}.{server_name}.{channel_id}'
    else:
        out = f'{_group_instance_prefix}.{server_name}.{channel_id}'

    return out

# ################################################################################################################################

def build_channel_config(config_manager:'ConfigManager', env_name:'str', server_name:'str', config:'any_') -> 'stranydict':
    """ The configuration that the Kafka engine runs the consumer of a normalized channel with.
    """
    channel_id = config['id']
    security = build_security_config(config_manager, config)

    out:'stranydict' = {
        'id': channel_id,
        'name': config['name'],
        'address': config['address'],
        'topics': config[_consumer.Field_Topics],
        'group_id': config['group_id'],
        'group_instance_id': get_group_instance_id(env_name, server_name, channel_id),
        'auto_offset_reset': config[_consumer.Field_Auto_Offset_Reset],
        'max_message_size': config[_consumer.Field_Max_Message_Size],
        'max_in_flight': config[_consumer.Field_Max_In_Flight],
        'security': security,
    }

    return out

# ################################################################################################################################

def build_outgoing_config(config_manager:'ConfigManager', config:'any_') -> 'stranydict':
    """ The configuration that the Kafka engine runs the producer of a normalized outgoing connection with.
    """
    security = build_security_config(config_manager, config)

    out:'stranydict' = {
        'name': config['name'],
        'address': config['address'],
        'topic': config['topic'],
        'compression': config[_producer.Field_Compression],
        'acks': config[_producer.Field_Acks],
        'is_idempotent': config[_producer.Field_Is_Idempotent],
        'max_message_size': config[_producer.Field_Max_Message_Size],
        'linger_ms': config[_producer.Field_Linger_Ms],
        'send_timeout': config[_producer.Field_Send_Timeout],
        'security': security,
    }

    return out

# ################################################################################################################################
# ################################################################################################################################
