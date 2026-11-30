# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.hl7.mappings.config import load_mapping_config
from zato.hl7.mappings.context import ConversionContext
from zato.hl7.mappings.fields import SegmentAccessor
from zato.hl7.mappings.segments import absent_value, add_financial_class_extension, append_to_list_field, apply_evn, \
    set_document_text
from zato.hl7.mappings.walk import WalkState, add_basic, apply_pending_rol, flush_pending_mfe, flush_pending_orc, \
    flush_pending_specimen, new_walk_state
from zato.hl7.mappings.walk_handlers import segment_handlers
from zato.hl7v2_rs import RawGroup

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, strnone
    anylist = anylist

# ################################################################################################################################
# ################################################################################################################################

# The parse tree nodes that hold other nodes rather than segment data
_group_types = (RawGroup,)

# Segments that only group other segments and contain no data of their own
_grouping_segments = ('RGS',)

# The status of the participant an Appointment gets when the message names none
_absent_participant_status = 'needs-action'

# The system of the bundle's processing-mode tag from MSH-11
_processing_id_system = 'http://terminology.hl7.org/CodeSystem/v2-0103'

# The coding system that marks a QPD-1 query profile as a CDC immunization registry query
_immunization_query_system = 'CDCPHINVS'

# The structure whose two patients link to each other - ADT^A24 has no merge,
# just the statement that the two records concern related persons
_link_structure = 'ADT_A24'

# The type of the link the two patients get
_link_type = 'seealso'

# ################################################################################################################################
# ################################################################################################################################

def _collect_segments(items:'any_', out:'anylist') -> 'anylist':
    """ Flattens raw message items into a segment list in document order, descending into groups.
    """
    for item in items:
        if type(item) in _group_types:
            _ = _collect_segments(item.items, out)
        else:
            out.append(item)

    return out

# ################################################################################################################################

def _is_immunization_response(raw_segments:'anylist') -> 'bool':
    """ Recognizes a query response that contains immunization history -
    its QPD echoes a CDC immunization registry query profile.
    """
    for raw_segment in raw_segments:

        # The first QPD settles it - its profile's coding system either is the CDC one or is not ..
        if raw_segment.segment_id == 'QPD':
            accessor = SegmentAccessor(raw_segment)
            profile_system = accessor.component(1, 3)
            out = profile_system == _immunization_query_system
            break

    # .. a response with no QPD at all is not an immunization one.
    else:
        out = False

    return out

# ################################################################################################################################

def _family_for_structure(structure_id:'strnone', raw_segments:'anylist') -> 'str':
    """ Decides which conversion family a message structure belongs to.
    """
    if not structure_id:
        return 'generic'

    if structure_id.startswith(('ORU', 'OUL')):
        return 'results'

    if structure_id.startswith(('ORM', 'OML', 'OMG', 'OMI', 'OMB', 'ORL', 'ORR')):
        return 'orders'

    if structure_id.startswith(('SIU', 'SRM', 'SRR')):
        return 'scheduling'

    # VXU submissions and VXR responses contain vaccinations outright, an RSP
    # does so only when it answers a CDC immunization registry query.
    if structure_id.startswith(('VXU', 'VXR')):
        return 'immunization'

    if structure_id.startswith('RSP'):
        if _is_immunization_response(raw_segments):
            return 'immunization'

        # Any other RSP maps no resources of its own.
        else:
            return 'generic'

    if structure_id.startswith(('RAS', 'RGV', 'RDE', 'RDS', 'OMP')):
        return 'medication'

    if structure_id.startswith('MDM'):
        return 'documents'

    # Problem list messages - added, updated and reviewed problems and goals.
    if structure_id.startswith(('PPR', 'PGL', 'PRR', 'PPP')):
        return 'problems'

    if structure_id.startswith(('REF', 'RRI')):
        return 'referral'

    if structure_id.startswith('MFN'):
        return 'master-file'

    return 'generic'

# ################################################################################################################################
# ################################################################################################################################

def _walk(raw_segments:'anylist', context:'ConversionContext', family:'str') -> 'WalkState':
    """ Converts every segment in document order, keeping track of what attaches to what.
    """

    # Our response to produce
    out = new_walk_state()

    for raw_segment in raw_segments:
        segment_id = raw_segment.segment_id

        # Grouping segments contain no data of their own.
        if segment_id in _grouping_segments:
            continue

        accessor = SegmentAccessor(raw_segment)

        # Each segment goes to its own handler - anything without one,
        # a Z-segment or a segment with no FHIR mapping of its own,
        # is preserved whole as a Basic resource.
        if handler := segment_handlers.get(segment_id):
            handler(accessor, out, context, family)
        else:
            add_basic(accessor, context)

    return out

# ################################################################################################################################

def _finish(state:'WalkState', context:'ConversionContext', structure_id:'strnone') -> 'None':
    """ Ties up everything that could only be resolved once the whole message was walked.
    """

    # A link message ties its two patients to each other.
    if structure_id == _link_structure:
        patient_count = len(state.patients)

        if patient_count >= 2:
            first_patient = state.patients[0]
            second_patient = state.patients[1]

            first_reference = state.patient_references[0]
            second_reference = state.patient_references[1]

            append_to_list_field(first_patient, 'link', {'other': second_reference, 'type': _link_type})
            append_to_list_field(second_patient, 'link', {'other': first_reference, 'type': _link_type})

    # An ORC with no order or pharmacy segment after it still becomes a ServiceRequest.
    flush_pending_orc(state, context)

    # An OBR whose specimen source met no SPM still describes a Specimen.
    flush_pending_specimen(state, context)

    # A master file entry whose group built no resource stays whole.
    flush_pending_mfe(state, context)

    # A ROL whose PV1 never arrived is preserved on the message header.
    apply_pending_rol(state, context)

    # EVN backs the Encounter period up and preserves whatever else it contains.
    if state.evn_accessor:
        apply_evn(state.evn_accessor, context, state.encounter, state.message_header)

    # A financial class with no Coverage to type stays with the Encounter.
    if context.financial_class:
        if not state.current_coverage:
            if state.encounter:
                add_financial_class_extension(state.encounter, context, context.financial_class)

    # A referral's RF1 precedes the PID and PV1, so the subject
    # and the encounter can only be filled in now.
    if state.referral_request:
        if context.patient_reference:
            state.referral_request.subject = context.patient_reference

        if context.encounter_reference:
            state.referral_request.encounter = context.encounter_reference

    # The message header points at the patient and the encounter the message is about.
    if state.message_header:
        focus = []

        if context.patient_reference:
            focus.append(context.patient_reference)

        if context.encounter_reference:
            focus.append(context.encounter_reference)

        if focus:
            state.message_header.focus = focus

    # The document body gathered from OBX segments enters the DocumentReference.
    if state.document:
        if state.document_text_parts:
            text = '\n'.join(state.document_text_parts)
            set_document_text(state.document, text)

    # The appointment's participants come together at the end because
    # the patient may only have appeared after the SCH segment.
    if state.appointment:
        participants = []

        if context.patient_reference:
            patient_participant = {'actor': context.patient_reference, 'status': 'accepted'}
            participants.append(patient_participant)

        participants.extend(state.appointment_participants)

        # A message that names no participant gets one that says so explicitly.
        if not participants:
            actor = absent_value()
            absent_participant = {'actor': actor, 'status': _absent_participant_status}
            participants.append(absent_participant)

        state.appointment.participant = participants

# ################################################################################################################################

def convert_to_fhir(msg:'any_', config:'strnone' = None) -> 'any_':
    """ Converts a parsed HL7 v2 message to a typed FHIR bundle.
    The config argument names an .ini file with site-specific overrides, or is a path to one.
    The message must have a raw parse tree - to_fhir reparses messages built from scratch.
    """
    mapping_config = load_mapping_config(config)
    context = ConversionContext(mapping_config)

    raw_message = msg._raw_message

    # All the segments, in document order, with the unclaimed ones at the end.
    raw_segments = _collect_segments(raw_message.items, [])
    raw_segments.extend(raw_message.extra_segments)

    family = _family_for_structure(msg._structure_id, raw_segments)

    # Convert every segment, then resolve what had to wait for the end of the walk.
    state = _walk(raw_segments, context, family)
    _finish(state, context, msg._structure_id)

    # Wrap everything in the configured bundle type ..
    out = context.build_bundle()

    # .. the message control ID, time and processing mode are kept in the bundle itself ..
    if state.control_id:
        out.identifier = {'system': mapping_config.bundle_identifier_system, 'value': state.control_id}

    if state.message_datetime:
        out.timestamp = state.message_datetime

    if state.processing_id:
        out.meta = {'tag': [{'system': _processing_id_system, 'code': state.processing_id}]}

    # .. and the warnings ride along for get_conversion_warnings.
    out._conversion_warnings = context.warnings

    return out

# ################################################################################################################################
# ################################################################################################################################
