# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.test.reservation import reserve_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import strintdict, strlist, strtuple

# ################################################################################################################################
# ################################################################################################################################

# The prefix of the purpose of each reserved port, which the name of the system and the purpose of the port follow
Reservation_Prefix = 'hl7'

# What describe shows in place of the port of a system that does not run
No_Port = '---'

# ################################################################################################################################
# ################################################################################################################################

class PortPlan:
    """ Assigns a reserved host port to each purpose a system publishes.
    """

    def __init__(self, system:'str', purposes:'strtuple') -> 'None':
        self.system = system
        self.purposes = purposes

# ################################################################################################################################

    def reserve(self) -> 'strintdict':
        """ Reserves one port for each purpose. This process holds the reservations until it exits,
        and the containers that publish the ports keep them taken afterwards.
        """
        out:'strintdict' = {}

        for purpose in self.purposes:
            reservation_purpose = f'{Reservation_Prefix}-{self.system}-{purpose}'
            reservation = reserve_port(reservation_purpose)
            out[purpose] = reservation.port

        return out

# ################################################################################################################################

    def describe(self, ports:'strintdict') -> 'str':
        """ One line per purpose, naming its port when the system runs.
        """
        lines:'strlist' = []

        for purpose in self.purposes:

            if purpose in ports:
                port = ports[purpose]
            else:
                port = No_Port

            lines.append(f'  {purpose:<14} {port}')

        out = '\n'.join(lines)
        return out

# ################################################################################################################################
# ################################################################################################################################
