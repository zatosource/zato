# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anylist, intset, strlist, strnone
    anylist = anylist
    intset = intset

# ################################################################################################################################
# ################################################################################################################################

# HL7 v2 marks a value as explicitly deleted with two double quotes - such a value contains no data.
Explicit_Null = '""'

# ################################################################################################################################
# ################################################################################################################################

class SegmentAccessor:
    """ Positional read access to the fields of one raw parsed segment.

    The underlying data is the Rust parser's structure: each field is a list
    of repetitions, each repetition a list of components, each component a list
    of subcomponents (plain strings). Positions are the 1-based HL7 field numbers,
    including the MSH offset - MSH-2 is at raw index 0.
    """

    def __init__(self, raw_segment:'any_') -> 'None':
        self.raw_segment = raw_segment
        self.segment_id:'str' = raw_segment.segment_id
        self._fields = raw_segment.fields
        self._index_offset = 2 if self.segment_id == 'MSH' else 1

# ################################################################################################################################

    def repetitions(self, position:'int') -> 'anylist':
        """ Returns all the repetitions of a field, each a list of components. Empty list when the field is absent.
        """
        index = position - self._index_offset
        if index < 0:
            return []

        field_count = len(self._fields)
        if index >= field_count:
            return []

        # Repetitions that contain no data at all are of no interest to any mapper.
        out:'anylist' = []

        for repetition in self._fields[index]:
            if _repetition_has_data(repetition):
                out.append(repetition)

        return out

# ################################################################################################################################

    def first(self, position:'int') -> 'anylist':
        """ Returns the first repetition of a field as a list of components. Empty list when the field is absent.
        """
        repetitions = self.repetitions(position)
        if repetitions:

            out = repetitions[0]
            return out

        return []

# ################################################################################################################################

    def value(self, position:'int') -> 'strnone':
        """ Returns the first subcomponent of the first component of the first repetition, or None.
        """
        repetition = self.first(position)

        out = component_value(repetition, 1)
        return out

# ################################################################################################################################

    def component(self, position:'int', component_position:'int') -> 'strnone':
        """ Returns one component's value from the first repetition of a field, or None.
        """
        repetition = self.first(position)

        out = component_value(repetition, component_position)
        return out

# ################################################################################################################################

    def populated_positions(self) -> 'intset':
        """ Returns the 1-based positions of all the fields that contain any data.
        """
        out:'intset' = set()

        for index, field_data in enumerate(self._fields):
            for repetition in field_data:
                if _repetition_has_data(repetition):
                    out.add(index + self._index_offset)
                    break

        return out

# ################################################################################################################################

    def serialize(self, position:'int') -> 'str':
        """ Serializes one field back to its wire form, with all its separators.
        """
        index = position - self._index_offset

        out = serialize_field(self._fields[index])
        return out

# ################################################################################################################################
# ################################################################################################################################

def serialize_field(field_data:'any_') -> 'str':
    """ Serializes one raw field back to its wire form, with all its separators.
    """
    repetition_strings:'strlist' = []

    for repetition in field_data:
        component_strings:'strlist' = []

        for component in repetition:
            joined_subcomponents = '&'.join(component)
            component_strings.append(joined_subcomponents)

        joined_components = '^'.join(component_strings)
        repetition_strings.append(joined_components)

    out = '~'.join(repetition_strings)
    return out

# ################################################################################################################################

def serialize_repetition(repetition:'anylist') -> 'str':
    """ Serializes one repetition back to its wire form, with all its separators.
    """
    component_strings:'strlist' = []

    for component in repetition:
        joined_subcomponents = '&'.join(component)
        component_strings.append(joined_subcomponents)

    out = '^'.join(component_strings)
    return out

# ################################################################################################################################

def serialize_component(repetition:'anylist', position:'int') -> 'str':
    """ Serializes the component at a 1-based position back to its wire form, with its subcomponent separators.
    An absent component serializes to an empty string.
    """
    index = position - 1
    component_count = len(repetition)

    if index >= component_count:
        return ''

    component = repetition[index]

    out = '&'.join(component)
    return out

# ################################################################################################################################

def populated_components(repetition:'anylist') -> 'intset':
    """ Returns the 1-based positions of all the components of a repetition that contain any data.
    """

    # Our response to produce
    out:'intset' = set()

    for index, component in enumerate(repetition):
        for subcomponent in component:
            if subcomponent:
                if subcomponent != Explicit_Null:
                    position = index + 1
                    out.add(position)
                    break

    return out

# ################################################################################################################################

def _repetition_has_data(repetition:'anylist') -> 'bool':
    """ Tells whether any component of a repetition has a non-empty subcomponent.
    An explicit null - two double quotes - is a deletion marker, not data.
    """
    # Our response to produce
    out = False

    for component in repetition:
        for subcomponent in component:
            if subcomponent:
                if subcomponent != Explicit_Null:
                    out = True
                    break

        # A component with data means the whole repetition has data.
        if out:
            break

    return out

# ################################################################################################################################

def component_value(repetition:'anylist', position:'int') -> 'strnone':
    """ Returns the first subcomponent of the component at a 1-based position, or None when empty or absent.
    """
    index = position - 1
    component_count = len(repetition)

    if index >= component_count:
        return None

    component = repetition[index]
    if not component:
        return None

    first_subcomponent = component[0]
    if first_subcomponent:

        # An explicit null is a deletion marker, not data.
        if first_subcomponent == Explicit_Null:
            return None

        out = first_subcomponent
        return out

    return None

# ################################################################################################################################

def subcomponent_value(repetition:'anylist', position:'int', subcomponent_position:'int') -> 'strnone':
    """ Returns one subcomponent of the component at a 1-based position, or None when empty or absent.
    """
    index = position - 1
    component_count = len(repetition)

    if index >= component_count:
        return None

    component = repetition[index]
    subcomponent_index = subcomponent_position - 1
    subcomponent_count = len(component)

    if subcomponent_index >= subcomponent_count:
        return None

    subcomponent = component[subcomponent_index]
    if subcomponent:

        # An explicit null is a deletion marker, not data.
        if subcomponent == Explicit_Null:
            return None

        out = subcomponent
        return out

    return None

# ################################################################################################################################

def component_as_repetition(repetition:'anylist', position:'int') -> 'anylist':
    """ Returns the component at a 1-based position reshaped as a repetition of its own -
    each subcomponent becomes a component. Empty list when the component is absent.
    """

    # Our response to produce
    out:'anylist' = []

    index = position - 1
    component_count = len(repetition)

    if index >= component_count:
        return out

    component = repetition[index]

    for subcomponent in component:
        out.append([subcomponent])

    return out

# ################################################################################################################################
# ################################################################################################################################
