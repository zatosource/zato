# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Django
from django import forms

# ################################################################################################################################
# ################################################################################################################################

class Form(forms.Form):
    """ Base class of all the Dashboard forms. Required fields are validated through the data-zato-validator-required
    attribute, so no widget receives the HTML required attribute.
    """
    use_required_attribute = False

# ################################################################################################################################
# ################################################################################################################################
