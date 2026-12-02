# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from unittest import TestCase

# Zato
from zato.common.audit_log.api import AuditEvent, AuditOutcome, AuditSource
from zato.common.audit_log.common import MCPAttr
from zato.common.json_internal import dumps, loads
from zato.common.test import _test_identity, _test_public_name
from zato.common.typing_ import cast_
from zato.common.util.safeguards.config import build_safeguard_config
from zato.common.util.truncate.tokens import build_token_cap_config
from zato.server.connection.mcp.audit import build_audit_event, build_rate_limit_audit_event, Method_Rate_Limited, \
    Method_Session_Delete, Method_Unknown
from zato.server.connection.mcp.handler import MCPHandler, _mcp_protocol_version
from zato.server.connection.mcp.prompts import SkillPrompts
from zato.server.connection.mcp.session import MCPSessionManager

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist, stranydict, strnone
    from zato.server.connection.mcp.registry import ToolRegistry

    ToolRegistry = ToolRegistry

# ################################################################################################################################
# ################################################################################################################################

# What every builder test uses unless it overrides a field
_gateway_name = 'demo.mcp'
_sec_def_name = 'test.mcp.auth'
_cid = 'test-cid-123'
_session_id = 'mcp0123456789'
_remote_address = '10.20.30.40'

# ################################################################################################################################
# ################################################################################################################################

def _build(**overrides:'any_') -> 'stranydict':
    """ Calls build_audit_event with defaults that each test overrides as needed.
    """

    kwargs:'stranydict' = {
        'gateway_name': _gateway_name,
        'sec_def_name': _sec_def_name,
        'cid': _cid,
        'method': 'tools/call',
        'tool_name': 'crm.get-customer',
        'session_id': _session_id,
        'remote_address': _remote_address,
        'response_body': {'jsonrpc': '2.0', 'id': 1, 'result': {'content': []}},
        'response_size': 512,
        'status_code': 200,
        'duration_ms': 12.345,
        'request_size': 256,
    }
    kwargs.update(overrides)

    out = build_audit_event(**kwargs)
    return out

# ################################################################################################################################
# ################################################################################################################################

class BuildAuditEvent(TestCase):
    """ Tests for the published column mapping of the MCP audit log.
    """

    def test_tools_call_maps_every_column(self) -> 'None':

        event = _build()

        self.assertEqual(event['source'], AuditSource.MCP)
        self.assertEqual(event['event_type'], AuditEvent.MCP_Tools_Call)
        self.assertEqual(event['object_name'], _gateway_name)
        self.assertEqual(event['cid'], _cid)
        self.assertEqual(event['endpoint'], 'crm.get-customer')
        self.assertEqual(event['ext_client_id'], _sec_def_name)
        self.assertEqual(event['sub_key'], _session_id)
        self.assertEqual(event['size'], 512)
        self.assertEqual(event['outcome'], AuditOutcome.OK)
        self.assertEqual(event['duration_ms'], 13)

        data = loads(event['data'])
        self.assertEqual(data, {
            'remote_address': _remote_address,
            'method': 'tools/call',
            'duration_ms': 12.35,
            'request_size': 256,
        })

    def test_each_method_maps_to_its_event_type(self) -> 'None':

        cases = {
            'initialize': AuditEvent.MCP_Initialize,
            'tools/list': AuditEvent.MCP_Tools_List,
            'tools/call': AuditEvent.MCP_Tools_Call,
            'server/discover': AuditEvent.MCP_Discover,
            Method_Session_Delete: AuditEvent.MCP_Session_Delete,
        }

        for method, expected_event_type in cases.items():
            event = _build(method=method)
            self.assertEqual(event['event_type'], expected_event_type)

    def test_methods_outside_the_set_audit_as_their_literal_name(self) -> 'None':

        event = _build(method='ping')
        self.assertEqual(event['event_type'], 'ping')

        event = _build(method='notifications/initialized')
        self.assertEqual(event['event_type'], 'notifications/initialized')

    def test_an_unparseable_request_audits_as_unknown(self) -> 'None':

        event = _build(method=None)
        self.assertEqual(event['event_type'], Method_Unknown)

        data = loads(event['data'])
        self.assertEqual(data['method'], Method_Unknown)

    def test_no_tool_name_and_no_session_map_to_empty_columns(self) -> 'None':

        event = _build(method='tools/list', tool_name=None, session_id=None)

        self.assertEqual(event['endpoint'], '')
        self.assertEqual(event['sub_key'], '')

    def test_a_jsonrpc_error_body_means_the_error_outcome(self) -> 'None':

        body = {'jsonrpc': '2.0', 'id': 1, 'error': {'code': -32602, 'message': 'Unknown parameter: `colour`'}}
        event = _build(response_body=body)

        self.assertEqual(event['outcome'], AuditOutcome.Error)

        data = loads(event['data'])
        self.assertEqual(data['error_code'], -32602)
        self.assertEqual(data['error_message'], 'Unknown parameter: `colour`')

    def test_a_non_2xx_status_means_the_error_outcome(self) -> 'None':

        event = _build(response_body=None, status_code=400)
        self.assertEqual(event['outcome'], AuditOutcome.Error)

        # There was no JSON-RPC error object, so no error fields appear in data
        data = loads(event['data'])
        self.assertNotIn('error_code', data)
        self.assertNotIn('error_message', data)

    def test_the_payload_is_never_included(self) -> 'None':

        secret = 'PESEL 02070803628 must never reach the audit log'
        body = {'jsonrpc': '2.0', 'id': 1, 'result': {'content': [{'type': 'text', 'text': secret}]}}

        event = _build(response_body=body)

        self.assertNotIn(secret, event['data'])
        self.assertNotIn('02070803628', event['data'])

# ################################################################################################################################
# ################################################################################################################################

class AuditAttrs(TestCase):
    """ Tests for the attributes an event has next to its row - what the alert collectors count in SQL.
    """

    def test_the_method_and_the_request_size_are_always_attrs(self) -> 'None':

        event = _build()

        self.assertEqual(event['attrs'], {MCPAttr.Method: 'tools/call', MCPAttr.Request_Size: 256})

        event = _build(method='tools/list', tool_name=None)
        self.assertEqual(event['attrs'], {MCPAttr.Method: 'tools/list', MCPAttr.Request_Size: 256})

    def test_an_invalid_call_carries_its_error_code(self) -> 'None':

        for error_code in (-32601, -32602):
            body = {'jsonrpc': '2.0', 'id': 1, 'error': {'code': error_code, 'message': 'Refused'}}
            event = _build(response_body=body)

            self.assertEqual(event['attrs'][MCPAttr.Error_Code], error_code)

        # A tool result flagged isError has no code
        body = {'jsonrpc': '2.0', 'id': 1, 'result': {'isError': True, 'content': []}}
        event = _build(response_body=body)

        self.assertEqual(event['outcome'], AuditOutcome.Error)
        self.assertNotIn(MCPAttr.Error_Code, event['attrs'])

    def test_a_rejection_carries_its_reject_kind(self) -> 'None':

        event = _build(trace={'reject_kind': 'size', 'tokens_before': 9000})

        self.assertEqual(event['attrs'][MCPAttr.Reject_Kind], 'size')
        self.assertEqual(event['attrs'][MCPAttr.Tokens_Before], 9000)
        self.assertNotIn(MCPAttr.Was_Truncated, event['attrs'])

    def test_a_truncation_carries_its_flag_and_both_token_counts(self) -> 'None':

        event = _build(trace={'was_truncated': True, 'tokens_before': 9000, 'tokens_after': 2000, 'pii_count': 3})

        self.assertEqual(event['attrs'][MCPAttr.Was_Truncated], True)
        self.assertEqual(event['attrs'][MCPAttr.Tokens_Before], 9000)
        self.assertEqual(event['attrs'][MCPAttr.Tokens_After], 2000)

        # What the collectors do not count stays in the data document alone
        self.assertNotIn('pii_count', event['attrs'])
        self.assertEqual(loads(event['data'])['pii_count'], 3)

    def test_the_auth_block_lands_in_data_and_three_of_its_fields_are_attrs(self) -> 'None':

        auth = {
            'type': 'bearer_jwt',
            'definition': 'billing.agents',
            'identity': 'alice',
            'issuer': 'https://idp.example.com/realms/zato',
            'audience': 'zato-mcp',
            'client': 'cursor',
            'scopes': ['openid', 'profile'],
            'token_id': 'abc',
            'expires_at': 1700000000,
            'claims_matched': ['roles=Billing.Agent'],
            'reason': '',
            'claim': '',
        }

        event = _build(auth=auth)

        self.assertEqual(loads(event['data'])['auth'], auth)
        self.assertEqual(event['attrs'][MCPAttr.Identity], 'alice')
        self.assertEqual(event['attrs'][MCPAttr.Client], 'cursor')

        # An accepted caller has no reason, and the rest of the block stays in the data document alone
        self.assertNotIn(MCPAttr.Reason, event['attrs'])
        self.assertNotIn('issuer', event['attrs'])
        self.assertNotIn('scopes', event['attrs'])

    def test_a_refused_caller_carries_its_reason_as_an_attr(self) -> 'None':

        auth = {'type': 'bearer_jwt', 'definition': '', 'identity': '', 'client': '', 'reason': 'expired', 'claim': ''}
        event = _build(auth=auth)

        self.assertEqual(event['attrs'][MCPAttr.Reason], 'expired')
        self.assertNotIn(MCPAttr.Identity, event['attrs'])
        self.assertNotIn(MCPAttr.Client, event['attrs'])

    def test_a_rate_limited_request_audits_under_its_own_event_type(self) -> 'None':

        event = build_rate_limit_audit_event(_gateway_name, _sec_def_name, _cid, _session_id, _remote_address,
            retry_after_seconds=30, request_size=256)

        self.assertEqual(event['source'], AuditSource.MCP)
        self.assertEqual(event['event_type'], AuditEvent.Rate_Limited)
        self.assertEqual(event['object_name'], _gateway_name)
        self.assertEqual(event['ext_client_id'], _sec_def_name)
        self.assertEqual(event['sub_key'], _session_id)
        self.assertEqual(event['outcome'], AuditOutcome.Error)
        self.assertEqual(event['endpoint'], '')
        self.assertEqual(event['size'], 0)
        self.assertEqual(event['attrs'], {MCPAttr.Method: Method_Rate_Limited, MCPAttr.Request_Size: 256})

        data = loads(event['data'])
        self.assertEqual(data['retry_after_seconds'], 30)
        self.assertEqual(data['remote_address'], _remote_address)

# ################################################################################################################################
# ################################################################################################################################

# The tool the response-metadata tests invoke
_test_tool_name = 'crm.get-customer'

# ################################################################################################################################

class _MockToolRegistry:
    """ Mock tool registry that allows the one tool the tests invoke.
    """
    def get_tools(self) -> 'anylist':
        return []

    def get_tools_page(self, cursor:'strnone' = None) -> 'tuple':
        return [], None

    def is_tool_allowed(self, service_name:'str') -> 'bool':
        return service_name == _test_tool_name

# ################################################################################################################################

def _make_handler() -> 'MCPHandler':
    """ Creates an MCPHandler with every shaping stage and input validation off.
    """

    def invoke_func(service_name:'str', payload:'anydict') -> 'anydict':
        return {}

    registry = _MockToolRegistry()
    session_manager = MCPSessionManager()

    safeguard_config = build_safeguard_config({})
    token_cap_config = build_token_cap_config({})

    tool_registry = cast_('ToolRegistry', registry)

    out = MCPHandler(tool_registry, invoke_func, session_manager, safeguard_config, token_cap_config, False, SkillPrompts('', []), _test_public_name)
    return out

# ################################################################################################################################
# ################################################################################################################################

class ResponseMetadata(TestCase):
    """ Tests that handle_raw_request records the method and tool name on MCPResponse,
    so the endpoint can audit without re-parsing the raw body.
    """

    def test_tools_call_records_method_and_tool_name(self) -> 'None':

        handler = _make_handler()
        session_id = handler.session_manager.create(_mcp_protocol_version, _test_identity)

        request = {
            'jsonrpc': '2.0',
            'method': 'tools/call',
            'id': 1,
            'params': {'name': _test_tool_name, 'arguments': {}},
        }

        mcp_response = handler.handle_raw_request(dumps(request), _test_identity, session_id=session_id)

        self.assertEqual(mcp_response.method, 'tools/call')
        self.assertEqual(mcp_response.tool_name, _test_tool_name)

    def test_other_methods_record_the_method_without_a_tool_name(self) -> 'None':

        handler = _make_handler()
        session_id = handler.session_manager.create(_mcp_protocol_version, _test_identity)

        request = {'jsonrpc': '2.0', 'method': 'ping', 'id': 1}
        mcp_response = handler.handle_raw_request(dumps(request), _test_identity, session_id=session_id)

        self.assertEqual(mcp_response.method, 'ping')
        self.assertIsNone(mcp_response.tool_name)

    def test_an_unparseable_request_records_no_method(self) -> 'None':

        handler = _make_handler()
        mcp_response = handler.handle_raw_request(b'this is not json', _test_identity)

        self.assertIsNone(mcp_response.method)
        self.assertIsNone(mcp_response.tool_name)

# ################################################################################################################################
# ################################################################################################################################
