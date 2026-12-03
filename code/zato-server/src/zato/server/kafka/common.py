# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# ################################################################################################################################
# ################################################################################################################################

class KafkaEngineStopped(Exception):
    """ The Kafka engine of the worker stopped before a send or a ping completed.
    """

# ################################################################################################################################

class KafkaEngineTimeout(Exception):
    """ A send or a ping did not complete within the time that the caller waits for it.
    """

# ################################################################################################################################

class KafkaEngineNotRunning(Exception):
    """ A send or a ping was requested in a process that runs no Kafka engine, which is every process but the worker.
    """

# ################################################################################################################################
# ################################################################################################################################
