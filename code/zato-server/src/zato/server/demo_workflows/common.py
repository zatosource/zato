# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.crypto.api import CryptoManager

# ################################################################################################################################
# ################################################################################################################################

# The number of bits of the random part of the identifiers that the services of the demo return
_id_bits = 24

# The multiplier of the code of a text
_code_multiplier = 31

# ################################################################################################################################
# ################################################################################################################################

def new_id(prefix:'str') -> 'str':
    """ Returns a new identifier of a record of a backend system, made of its prefix and a random part.
    """
    random_part = CryptoManager.generate_hex_string(_id_bits)
    random_part = random_part.upper()

    out = f'{prefix}{random_part}'
    return out

# ################################################################################################################################

def code_of(text:'str') -> 'int':
    """ Returns a number made of the characters of a text, the same for the same text.
    """
    out = 0

    for character in text:
        out = out * _code_multiplier + ord(character)

    return out

# ################################################################################################################################
# ################################################################################################################################
