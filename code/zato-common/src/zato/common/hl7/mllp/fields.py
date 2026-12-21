# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.api import HL7, HTTP_SOAP, Workflow_Handler
from zato.common.destination.constants import Default_Delivery_Mode, Respond_From_Service
from zato.common.hl7.fields import ConnectionField, get_bool_names, get_column_defaults, get_defaults, get_int_names, \
    get_names, get_opaque_defaults

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import stranydict, strlist, strtuple

    # Add dummy assignments to satisfy type checkers
    stranydict = stranydict
    strlist = strlist
    strtuple = strtuple

# ################################################################################################################################
# ################################################################################################################################

MLLPField = ConnectionField
mllp_field_list = list[MLLPField]

_retry = HTTP_SOAP.Retry
_queue = HTTP_SOAP.Queue
_dlq = HTTP_SOAP.DLQ

# ################################################################################################################################
# ################################################################################################################################

# The fields a channel matches incoming messages on, in MSH order, each with what the Dashboard's list,
# the wizard's Match row and an alert's Object section call it.
Matcher_Labels = [
    ('msh3_sending_app', 'MSH-3'),
    ('msh4_sending_facility', 'MSH-4'),
    ('msh5_receiving_app', 'MSH-5'),
    ('msh6_receiving_facility', 'MSH-6'),
    ('msh9_message_type', 'MSH-9.1'),
    ('msh9_trigger_event', 'MSH-9.2'),
    ('msh11_processing_id', 'MSH-11'),
    ('msh12_version_id', 'MSH-12'),
]

# What a channel with no matcher of its own is said to take.
Any_Message_Label = 'All messages'

# ################################################################################################################################

def get_match_label(values:'stranydict') -> 'str':
    """ Says in one line which messages a channel takes - each matcher it fills in narrows
    what reaches it, and a channel that fills in none of them takes everything.
    """
    parts = []

    for name, label in Matcher_Labels:
        value = values[name]
        if value:
            parts.append(f'{label} = {value}')

    if not parts:
        return Any_Message_Label

    out = ', '.join(parts)
    return out

# ################################################################################################################################
# ################################################################################################################################

# How many bytes each unit the channel form offers stands for.
Max_Message_Size_Multipliers = {
    'kb': 1024,
    'mb': 1024 * 1024,
}

# ################################################################################################################################

def resolve_max_message_size(value:'int', unit:'str') -> 'int':
    """ Turns a size and the unit it was entered in into bytes.
    """

    # The multiplier map is keyed lower-case and a stored unit may have either casing.
    multiplier = Max_Message_Size_Multipliers[unit.lower()]

    out = value * multiplier
    return out

# ################################################################################################################################
# ################################################################################################################################

# Every field an MLLP channel has, in the order the Dashboard and enmasse present them.
# Name is not here because it is required rather than defaulted.
Channel_Fields:'mllp_field_list' = [

    MLLPField('is_active', True, is_column=True),
    MLLPField('hl7_version', HL7.Const.Version.v2.id),
    MLLPField('service', ''),

    # The workflow that handles this channel in place of a service, and how the workflow is started.
    MLLPField(Workflow_Handler.Key_Workflow, ''),
    MLLPField(Workflow_Handler.Key_Ack, Workflow_Handler.Default_Ack),
    MLLPField(Workflow_Handler.Key_Business_Key, Workflow_Handler.Default_Business_Key),

    # How this channel's own messages are framed and read.
    MLLPField('start_seq', HL7.Default.start_seq),
    MLLPField('end_seq', HL7.Default.end_seq),
    MLLPField('recv_timeout', HL7.Default.recv_timeout),
    MLLPField('max_msg_size', HL7.Default.max_msg_size_value),
    MLLPField('max_msg_size_unit', HL7.Default.max_msg_size_unit),
    MLLPField('idle_timeout', HL7.Default.idle_timeout),
    MLLPField('keepalive_idle', HL7.Default.keepalive_idle),
    MLLPField('keepalive_interval', HL7.Default.keepalive_interval),
    MLLPField('keepalive_probe_count', HL7.Default.keepalive_probe_count),

    # Who this channel accepts a message from.
    MLLPField('security_id', 0),
    MLLPField('allowed_networks', ''),

    # Parsing
    MLLPField('should_parse_on_input', True),
    MLLPField('should_validate', False),

    # Logging and audit
    MLLPField('should_log_messages', False),
    MLLPField('should_return_errors', False),
    MLLPField('is_audit_log_active', True),
    MLLPField('is_audit_export_payload_active', False),

    # Routing
    MLLPField('msh3_sending_app', ''),
    MLLPField('msh4_sending_facility', ''),
    MLLPField('msh5_receiving_app', ''),
    MLLPField('msh6_receiving_facility', ''),
    MLLPField('msh9_message_type', ''),
    MLLPField('msh9_trigger_event', ''),
    MLLPField('msh11_processing_id', ''),
    MLLPField('msh12_version_id', ''),
    MLLPField('is_default', False),

    # Deduplication - a TTL of zero means every message is delivered.
    MLLPField('dedup_ttl_value', HL7.Default.dedup_ttl_value),
    MLLPField('dedup_ttl_unit', HL7.Default.dedup_ttl_unit),

    # Encoding, used when MSH-18 is absent or its toggle is off.
    MLLPField('default_character_encoding', HL7.Default.data_encoding),

    # Message tolerance toggles
    MLLPField('normalize_line_endings', True),
    MLLPField('force_standard_delimiters', True),
    MLLPField('restore_truncated_msh', True),
    MLLPField('split_concatenated_messages', True),
    MLLPField('use_msh18_encoding', True),

    # Parser tolerance toggles
    MLLPField('normalize_obx2_value_type', True),
    MLLPField('replace_invalid_obx2_value_type', True),
    MLLPField('normalize_invalid_escape_sequences', True),
    MLLPField('normalize_obx8_abnormal_flags', True),
    MLLPField('normalize_quadruple_quoted_empty', True),
    MLLPField('allow_short_encoding_characters', True),
    MLLPField('fix_off_by_one_field_index', False),

    # Where each message the channel accepts is delivered to once the channel is done with it.
    # The list is the JSON text the Dashboard writes, respond_from is either the service or the
    # name of one destination, and delivery_mode says how the rest of them receive their message.
    MLLPField('destinations', ''),
    MLLPField('respond_from', Respond_From_Service),
    MLLPField('delivery_mode', Default_Delivery_Mode),

    # REST bridge
    MLLPField('use_rest', False),
    MLLPField('rest_only', False),
    MLLPField('rest_channel_id', 0),
]

# ################################################################################################################################
# ################################################################################################################################

# Every field an MLLP outgoing connection has. Name and address are not here
# because they are required rather than defaulted.
Outgoing_Fields:'mllp_field_list' = [

    MLLPField('is_active', True, is_column=True),
    MLLPField('pool_size', HL7.Default.pool_size, is_column=True),

    # Framing and I/O
    MLLPField('start_seq', HL7.Default.start_seq),
    MLLPField('end_seq', HL7.Default.end_seq),
    MLLPField('recv_timeout', HL7.Default.recv_timeout),
    MLLPField('max_msg_size', HL7.Default.max_msg_size),
    MLLPField('read_buffer_size', HL7.Default.read_buffer_size),
    MLLPField('max_wait_time', HL7.Default.max_wait_time),

    # Logging and audit
    MLLPField('should_log_messages', False),
    MLLPField('logging_level', HL7.Default.logging_level),
    MLLPField('is_audit_log_active', True),
    MLLPField('is_audit_export_payload_active', False),

    # How a send that did not go through is tried again - the same settings an outgoing REST connection has.
    MLLPField(_retry.Field_Max_Retries, _retry.Default_Max_Retries),
    MLLPField(_retry.Field_Sleep_Time, _retry.Default_Sleep_Time),
    MLLPField(_retry.Field_Backoff_Threshold, _retry.Default_Backoff_Threshold),
    MLLPField(_retry.Field_Backoff_Multiplier, _retry.Default_Backoff_Multiplier),

    # Whether a send that did not go through waits in the connection's queue, and what its DLQ does.
    MLLPField(_queue.Field_Use_Queue, _queue.Default_Use_Queue),
    MLLPField(_dlq.Field_Use_DLQ, _dlq.Default_Use_DLQ),
    MLLPField(_dlq.Field_Action, _dlq.Default_Action),
    MLLPField(_dlq.Field_Retries, _dlq.Default_Retries),
    MLLPField(_dlq.Field_Retry_Interval, _dlq.Default_Retry_Interval),
    MLLPField(_dlq.Field_Forward_To, _dlq.Default_Forward_To),
    MLLPField(_dlq.Field_Keep_Header, _dlq.Default_Keep_Header),

    # TLS turns on once a CA bundle is configured.
    MLLPField('tls_ca_path', ''),
    MLLPField('tls_cert_path', ''),
    MLLPField('tls_key_path', ''),
]

# ################################################################################################################################
# ################################################################################################################################

# The toggles the Rust parser's tolerance configuration is built from, named here rather than
# in each of the places that build one.
Tolerance_Names = (
    'normalize_obx2_value_type',
    'replace_invalid_obx2_value_type',
    'normalize_invalid_escape_sequences',
    'normalize_obx8_abnormal_flags',
    'normalize_quadruple_quoted_empty',
    'allow_short_encoding_characters',
    'fix_off_by_one_field_index',
)

# ################################################################################################################################
# ################################################################################################################################

Channel_Column_Defaults = get_column_defaults(Channel_Fields)
Channel_Opaque_Defaults = get_opaque_defaults(Channel_Fields)
Channel_Defaults        = get_defaults(Channel_Fields)
Channel_Int_Names       = get_int_names(Channel_Fields)
Channel_Names           = get_names(Channel_Fields)

# What enmasse names a channel's security definition by. The id is what a channel stores, but an id
# means nothing in another environment, so YAML stores the definition's name in its place.
Channel_Security_Id_Key   = 'security_id'
Channel_Security_Name_Key = 'security'

# The field holding where a channel delivers each message it accepts. A channel stores it as the
# JSON text the Dashboard writes while YAML stores it as a list, so both sides of enmasse name it here.
Channel_Destinations_Key = 'destinations'

# The field holding the id of the REST channel that backs a channel with the REST bridge on, zero without one
Channel_Rest_Channel_Id_Key = 'rest_channel_id'

# The fields a channel's page accepts free text under. Each one stays the text it was posted as, however it is
# spelled - a sending application named 007 is the text 007, a start sequence of 0b is the text 0b.
Channel_Text_Names = (
    'start_seq',
    'end_seq',
    'allowed_networks',
    'msh3_sending_app',
    'msh4_sending_facility',
    'msh5_receiving_app',
    'msh6_receiving_facility',
    'msh9_message_type',
    'msh9_trigger_event',
    'msh11_processing_id',
    'msh12_version_id',
)

# ################################################################################################################################

def get_enmasse_channel_names() -> 'strtuple':
    """ The channel field names as enmasse presents them, which is every stored field except that
    the security definition appears under the name YAML refers to it by.
    """
    names:'strlist' = []

    for name in Channel_Names:

        if name == Channel_Security_Id_Key:
            names.append(Channel_Security_Name_Key)
        else:
            names.append(name)

    out = tuple(names)
    return out

# ################################################################################################################################

Channel_Enmasse_Names = get_enmasse_channel_names()

# ################################################################################################################################

Outgoing_Column_Defaults = get_column_defaults(Outgoing_Fields)
Outgoing_Opaque_Defaults = get_opaque_defaults(Outgoing_Fields)
Outgoing_Defaults        = get_defaults(Outgoing_Fields)
Outgoing_Int_Names       = get_int_names(Outgoing_Fields)
Outgoing_Bool_Names      = get_bool_names(Outgoing_Fields)
Outgoing_Names           = get_names(Outgoing_Fields)

# ################################################################################################################################
# ################################################################################################################################
