# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging

# Zato
from zato.common.api import Event_Permission
from zato.common.odb.model import SecurityBase
from zato.common.odb.query.generic import EventPermissionWrapper

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.cli.enmasse.exporter import EnmasseYAMLExporter
    from zato.common.typing_ import anydict, list_, strlist

    permission_def_list = list_[anydict]

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

class EventPermissionExporter:
    """ Exports event permissions to YAML.
    """

    def __init__(self, exporter:'EnmasseYAMLExporter') -> 'None':
        self.exporter = exporter

# ################################################################################################################################

    def export(self, session:'SASession') -> 'permission_def_list':
        """ Exports event permissions, each with the names of its security definitions in alphabetical order.
        """
        logger.info('Exporting event permissions')

        # Our response to produce
        out:'permission_def_list' = []

        wrapper = EventPermissionWrapper(session)
        rows = wrapper.get_list()

        if not rows:
            return out

        names_by_id = {}

        for definition_id, name in session.query(SecurityBase.id, SecurityBase.name).all():
            names_by_id[definition_id] = name

        for row in sorted(rows, key=lambda row: row['name']):

            names:'strlist' = []

            # A definition that no longer exists is left out.
            for definition_id in row['security']:
                if definition_id in names_by_id:
                    names.append(names_by_id[definition_id])

            permission_def = {
                'pattern': row['name'],
                'is_active': row['is_active'],
            }

            if names:
                permission_def['security'] = sorted(names)

            if row['usage_retention'] != Event_Permission.Default_Usage_Retention_Days:
                permission_def['usage_retention'] = row['usage_retention']

            out.append(permission_def)

        logger.info('Successfully prepared %d event permissions for export', len(out))

        return out

# ################################################################################################################################
# ################################################################################################################################
