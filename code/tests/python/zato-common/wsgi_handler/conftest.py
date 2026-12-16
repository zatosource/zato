# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys

# Pytest imports test modules with --import-mode=importlib, which does not add their directory to sys.path,
# so the request builder that the test modules share is made importable here.
sys.path.insert(0, os.path.dirname(__file__))
