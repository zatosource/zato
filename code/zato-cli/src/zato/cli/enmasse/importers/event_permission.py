# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import logging

# Zato
from zato.common.api import Event_Permission
from zato.common.event_permission import deactivation_time, resolve_definitions, validate_pattern, validate_retention
from zato.common.json_internal import dumps
from zato.common.odb.query.generic import EventPermissionWrapper

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from sqlalchemy.orm.session import Session as SASession
    from zato.cli.enmasse.importer import EnmasseYAMLImporter
    from zato.common.typing_ import anydict, anylist, intlist, listtuple, stranydict, strset

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

_Section = 'event_permission'

# Whether a permission is active when the declaration does not state otherwise.
_Default_Is_Active = True

# ################################################################################################################################
# ################################################################################################################################

class EventPermissionImporter:
    """ Imports event permissions from YAML.
    """

    def __init__(self, importer:'EnmasseYAMLImporter') -> 'None':
        self.importer = importer

# ################################################################################################################################

    def get_permissions_from_db(self, session:'SASession') -> 'anydict':
        """ Returns all event permissions of the database, keyed by pattern.
        """
        out:'anydict' = {}

        wrapper = EventPermissionWrapper(session)

        for row in wrapper.get_list():
            pattern = row['name']
            out[pattern] = row

        return out

# ################################################################################################################################

    def _get_security_ids(self, pattern:'str', item:'stranydict') -> 'intlist':
        """ Resolves the names of the security definitions of one permission to their IDs.
        """
        names = item.get('security')

        if names is None:
            names = []

        # A list of one definition may be written as a plain string.
        if isinstance(names, str):
            names = [names]

        out = resolve_definitions(pattern, names, self.importer.sec_defs)
        return out

# ################################################################################################################################

    def _get_retention(self, pattern:'str', item:'stranydict') -> 'int':
        """ Returns the usage retention of one permission.
        """
        retention = item.get('usage_retention')

        if retention is None:
            retention = Event_Permission.Default_Usage_Retention_Days

        try:
            validate_retention(retention)
        except ValueError as e:
            raise ValueError(f'Event permission `{pattern}` has an invalid usage retention -> {e}')

        return retention

# ################################################################################################################################

    def _prepare(self, permission_list:'anylist') -> 'anylist':
        """ Validates the whole section before anything is written, returning the pattern,
        the opaque body and the declaration of each permission.
        """
        out:'anylist' = []
        seen:'strset' = set()

        for position, item in enumerate(permission_list):

            if 'pattern' not in item:
                raise ValueError(f'Item {position} of section `{_Section}` has no `pattern`')

            pattern = item['pattern']

            try:
                validate_pattern(pattern)
            except ValueError as e:
                raise ValueError(f'Item {position} of section `{_Section}` has an invalid pattern -> {e}')

            if pattern in seen:
                raise ValueError(f'Event permission `{pattern}` is listed more than once')

            seen.add(pattern)

            is_active = item.get('is_active')

            if is_active is None:
                is_active = _Default_Is_Active

            security = self._get_security_ids(pattern, item)
            usage_retention = self._get_retention(pattern, item)

            data = {
                'is_active': is_active,
                'security': security,
                'usage_retention': usage_retention,
            }

            out.append((pattern, data, item))

        return out

# ################################################################################################################################

    def sync_event_permissions(self, permission_list:'anylist', session:'SASession') -> 'listtuple':
        """ Synchronizes event permissions from YAML with the database.
        """

        # Lists of created and updated permissions to report
        out_created = []
        out_updated = []

        prepared = self._prepare(permission_list)
        db_permissions = self.get_permissions_from_db(session)

        wrapper = EventPermissionWrapper(session)

        for pattern, data, item in prepared:

            is_active = data['is_active']

            if pattern in db_permissions:

                row = db_permissions[pattern]

                # An unchanged permission is not written again.
                is_same_state = row['is_active'] == is_active
                is_same_security = row['security'] == data['security']
                is_same_retention = row['usage_retention'] == data['usage_retention']

                if is_same_state:
                    if is_same_security:
                        if is_same_retention:
                            continue

                data['deactivated_at'] = deactivation_time(is_active, row['deactivated_at'])
                opaque = dumps(data)

                update = wrapper.update(pattern, opaque, id=row['id'])
                _ = session.execute(update)
                out_updated.append(item)

                logger.info('Updated event permission %s', pattern)

            else:

                data['deactivated_at'] = deactivation_time(is_active, None)
                opaque = dumps(data)

                insert = wrapper.create(pattern, opaque)
                _ = session.execute(insert)
                out_created.append(item)

                logger.info('Created event permission %s', pattern)

        session.commit()

        return out_created, out_updated

# ################################################################################################################################
# ################################################################################################################################
