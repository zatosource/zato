# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import subprocess
import sys
import tempfile
from logging import basicConfig, getLogger, WARN
from unittest import main, TestCase

# The directory with the throwaway test environment helpers
_this_directory = os.path.dirname(__file__)
sys.path.insert(0, _this_directory)

# PyYAML
import yaml  # noqa: E402

# Zato
from zato.cli.enmasse.client import get_session_from_server_dir  # noqa: E402
from zato.cli.enmasse.util.secrets import load_opaque  # noqa: E402
from zato.common.crypto.api import CryptoManager  # noqa: E402
from zato.common.odb.model import GenericConn, HTTPSOAP, Job, OAuth, SQLConnectionPool  # noqa: E402
from zato.common.test.enmasse_.env_helper import create_environment, delete_environment  # noqa: E402
from zato.common.util.open_ import open_w  # noqa: E402

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.test.enmasse_.env_helper import TestEnvironment
    from zato.common.typing_ import any_, anydict, anylist

    TestEnvironment = TestEnvironment

# ################################################################################################################################
# ################################################################################################################################

basicConfig(level=WARN, format='%(asctime)s - %(message)s')
logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# The zato binary of the checkout the tests run from
_zato_base = os.path.normpath(os.path.join(_this_directory, '..', '..', '..', '..'))
_zato_bin = os.path.join(_zato_base, 'bin', 'zato')

# How long a single enmasse invocation may take, in seconds
_enmasse_timeout = 120

# The sections the test exports
_include_types = 'security,scheduler,ldap,mongodb,sql,channel_rest'

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    LDAP_Server_1 = 'ldaps://ldap1.example.com:636'
    LDAP_Server_2 = 'ldaps://ldap2.example.com:636'

    MongoDB_Server_1 = 'mongodb1.example.com:27017'
    MongoDB_Server_2 = 'mongodb2.example.com:27017'

    Claim_1 = 'department=Accounting'
    Claim_2 = 'region=North America'

    Extra_Field_1 = 'audience=example.com'
    Extra_Field_2 = 'resource=https://api.example.com'

    Job_Extra_1 = 'customer_id=123'
    Job_Extra_2 = 'customer_name=John Smith'

    SQL_Extra = 'connect_timeout=10'

    Gateway_Service = 'demo.ping'

# ################################################################################################################################
# ################################################################################################################################

# The YAML below gives each field that is stored as newline-separated text in every shape a YAML file may use -
# one line of text, several lines of text and a list.
template_text_list_fields = """
security:
  - name: enmasse.text-list.bearer.{test_suffix}
    type: bearer_token
    username: enmasse-client-id
    password: enmasse-client-secret
    auth_endpoint: https://auth.example.com/oauth2/token
    extra_fields:
      - {extra_field_1}
      - {extra_field_2}
    claims:
      - {claim_1}
      - {claim_2}

scheduler:
  - name: enmasse.text-list.job.{test_suffix}
    service: demo.ping
    job_type: interval_based
    start_date: '2026-01-01 08:00:00'
    seconds: 30
    extra:
      - {job_extra_1}
      - {job_extra_2}

ldap:
  - name: enmasse.text-list.ldap.text.{test_suffix}
    username: 'CN=Directory Reader,OU=Service accounts,OU=Privileged Users,DC=example,DC=com'
    auth_type: NTLM
    password: enmasse-ldap-password
    server_list: {ldap_server_1}

  - name: enmasse.text-list.ldap.lines.{test_suffix}
    username: 'CN=Directory Reader,OU=Service accounts,OU=Privileged Users,DC=example,DC=com'
    auth_type: NTLM
    password: enmasse-ldap-password
    server_list: |
      {ldap_server_1}
      {ldap_server_2}

  - name: enmasse.text-list.ldap.list.{test_suffix}
    username: 'CN=Directory Reader,OU=Service accounts,OU=Privileged Users,DC=example,DC=com'
    auth_type: NTLM
    password: enmasse-ldap-password
    server_list:
      - {ldap_server_1}
      - {ldap_server_2}

mongodb:
  - name: enmasse.text-list.mongodb.{test_suffix}
    server_list:
      - {mongodb_server_1}
      - {mongodb_server_2}

sql:
  - name: enmasse.text-list.sql.{test_suffix}
    type: postgresql
    host: 127.0.0.1
    port: 5432
    db_name: billing
    username: billing
    password: enmasse-sql-password
    extra: {sql_extra}

channel_rest:
  - name: enmasse.text-list.channel.{test_suffix}
    service: demo.ping
    url_path: /enmasse/text-list/{test_suffix}
    gateway_service_list: {gateway_service}
"""

# ################################################################################################################################
# ################################################################################################################################

class EnmasseTextListFieldsTestCase(TestCase):
    """ Runs against a throwaway quickstart environment with a PostgreSQL database of its own,
    created in setUpClass and deleted in tearDownClass - no pre-existing environment is ever used.
    """

    environment: 'TestEnvironment'

    @classmethod
    def setUpClass(class_) -> 'None':
        class_.environment = create_environment('zato-enmasse-text-list-')

# ################################################################################################################################

    @classmethod
    def tearDownClass(class_) -> 'None':
        delete_environment(class_.environment)

# ################################################################################################################################

    def invoke_enmasse(self, config_path:'str', is_import:'bool'=True) -> 'None':
        """ Runs the enmasse CLI against the throwaway environment's server directory.
        """
        args = [_zato_bin, 'enmasse', self.environment.server_dir, '--verbose', '--missing-wait-time', '1']

        if is_import:
            args.extend(['--import', '--input', config_path])
        else:
            args.extend(['--export', '--output', config_path, '--include-type', _include_types])

        # No server is running in the throwaway environment, so no config reload is possible
        enmasse_env = os.environ.copy()
        enmasse_env['Zato_Needs_Config_Reload'] = 'False'

        result = subprocess.run(args, capture_output=True, text=True, timeout=_enmasse_timeout, env=enmasse_env)

        if result.returncode != 0:
            self.fail(f'enmasse failed (exit {result.returncode}):\nstdout: {result.stdout}\nstderr: {result.stderr}')

        if 'error' in result.stdout:
            self.fail(f'Found an error in enmasse stdout:\n{result.stdout}')

        if 'error' in result.stderr:
            self.fail(f'Found an error in enmasse stderr:\n{result.stderr}')

# ################################################################################################################################

    def get_row(self, model:'any_', name:'str') -> 'any_':
        """ Returns the row of the given model by name, through a session of its own.
        """
        session = get_session_from_server_dir(self.environment.server_dir)

        try:
            out = session.query(model).filter_by(name=name).one()
            session.expunge(out)
        finally:
            session.close()

        return out

# ################################################################################################################################

    def get_opaque(self, model:'any_', name:'str') -> 'anydict':
        """ Returns the opaque attributes of the row of the given model by name.
        """
        row = self.get_row(model, name)

        out = load_opaque(row.opaque1)
        return out

# ################################################################################################################################

    def index_by_name(self, items:'anylist') -> 'anydict':
        """ Returns the items of an exported section keyed by their names.
        """
        out = {}

        for item in items:
            out[item['name']] = item

        return out

# ################################################################################################################################

    def assert_stored_values(self, test_suffix:'str') -> 'None':
        """ Confirms that each field is stored as the newline-separated text that the Dashboard saves.
        """

        # The claims and extra fields of a bearer token definition ..
        opaque = self.get_opaque(OAuth, f'enmasse.text-list.bearer.{test_suffix}')
        self.assertEqual(opaque['claims'], f'{ModuleCtx.Claim_1}\n{ModuleCtx.Claim_2}')
        self.assertEqual(opaque['extra_fields'], f'{ModuleCtx.Extra_Field_1}\n{ModuleCtx.Extra_Field_2}')

        # .. the extra data of a scheduler job ..
        job = self.get_row(Job, f'enmasse.text-list.job.{test_suffix}')
        self.assertEqual(job.extra, f'{ModuleCtx.Job_Extra_1}\n{ModuleCtx.Job_Extra_2}')

        # .. the server list of an LDAP connection, whichever shape the YAML gave it in ..
        opaque = self.get_opaque(GenericConn, f'enmasse.text-list.ldap.text.{test_suffix}')
        self.assertEqual(opaque['server_list'], ModuleCtx.LDAP_Server_1)

        opaque = self.get_opaque(GenericConn, f'enmasse.text-list.ldap.lines.{test_suffix}')
        self.assertEqual(opaque['server_list'], f'{ModuleCtx.LDAP_Server_1}\n{ModuleCtx.LDAP_Server_2}')

        opaque = self.get_opaque(GenericConn, f'enmasse.text-list.ldap.list.{test_suffix}')
        self.assertEqual(opaque['server_list'], f'{ModuleCtx.LDAP_Server_1}\n{ModuleCtx.LDAP_Server_2}')

        # .. the server list of a MongoDB connection ..
        opaque = self.get_opaque(GenericConn, f'enmasse.text-list.mongodb.{test_suffix}')
        self.assertEqual(opaque['server_list'], f'{ModuleCtx.MongoDB_Server_1}\n{ModuleCtx.MongoDB_Server_2}')

        # .. the extra options of an SQL connection ..
        pool = self.get_row(SQLConnectionPool, f'enmasse.text-list.sql.{test_suffix}')
        self.assertEqual(pool.extra, ModuleCtx.SQL_Extra)

        # .. and the gateway services of a REST channel.
        opaque = self.get_opaque(HTTPSOAP, f'enmasse.text-list.channel.{test_suffix}')
        self.assertEqual(opaque['gateway_service_list'], ModuleCtx.Gateway_Service)

# ################################################################################################################################

    def test_text_list_fields_round_trip(self) -> 'None':
        """ Fields stored as newline-separated text are imported from any YAML shape, exported as YAML lists
        with one value per item, and survive a re-import of the export.
        """
        tmp_dir = tempfile.gettempdir()
        test_suffix = CryptoManager.generate_hex_string()

        import_path = os.path.join(tmp_dir, f'zato-enmasse-text-list-import-{test_suffix}.yaml')
        export_path = os.path.join(tmp_dir, f'zato-enmasse-text-list-export-{test_suffix}.yaml')

        data = template_text_list_fields.format(
            test_suffix=test_suffix,
            ldap_server_1=ModuleCtx.LDAP_Server_1,
            ldap_server_2=ModuleCtx.LDAP_Server_2,
            mongodb_server_1=ModuleCtx.MongoDB_Server_1,
            mongodb_server_2=ModuleCtx.MongoDB_Server_2,
            claim_1=ModuleCtx.Claim_1,
            claim_2=ModuleCtx.Claim_2,
            extra_field_1=ModuleCtx.Extra_Field_1,
            extra_field_2=ModuleCtx.Extra_Field_2,
            job_extra_1=ModuleCtx.Job_Extra_1,
            job_extra_2=ModuleCtx.Job_Extra_2,
            sql_extra=ModuleCtx.SQL_Extra,
            gateway_service=ModuleCtx.Gateway_Service,
        )

        with open_w(import_path) as import_file:
            _ = import_file.write(data)

        try:
            # Import the definitions ..
            self.invoke_enmasse(import_path)

            # .. each field is stored as the newline-separated text that the Dashboard saves ..
            self.assert_stored_values(test_suffix)

            # .. a second import of the same file must be a no-op, not an error ..
            self.invoke_enmasse(import_path)

            # .. now export everything the test created ..
            self.invoke_enmasse(export_path, is_import=False)

            with open(export_path, 'r') as export_file:
                export_data = export_file.read()

            exported = yaml.safe_load(export_data)

            # .. the claims and extra fields of the bearer token are lists ..
            security_by_name = self.index_by_name(exported['security'])
            bearer = security_by_name[f'enmasse.text-list.bearer.{test_suffix}']
            self.assertEqual(bearer['claims'], [ModuleCtx.Claim_1, ModuleCtx.Claim_2])
            self.assertEqual(bearer['extra_fields'], [ModuleCtx.Extra_Field_1, ModuleCtx.Extra_Field_2])

            # .. so is the extra data of the scheduler job ..
            jobs_by_name = self.index_by_name(exported['scheduler'])
            job = jobs_by_name[f'enmasse.text-list.job.{test_suffix}']
            self.assertEqual(job['extra'], [ModuleCtx.Job_Extra_1, ModuleCtx.Job_Extra_2])

            # .. each LDAP server list is a list of whole addresses, never of single characters ..
            ldap_by_name = self.index_by_name(exported['ldap'])

            ldap = ldap_by_name[f'enmasse.text-list.ldap.text.{test_suffix}']
            self.assertEqual(ldap['server_list'], [ModuleCtx.LDAP_Server_1])

            ldap = ldap_by_name[f'enmasse.text-list.ldap.lines.{test_suffix}']
            self.assertEqual(ldap['server_list'], [ModuleCtx.LDAP_Server_1, ModuleCtx.LDAP_Server_2])

            ldap = ldap_by_name[f'enmasse.text-list.ldap.list.{test_suffix}']
            self.assertEqual(ldap['server_list'], [ModuleCtx.LDAP_Server_1, ModuleCtx.LDAP_Server_2])

            # .. the MongoDB server list is the text it is stored as ..
            mongodb_by_name = self.index_by_name(exported['mongodb'])
            mongodb = mongodb_by_name[f'enmasse.text-list.mongodb.{test_suffix}']
            self.assertEqual(mongodb['server_list'], f'{ModuleCtx.MongoDB_Server_1}\n{ModuleCtx.MongoDB_Server_2}')

            # .. the SQL extra options are a list ..
            sql_by_name = self.index_by_name(exported['sql'])
            sql = sql_by_name[f'enmasse.text-list.sql.{test_suffix}']
            self.assertEqual(sql['extra'], [ModuleCtx.SQL_Extra])

            # .. and so are the gateway services of the REST channel ..
            channels_by_name = self.index_by_name(exported['channel_rest'])
            channel = channels_by_name[f'enmasse.text-list.channel.{test_suffix}']
            self.assertEqual(channel['gateway_service_list'], [ModuleCtx.Gateway_Service])

            # .. finally, a re-import of the export stores the same text as the original import did.
            self.invoke_enmasse(export_path)
            self.assert_stored_values(test_suffix)

        finally:
            if os.path.exists(import_path):
                os.remove(import_path)

            if os.path.exists(export_path):
                os.remove(export_path)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = main()

# ################################################################################################################################
# ################################################################################################################################
