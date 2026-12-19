# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The program of the pub/sub cleanup, run as python -m zato.common.pubsub.sql.cleanup_main.

# stdlib
import sys

# Zato
from zato.common.pubsub.sql.cleanup import main

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    exit_code = main()
    sys.exit(exit_code)

# ################################################################################################################################
# ################################################################################################################################
