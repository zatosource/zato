# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import unittest
from io import BytesIO
from typing import NamedTuple
from unittest.mock import MagicMock, patch

# hypothesis
from hypothesis import given, HealthCheck, settings as hypothesis_settings
from hypothesis import strategies as st

# Zato
from zato.common.api import CONTENT_TYPE, DATA_FORMAT, MISC, IO, URL_PARAMS_PRIORITY, ZATO_NONE
from zato.common.exception import (
    BackendInvocationError, BadRequest, Forbidden, MethodNotAllowed,
    NotFound, ServiceMissingException, TooManyRequests, Unauthorized,
)
from zato.server.connection.http_soap.channel import (
    logger as channel_logger, RequestDispatcher, RequestHandler, _RequestMeta, status_response
)
from zato.common.typing_ import cast_
from zato.common.test.expected_records import expected_records

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict

# ################################################################################################################################
# ################################################################################################################################

_test_cid = 'zcid-test-0001'

# ################################################################################################################################
# ################################################################################################################################

def _make_meta(
    http_method:'str'='GET',
    http_accept:'str'='accept_any_internal',
    path_info:'str'='/test/path',
    raw_uri:'str'='/test/path',
    remote_port:'str'='12345',
) -> '_RequestMeta':
    """ Builds a _RequestMeta with sane defaults.
    """
    out = _RequestMeta(
        http_method=http_method,
        http_accept=http_accept,
        path_info=path_info,
        raw_uri=raw_uri,
        remote_port=remote_port,
    )
    return out

# ################################################################################################################################

def _make_channel_item(overrides:'anydict | None'=None) -> 'anydict':
    """ Builds a minimal channel_item dict.
    """
    out = {
        'id': 1,
        'name': 'test.channel',
        'is_active': True,
        'service_name': 'test.service',
        'service_impl_name': 'test.service.impl',
        'match_target': '/test/path::GET::*::*',
        'data_format': DATA_FORMAT.JSON,
        'transport': 'plain_http',
        'merge_url_params_req': True,
        'url_params_pri': 'qs-over-path',
        'params_pri': 'qs-over-path',
        'security_groups_ctx': None,
    }
    if overrides:
        out.update(overrides)
    return out

# ################################################################################################################################

def _make_sec(sec_def:'any_'=ZATO_NONE) -> 'MagicMock':
    """ Builds a mock security object.
    """
    out = MagicMock()
    out.sec_def = sec_def
    return out

# ################################################################################################################################

def _make_request_ctx(overrides:'anydict | None'=None) -> 'anydict':
    """ Builds a minimal WSGI environ dict.
    """
    out:'anydict' = {
        'REQUEST_METHOD': 'GET',
        'PATH_INFO': '/test/path',
        'RAW_URI': '/test/path',
        'REMOTE_PORT': '12345',
        'HTTP_ACCEPT': '*/*',
        'wsgi.input': BytesIO(b''),
        'zato.http.raw_request': b'',
        'zato.http.response.headers': {},
    }
    if overrides:
        out.update(overrides)
    return out

# ################################################################################################################################

def _make_response(
    payload:'any_'=b'{"response":"ok"}',
    content_type:'str'='application/json',
    headers:'anydict | None'=None,
    status_code:'int'=200,
) -> 'MagicMock':
    """ Builds a mock response object.
    """
    out = MagicMock()
    out.payload = payload
    out.content_type = content_type
    out.headers = headers if headers is not None else {}
    out.status_code = status_code
    return out

# ################################################################################################################################

class _DispatcherCtx(NamedTuple):
    dispatcher: 'RequestDispatcher'
    mock_url_data: 'MagicMock'
    mock_handler: 'MagicMock'
    mock_handle: 'MagicMock'
    mock_check_security: 'MagicMock'
    mock_create_channel_params: 'MagicMock'

# ################################################################################################################################

def _make_dispatcher(
    channel_item:'anydict | None'=None,
    sec:'MagicMock | None'=None,
    response:'MagicMock | None'=None,
) -> '_DispatcherCtx':
    """ Builds a RequestDispatcher with all dependencies mocked.
    """
    if channel_item is None:
        channel_item = _make_channel_item()

    if sec is None:
        sec = _make_sec()

    if response is None:
        response = _make_response()

    server = MagicMock()
    server.rest_log_ignore = set()

    # The channel's service is deployed and, like every ordinary service, it does not
    # accept requests whose credentials did not authenticate.
    service_class = MagicMock()
    service_class.handles_auth_rejection = False
    server.service_store.name_to_impl_name = {channel_item['service_name']: channel_item['service_impl_name']}
    server.service_store.services = {channel_item['service_impl_name']: {'service_class': service_class}}

    url_data = MagicMock()
    url_data.match.return_value = ('/test/path', channel_item)
    url_data.url_sec = {channel_item['match_target']: sec}

    request_handler = MagicMock()
    request_handler.handle.return_value = response
    request_handler.create_channel_params.return_value = {'param1': 'value1'}

    dispatcher = RequestDispatcher(
        server=server,
        url_data=url_data,
        request_handler=request_handler,
        return_tracebacks=False,
        default_error_message='Internal server error',
        http_methods_allowed=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD'],
    )

    out = _DispatcherCtx(
        dispatcher=dispatcher,
        mock_url_data=url_data,
        mock_handler=request_handler,
        mock_handle=request_handler.handle,
        mock_check_security=url_data.check_security,
        mock_create_channel_params=request_handler.create_channel_params,
    )

    return out

# ################################################################################################################################
# ################################################################################################################################

class ExtractPostDataTestCase(unittest.TestCase):
    """ Tests for _extract_post_data.
    """

# ################################################################################################################################

    def test_non_form_data_format_returns_empty_dict(self) -> 'None':
        """ When data_format is not FORM_DATA, an empty dict is returned.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': DATA_FORMAT.JSON})
        request_ctx = _make_request_ctx()

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {})

# ################################################################################################################################

    def test_form_data_format_wrong_content_type_returns_empty_dict(self) -> 'None':
        """ When data_format is FORM_DATA but content type does not match, an empty dict is returned.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'application/json'})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {})

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.util_get_form_data')
    def test_form_data_format_matching_content_type_returns_parsed_data(self, mock_get_form_data:'MagicMock') -> 'None':
        """ When data_format is FORM_DATA and content type matches, parsed form data is returned.
        """
        mock_get_form_data.return_value = {'key': 'value'}
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'application/x-www-form-urlencoded'})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {'key': 'value'})

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.util_get_form_data')
    def test_form_data_sets_oauth_post_data(self, mock_get_form_data:'MagicMock') -> 'None':
        """ When form data is extracted, it is also stored in request_ctx under 'zato.oauth.post_data'.
        """
        mock_get_form_data.return_value = {'token': 'abc'}
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'application/x-www-form-urlencoded'})

        _ = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(request_ctx['zato.oauth.post_data'], {'token': 'abc'})

# ################################################################################################################################

    def test_form_data_no_content_type_header_returns_empty_dict(self) -> 'None':
        """ When CONTENT_TYPE is missing from request_ctx, an empty dict is returned.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx()

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {})

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.util_get_form_data')
    def test_multipart_form_data_content_type(self, mock_get_form_data:'MagicMock') -> 'None':
        """ When content type starts with 'multipart/form-data', form data is extracted.
        """
        mock_get_form_data.return_value = {'file': 'data'}
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'multipart/form-data; boundary=---abc'})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {'file': 'data'})

# ################################################################################################################################
# ################################################################################################################################

class CheckSecurityTestCase(unittest.TestCase):
    """ Tests for _check_security.
    """

# ################################################################################################################################

    def test_sec_def_is_zato_none_skips_check(self) -> 'None':
        """ When sec_def is ZATO_NONE, check_security is not called.
        """
        ctx = _make_dispatcher(sec=_make_sec(ZATO_NONE))
        channel_item = _make_channel_item()
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        ctx.mock_check_security.assert_not_called()

# ################################################################################################################################

    def test_sec_def_not_zato_none_calls_check_security(self) -> 'None':
        """ When sec_def is not ZATO_NONE, check_security is called with correct args.
        Uses 'APIKEY' which sorts lower than 'ZATO_NONE' to kill the > mutant.
        """
        sec = _make_sec('APIKEY')
        ctx = _make_dispatcher(sec=sec)
        channel_item = _make_channel_item()
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        ctx.mock_check_security.assert_called_once_with(
            sec, _test_cid, channel_item, meta.path_info,
            b'payload', request_ctx, {}, config_manager, enforce_auth=True)

# ################################################################################################################################

    def test_check_security_raises_unauthorized_propagates(self) -> 'None':
        """ When check_security raises Unauthorized, it propagates.
        """
        sec = _make_sec('basic_auth')
        ctx = _make_dispatcher(sec=sec)
        ctx.mock_check_security.side_effect = Unauthorized(_test_cid, 'Bad creds', 'basic')
        channel_item = _make_channel_item()
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        with self.assertRaises(Unauthorized):
            ctx.dispatcher._check_security(
                _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

# ################################################################################################################################

    def test_security_groups_ctx_none_skips_group_check(self) -> 'None':
        """ When security_groups_ctx is None, group check is skipped.
        """
        ctx = _make_dispatcher()
        mock_groups_check = MagicMock()
        ctx.dispatcher.check_security_via_groups = mock_groups_check # type: ignore
        channel_item = _make_channel_item({'security_groups_ctx': None})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        mock_groups_check.assert_not_called()

# ################################################################################################################################

    def test_security_groups_no_members_skips_group_check(self) -> 'None':
        """ When security_groups_ctx has no members, group check is skipped.
        """
        groups_ctx = MagicMock()
        groups_ctx.has_members.return_value = False

        sec = _make_sec('basic_auth')
        ctx = _make_dispatcher(sec=sec)
        mock_groups_check = MagicMock()
        ctx.dispatcher.check_security_via_groups = mock_groups_check # type: ignore
        channel_item = _make_channel_item({'security_groups_ctx': groups_ctx})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        mock_groups_check.assert_not_called()

# ################################################################################################################################

    def test_security_groups_with_members_calls_check(self) -> 'None':
        """ When security_groups_ctx has members, check_security_via_groups is called.
        """
        groups_ctx = MagicMock()
        groups_ctx.has_members.return_value = True

        ctx = _make_dispatcher()
        mock_groups_check = MagicMock()
        ctx.dispatcher.check_security_via_groups = mock_groups_check # type: ignore
        channel_item = _make_channel_item({'security_groups_ctx': groups_ctx})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        mock_groups_check.assert_called_once_with(
            _test_cid, 'test.channel', groups_ctx, request_ctx)

# ################################################################################################################################

    def test_security_groups_raises_forbidden_propagates(self) -> 'None':
        """ When check_security_via_groups raises Forbidden, it propagates.
        """
        groups_ctx = MagicMock()
        groups_ctx.has_members.return_value = True

        ctx = _make_dispatcher()
        ctx.dispatcher.check_security_via_groups = MagicMock(side_effect=Forbidden(_test_cid, 'Denied')) # type: ignore
        channel_item = _make_channel_item({'security_groups_ctx': groups_ctx})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        with self.assertRaises(Forbidden):
            ctx.dispatcher._check_security(
                _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

# ################################################################################################################################

    @expected_records(channel_logger.name)
    def test_empty_security_groups_only_protection_rejects(self) -> 'None':
        """ A channel whose only protection is a group with no members rejects the request.
        """
        groups_ctx = MagicMock()
        groups_ctx.has_members.return_value = False

        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'security_groups_ctx': groups_ctx})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        with self.assertRaises(Forbidden):
            ctx.dispatcher._check_security(
                _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

# ################################################################################################################################

    def test_empty_security_groups_with_sec_def_does_not_reject(self) -> 'None':
        """ A channel with a security definition of its own is not rejected by an empty group.
        """
        groups_ctx = MagicMock()
        groups_ctx.has_members.return_value = False

        sec = _make_sec('basic_auth')
        ctx = _make_dispatcher(sec=sec)
        channel_item = _make_channel_item({'security_groups_ctx': groups_ctx})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        ctx.mock_check_security.assert_called_once()

# ################################################################################################################################
# ################################################################################################################################

class InvokeServiceTestCase(unittest.TestCase):
    """ Tests for _invoke_service.
    """

# ################################################################################################################################

    def test_merge_url_params_true_calls_create_channel_params(self) -> 'None':
        """ When merge_url_params_req is True, create_channel_params is called.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'merge_url_params_req': True})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        _ = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {}, config_manager, {})

        ctx.mock_create_channel_params.assert_called_once()

# ################################################################################################################################

    def test_merge_url_params_false_passes_empty_dict(self) -> 'None':
        """ When merge_url_params_req is False, empty dict is passed as channel_params.
        """
        response = _make_response()
        ctx = _make_dispatcher(response=response)
        channel_item = _make_channel_item({'merge_url_params_req': False})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        _ = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {}, config_manager, {})

        call_args = ctx.mock_handle.call_args[0]
        channel_params_arg = call_args[9]
        self.assertEqual(channel_params_arg, {})

# ################################################################################################################################

    def test_handle_called_with_correct_args(self) -> 'None':
        """ handle is called with all the expected positional arguments.
        """
        response = _make_response()
        ctx = _make_dispatcher(response=response)
        channel_item = _make_channel_item()
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()
        headers_container = {'x-custom': 'val'}

        _ = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {'key': 'val'}, config_manager, headers_container)

        ctx.mock_handle.assert_called_once_with(
            _test_cid, '/test/path', channel_item, request_ctx,
            b'payload', config_manager,
            {'key': 'val'}, meta.path_info, {'param1': 'value1'}, headers_container)

# ################################################################################################################################

    def test_handle_return_value_forwarded(self) -> 'None':
        """ The response from handle is returned by _invoke_service.
        """
        response = _make_response(payload=b'hello')
        ctx = _make_dispatcher(response=response)
        channel_item = _make_channel_item()
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        result = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {}, config_manager, {})

        self.assertIs(result, response)

# ################################################################################################################################

    def test_create_channel_params_called_with_correct_args(self) -> 'None':
        """ create_channel_params is called with url_match, channel_item, request_ctx, payload, post_data.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'merge_url_params_req': True})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        _ = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {'post': 'data'}, config_manager, {})

        ctx.mock_create_channel_params.assert_called_once_with(
            '/test/path', channel_item, request_ctx, b'payload', {'post': 'data'})

# ################################################################################################################################
# ################################################################################################################################

class FormatResponseTestCase(unittest.TestCase):
    """ Tests for _format_response.
    """

# ################################################################################################################################

    def test_sets_content_type(self) -> 'None':
        """ Content-Type is set from response.content_type.
        """
        ctx = _make_dispatcher()
        response = _make_response(content_type='text/html')
        request_ctx = _make_request_ctx()

        _ = ctx.dispatcher._format_response(_make_channel_item(), request_ctx, response)

        self.assertEqual(request_ctx['zato.http.response.headers']['Content-Type'], 'text/html')

# ################################################################################################################################

    def test_merges_response_headers(self) -> 'None':
        """ Response headers are merged into request_ctx response headers.
        """
        ctx = _make_dispatcher()
        response = _make_response(headers={'X-Custom': 'abc'})
        request_ctx = _make_request_ctx()

        _ = ctx.dispatcher._format_response(_make_channel_item(), request_ctx, response)

        self.assertEqual(request_ctx['zato.http.response.headers']['X-Custom'], 'abc')

# ################################################################################################################################

    def test_sets_status_from_response_code(self) -> 'None':
        """ Status is set from status_response lookup.
        """
        ctx = _make_dispatcher()
        response = _make_response(status_code=200)
        request_ctx = _make_request_ctx()

        _ = ctx.dispatcher._format_response(_make_channel_item(), request_ctx, response)

        self.assertEqual(request_ctx['zato.http.response.status'], status_response[200])

# ################################################################################################################################
# ################################################################################################################################

class HypothesisTestCase(unittest.TestCase):
    """ Fuzz tests for _authenticate_and_invoke sub-methods.
    """

# ################################################################################################################################

    @given(content_type=st.text(min_size=0, max_size=200))
    @hypothesis_settings(max_examples=50, suppress_health_check=[HealthCheck.differing_executors])
    def test_fuzz_extract_post_data_random_content_types(self, content_type:'str') -> 'None':
        """ _extract_post_data does not crash on random content types.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': content_type})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertIsInstance(result, dict)

# ################################################################################################################################

    @given(payload_str=st.text(min_size=0, max_size=500))
    @hypothesis_settings(max_examples=50, suppress_health_check=[HealthCheck.differing_executors])
    def test_fuzz_format_response_random_payloads(self, payload_str:'str') -> 'None':
        """ _format_response does not crash on random payload strings.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item()
        request_ctx = _make_request_ctx()
        response = _make_response(payload=payload_str)

        result = ctx.dispatcher._format_response(channel_item, request_ctx, response)

        self.assertEqual(result, payload_str)

# ################################################################################################################################

    @given(path_info=st.text(min_size=1, max_size=200))
    @hypothesis_settings(max_examples=50, suppress_health_check=[HealthCheck.differing_executors])
    def test_fuzz_check_security_no_crash(self, path_info:'str') -> 'None':
        """ _check_security does not crash on random path_info values.
        """
        ctx = _make_dispatcher(sec=_make_sec(ZATO_NONE))
        channel_item = _make_channel_item()
        meta = _make_meta(path_info=path_info)
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'', {}, config_manager)

# ################################################################################################################################
# ################################################################################################################################

class GetFlattenedTestCase(unittest.TestCase):
    """ Tests for RequestHandler._get_flattened.
    """

# ################################################################################################################################

    def _make_handler(self) -> 'RequestHandler':
        """ Builds a RequestHandler with a mocked server.
        """
        server = MagicMock()
        out = RequestHandler(server)
        return out

# ################################################################################################################################

    def test_empty_params_returns_empty_dict(self) -> 'None':
        """ When params is empty bytes, an empty dict is returned.
        """
        handler = self._make_handler()

        result = handler._get_flattened(b'')

        self.assertEqual(result, {})

# ################################################################################################################################

    def test_single_value_unwraps_from_list(self) -> 'None':
        """ Single-value query params are unwrapped from the list.
        """
        handler = self._make_handler()

        result = handler._get_flattened(b'foo=bar')

        self.assertEqual(result, {'foo': 'bar'})

# ################################################################################################################################

    def test_multi_value_keeps_list(self) -> 'None':
        """ Multi-value query params keep the list form.
        """
        handler = self._make_handler()

        result = handler._get_flattened(b'foo=bar&foo=baz')

        self.assertEqual(result, {'foo': ['bar', 'baz']})

# ################################################################################################################################

    def test_multiple_keys_single_values(self) -> 'None':
        """ Multiple distinct keys each with a single value are all unwrapped.
        """
        handler = self._make_handler()

        result = handler._get_flattened(b'a=1&b=2&c=3')

        self.assertEqual(result, {'a': '1', 'b': '2', 'c': '3'})

# ################################################################################################################################

    def test_mixed_single_and_multi(self) -> 'None':
        """ Mix of single-value and multi-value keys.
        """
        handler = self._make_handler()

        result = handler._get_flattened(b'x=1&y=2&y=3')

        self.assertEqual(result, {'x': '1', 'y': ['2', '3']})

# ################################################################################################################################
# ################################################################################################################################

class CreateChannelParamsTestCase(unittest.TestCase):
    """ Tests for RequestHandler.create_channel_params.
    """

# ################################################################################################################################

    def _make_handler(self) -> 'RequestHandler':
        """ Builds a RequestHandler with a mocked server.
        """
        server = MagicMock()
        out = RequestHandler(server)
        return out

# ################################################################################################################################

    def _make_item(self, url_params_pri:'str'=URL_PARAMS_PRIORITY.QS_OVER_PATH, data_format:'str'='json') -> 'MagicMock':
        """ Builds a mock channel_item with attribute access.
        """
        item = MagicMock()
        item.url_params_pri = url_params_pri
        item.data_format = data_format
        return item

# ################################################################################################################################

    def test_qs_over_path_qs_overrides_conflicting_path_param(self) -> 'None':
        """ In QS_OVER_PATH mode, query string values override path params on key conflict.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.QS_OVER_PATH)
        request_ctx:'anydict' = {'QUERY_STRING': 'shared=qs_val', 'zato.http.response.headers': {}}

        result = handler.create_channel_params({'shared': 'path_val'}, item, request_ctx, b'', None)

        self.assertEqual(result['shared'], 'qs_val')

# ################################################################################################################################

    def test_path_over_qs_path_params_override_qs(self) -> 'None':
        """ In PATH_OVER_QS mode, path params override query string values.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.PATH_OVER_QS)
        request_ctx:'anydict' = {'QUERY_STRING': 'key=qs_val', 'zato.http.response.headers': {}}

        result = handler.create_channel_params({'key': 'path_val'}, item, request_ctx, b'', None)

        self.assertEqual(result['key'], 'path_val')

# ################################################################################################################################

    def test_qs_over_path_no_query_string(self) -> 'None':
        """ In QS_OVER_PATH mode with no query string, path params are unchanged.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.QS_OVER_PATH)
        request_ctx:'anydict' = {'QUERY_STRING': '', 'zato.http.response.headers': {}}

        result = handler.create_channel_params({'pk': 'pv'}, item, request_ctx, b'', None)

        self.assertEqual(result, {'pk': 'pv'})

# ################################################################################################################################

    def test_path_over_qs_no_query_string(self) -> 'None':
        """ In PATH_OVER_QS mode with no query string, path params are returned.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.PATH_OVER_QS)
        request_ctx:'anydict' = {'QUERY_STRING': '', 'zato.http.response.headers': {}}

        result = handler.create_channel_params({'pk': 'pv'}, item, request_ctx, b'', None)

        self.assertEqual(result, {'pk': 'pv'})

# ################################################################################################################################

    def test_post_data_provided_uses_post_data_directly(self) -> 'None':
        """ When post_data is provided, it is used directly without calling _get_flattened.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.QS_OVER_PATH)
        request_ctx:'anydict' = {'QUERY_STRING': '', 'zato.http.response.headers': {}}

        _ = handler.create_channel_params({}, item, request_ctx, b'raw', {'post_key': 'post_val'})

        self.assertEqual(request_ctx['zato.http.POST'], {'post_key': 'post_val'})

# ################################################################################################################################

    def test_no_data_format_calls_get_flattened_on_raw_request(self) -> 'None':
        """ When channel_item.data_format is falsy, _get_flattened is called on raw_request.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.QS_OVER_PATH, data_format='')
        request_ctx:'anydict' = {'QUERY_STRING': '', 'zato.http.response.headers': {}}

        _ = handler.create_channel_params({}, item, request_ctx, b'x=hello', None)

        self.assertEqual(request_ctx['zato.http.POST'], {'x': 'hello'})

# ################################################################################################################################

    def test_data_format_set_no_post_data_gives_empty_post(self) -> 'None':
        """ When data_format is truthy and no post_data, POST is empty dict.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.QS_OVER_PATH, data_format='json')
        request_ctx:'anydict' = {'QUERY_STRING': '', 'zato.http.response.headers': {}}

        _ = handler.create_channel_params({}, item, request_ctx, b'ignored', None)

        self.assertEqual(request_ctx['zato.http.POST'], {})

# ################################################################################################################################

    def test_sets_zato_http_get(self) -> 'None':
        """ request_ctx['zato.http.GET'] is set to the parsed query string.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.QS_OVER_PATH)
        request_ctx:'anydict' = {'QUERY_STRING': 'k=v', 'zato.http.response.headers': {}}

        _ = handler.create_channel_params({}, item, request_ctx, b'', None)

        self.assertEqual(request_ctx['zato.http.GET'], {'k': 'v'})

# ################################################################################################################################

    def test_path_over_qs_with_qs_and_path_params(self) -> 'None':
        """ PATH_OVER_QS: qs is base, path params are applied on top.
        """
        handler = self._make_handler()
        item = self._make_item(URL_PARAMS_PRIORITY.PATH_OVER_QS)
        request_ctx:'anydict' = {'QUERY_STRING': 'shared=qs_val&only_qs=q', 'zato.http.response.headers': {}}

        result = handler.create_channel_params({'shared': 'path_val', 'only_path': 'p'}, item, request_ctx, b'', None)

        self.assertEqual(result['shared'], 'path_val')
        self.assertEqual(result['only_qs'], 'q')
        self.assertEqual(result['only_path'], 'p')

# ################################################################################################################################
# ################################################################################################################################

class InvokeServiceSecDefTestCase(unittest.TestCase):
    """ Tests for _invoke_service sec_def branch and query params logic.
    """

# ################################################################################################################################

    def test_merge_params_with_sec_def_truthy(self) -> 'None':
        """ When sec_def is truthy, channel_params['sec_def'] must be set by request_handler.handle.
        """
        sec = _make_sec({'username': 'admin', 'sec_type': 'basic_auth'})
        ctx = _make_dispatcher(sec=sec)
        channel_item = _make_channel_item({'merge_url_params_req': True})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        _ = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {}, config_manager, {})

        ctx.mock_create_channel_params.assert_called_once()

# ################################################################################################################################

    def test_merge_params_false_no_create_channel_params(self) -> 'None':
        """ When merge_url_params_req is False, create_channel_params is not called.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'merge_url_params_req': False})
        meta = _make_meta()
        request_ctx = _make_request_ctx()
        config_manager = MagicMock()

        _ = ctx.dispatcher._invoke_service(
            _test_cid, meta, cast_('any_', '/test/path'), channel_item, request_ctx,
            b'payload', {}, config_manager, {})

        ctx.mock_create_channel_params.assert_not_called()

# ################################################################################################################################
# ################################################################################################################################

class CheckSecurityGroupsTestCase(unittest.TestCase):
    """ Tests for check_security_via_groups - both basic_auth and apikey precedence.
    """

# ################################################################################################################################

    @expected_records(channel_logger.name)
    def test_both_basic_auth_and_apikey_raises_bad_request(self) -> 'None':
        """ When both HTTP_AUTHORIZATION and apikey header are present, BadRequest is raised.
        """
        ctx = _make_dispatcher()
        ctx.dispatcher.url_data.basic_auth_get_by_id = MagicMock()
        ctx.dispatcher.url_data.apikey_get_by_id = MagicMock()

        request_ctx = _make_request_ctx({
            'HTTP_AUTHORIZATION': 'Basic dXNlcjpwYXNz',
            'HTTP_X_API_KEY': 'some-key',
        })

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_API_KEY'

        with self.assertRaises(BadRequest):
            ctx.dispatcher.check_security_via_groups(
                _test_cid, 'test.channel', groups_ctx, request_ctx)

# ################################################################################################################################

    def test_only_basic_auth_info_calls_check_basic_auth(self) -> 'None':
        """ When only HTTP_AUTHORIZATION is present, check_security_basic_auth is called.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_API_KEY'
        groups_ctx.check_security_basic_auth.return_value = 123
        ctx.dispatcher.url_data.basic_auth_get_by_id.return_value = {'name': 'test.basic-auth', 'username': 'u', 'sec_type': 'basic_auth'}

        request_ctx = _make_request_ctx({
            'HTTP_AUTHORIZATION': 'Basic dXNlcjpwYXNz',
        })

        with patch('zato.server.connection.http_soap.channel.extract_basic_auth', return_value=('user', 'pass')):
            with patch('zato.server.connection.http_soap.channel.enrich_with_sec_data') as mock_enrich:
                ctx.dispatcher.check_security_via_groups(
                    _test_cid, 'test.channel', groups_ctx, request_ctx)

        groups_ctx.check_security_basic_auth.assert_called_once_with(_test_cid, 'test.channel', 'user', 'pass')
        mock_enrich.assert_called_once()

# ################################################################################################################################

    @expected_records(channel_logger.name)
    def test_only_basic_auth_invalid_raises_forbidden(self) -> 'None':
        """ When basic_auth check fails (returns falsy), Forbidden is raised.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_API_KEY'
        groups_ctx.check_security_basic_auth.return_value = None

        request_ctx = _make_request_ctx({
            'HTTP_AUTHORIZATION': 'Basic dXNlcjpwYXNz',
        })

        with patch('zato.server.connection.http_soap.channel.extract_basic_auth', return_value=('user', 'pass')):
            with self.assertRaises(Forbidden):
                ctx.dispatcher.check_security_via_groups(
                    _test_cid, 'test.channel', groups_ctx, request_ctx)

# ################################################################################################################################

    def test_only_apikey_calls_check_apikey(self) -> 'None':
        """ When only apikey header is present, check_security_apikey is called.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_API_KEY'
        groups_ctx.check_security_apikey.return_value = 456
        ctx.dispatcher.url_data.apikey_get_by_id.return_value = {'name': 'test.apikey', 'api_key': 'k', 'sec_type': 'apikey'}

        request_ctx = _make_request_ctx({
            'HTTP_X_API_KEY': 'my-api-key',
        })

        with patch('zato.server.connection.http_soap.channel.enrich_with_sec_data') as mock_enrich:
            ctx.dispatcher.check_security_via_groups(
                _test_cid, 'test.channel', groups_ctx, request_ctx)

        groups_ctx.check_security_apikey.assert_called_once_with(_test_cid, 'test.channel', 'my-api-key')
        mock_enrich.assert_called_once()

# ################################################################################################################################

    @expected_records(channel_logger.name)
    def test_only_apikey_invalid_raises_forbidden(self) -> 'None':
        """ When apikey check fails (returns falsy), Forbidden is raised.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_API_KEY'
        groups_ctx.check_security_apikey.return_value = None

        request_ctx = _make_request_ctx({
            'HTTP_X_API_KEY': 'bad-key',
        })

        with self.assertRaises(Forbidden):
            ctx.dispatcher.check_security_via_groups(
                _test_cid, 'test.channel', groups_ctx, request_ctx)

# ################################################################################################################################

    @expected_records(channel_logger.name)
    def test_neither_auth_nor_apikey_raises_forbidden(self) -> 'None':
        """ When neither basic auth nor apikey is present, Forbidden is raised.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_API_KEY'
        request_ctx = _make_request_ctx()

        with self.assertRaises(Forbidden):
            ctx.dispatcher.check_security_via_groups(
                _test_cid, 'test.channel', groups_ctx, request_ctx)

# ################################################################################################################################
# ################################################################################################################################

class CheckSecurityGroupsCustomHeaderTestCase(unittest.TestCase):
    """ Tests for check_security_via_groups with a custom, per-channel API key header.
    """

# ################################################################################################################################

    def test_custom_header_calls_check_apikey(self) -> 'None':
        """ When the custom header configured for the channel is present, check_security_apikey is called with its value.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_CUSTOM_TOKEN'
        groups_ctx.check_security_apikey.return_value = 789
        ctx.dispatcher.url_data.apikey_get_by_id.return_value = {'name': 'test.apikey', 'api_key': 'k', 'sec_type': 'apikey'}

        request_ctx = _make_request_ctx({
            'HTTP_X_CUSTOM_TOKEN': 'my-api-key',
        })

        with patch('zato.server.connection.http_soap.channel.enrich_with_sec_data') as mock_enrich:
            ctx.dispatcher.check_security_via_groups(
                _test_cid, 'test.channel', groups_ctx, request_ctx)

        groups_ctx.check_security_apikey.assert_called_once_with(_test_cid, 'test.channel', 'my-api-key')
        mock_enrich.assert_called_once()

# ################################################################################################################################

    @expected_records(channel_logger.name)
    def test_default_header_ignored_when_custom_configured(self) -> 'None':
        """ When the channel is configured with a custom header, a key sent in the default X-API-Key header is ignored,
        which means neither Basic Auth nor API key is found and Forbidden is raised.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = 'HTTP_X_CUSTOM_TOKEN'

        request_ctx = _make_request_ctx({
            'HTTP_X_API_KEY': 'my-api-key',
        })

        with self.assertRaises(Forbidden):
            ctx.dispatcher.check_security_via_groups(
                _test_cid, 'test.channel', groups_ctx, request_ctx)

        groups_ctx.check_security_apikey.assert_not_called()

# ################################################################################################################################

    def test_no_apikey_header_configured_basic_auth_still_works(self) -> 'None':
        """ When the ctx has no API key header configured at all (None), Basic Auth via groups still works.
        """
        ctx = _make_dispatcher()

        groups_ctx = MagicMock()
        groups_ctx.apikey_header = None
        groups_ctx.check_security_basic_auth.return_value = 123
        ctx.dispatcher.url_data.basic_auth_get_by_id.return_value = {'name': 'test.basic-auth', 'username': 'u', 'sec_type': 'basic_auth'}

        request_ctx = _make_request_ctx({
            'HTTP_AUTHORIZATION': 'Basic dXNlcjpwYXNz',
        })

        with patch('zato.server.connection.http_soap.channel.extract_basic_auth', return_value=('user', 'pass')):
            with patch('zato.server.connection.http_soap.channel.enrich_with_sec_data') as mock_enrich:
                ctx.dispatcher.check_security_via_groups(
                    _test_cid, 'test.channel', groups_ctx, request_ctx)

        groups_ctx.check_security_basic_auth.assert_called_once_with(_test_cid, 'test.channel', 'user', 'pass')
        mock_enrich.assert_called_once()

# ################################################################################################################################
# ################################################################################################################################

class MatchURLTestCase(unittest.TestCase):
    """ Tests for _match_url.
    """

# ################################################################################################################################

    def test_channel_item_none_sets_channel_name_to_none_string(self) -> 'None':
        """ When channel_item is falsy, channel_name is set to '(None)'.
        """
        ctx = _make_dispatcher()
        ctx.mock_url_data.match.return_value = (None, None)
        request_ctx = _make_request_ctx()

        result = ctx.dispatcher._match_url(_make_meta(), request_ctx)

        self.assertEqual(result.channel_name, '(None)')

# ################################################################################################################################

    def test_channel_item_truthy_uses_name(self) -> 'None':
        """ When channel_item is truthy, channel_name comes from channel_item['name'].
        """
        channel_item = _make_channel_item({'name': 'my.channel'})
        ctx = _make_dispatcher(channel_item=channel_item)
        request_ctx = _make_request_ctx()

        result = ctx.dispatcher._match_url(_make_meta(), request_ctx)

        self.assertEqual(result.channel_name, 'my.channel')

# ################################################################################################################################

    def test_reads_wsgi_input(self) -> 'None':
        """ The payload is read from zato.http.raw_request.
        """
        ctx = _make_dispatcher()
        request_ctx = _make_request_ctx({'zato.http.raw_request': b'request-body'})

        result = ctx.dispatcher._match_url(_make_meta(), request_ctx)

        self.assertEqual(result.payload, b'request-body')

# ################################################################################################################################

    def test_sets_zato_channel_item(self) -> 'None':
        """ request_ctx['zato.channel_item'] is set to the matched channel_item.
        """
        channel_item = _make_channel_item()
        ctx = _make_dispatcher(channel_item=channel_item)
        request_ctx = _make_request_ctx()

        _ = ctx.dispatcher._match_url(_make_meta(), request_ctx)

        self.assertIs(request_ctx['zato.channel_item'], channel_item)

# ################################################################################################################################

    def test_sets_zato_http_raw_request(self) -> 'None':
        """ request_ctx['zato.http.raw_request'] is set to the raw payload.
        """
        ctx = _make_dispatcher()
        request_ctx = _make_request_ctx({'zato.http.raw_request': b'the-body'})

        _ = ctx.dispatcher._match_url(_make_meta(), request_ctx)

        self.assertEqual(request_ctx['zato.http.raw_request'], b'the-body')

# ################################################################################################################################
# ################################################################################################################################

class LogIncomingRequestTestCase(unittest.TestCase):
    """ Tests for _log_incoming_request.
    """

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_path_in_ignore_list_no_log(self, mock_logger:'MagicMock') -> 'None':
        """ When path_info is in rest_log_ignore, nothing is logged.
        """
        ctx = _make_dispatcher()
        ctx.dispatcher.server.rest_log_ignore = {'/health'}
        channel_item = _make_channel_item()
        meta = _make_meta(path_info='/health')

        ctx.dispatcher._log_incoming_request(
            _test_cid, meta, channel_item, 'test.channel', b'payload', 'agent', '1.2.3.4')

        mock_logger.info.assert_not_called()

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_path_not_in_ignore_list_logs(self, mock_logger:'MagicMock') -> 'None':
        """ When path_info is not in rest_log_ignore, info is logged.
        """
        ctx = _make_dispatcher()
        ctx.dispatcher.server.rest_log_ignore = set()
        channel_item = _make_channel_item()
        meta = _make_meta(path_info='/api/test')

        ctx.dispatcher._log_incoming_request(
            _test_cid, meta, channel_item, 'test.channel', b'payload', 'agent', '1.2.3.4')

        mock_logger.info.assert_called_once()

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_payload_len_is_logged(self, mock_logger:'MagicMock') -> 'None':
        """ The logged len reflects the raw payload length.
        """
        ctx = _make_dispatcher()
        ctx.dispatcher.server.rest_log_ignore = set()
        channel_item = _make_channel_item()
        meta = _make_meta(path_info='/api/plain')
        payload = b'y' * 50

        ctx.dispatcher._log_incoming_request(
            _test_cid, meta, channel_item, 'test.channel', payload, 'agent', '1.2.3.4')

        call_args = mock_logger.info.call_args[0][0]
        self.assertIn('len=50', call_args)

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_channel_item_falsy_logs_no_channel(self, mock_logger:'MagicMock') -> 'None':
        """ When channel_item is falsy, service_name is '<no-channel>'.
        """
        ctx = _make_dispatcher()
        ctx.dispatcher.server.rest_log_ignore = set()
        meta = _make_meta(path_info='/api/test')

        ctx.dispatcher._log_incoming_request(
            _test_cid, meta, None, 'none-channel', b'', 'agent', '1.2.3.4')  # type: ignore

        call_args = mock_logger.info.call_args[0][0]
        self.assertIn('<no-channel>', call_args)

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_nonprintable_characters_are_escaped(self, mock_logger:'MagicMock') -> 'None':
        """ Non-printable characters in the URI, user agent and remote address are logged as escape sequences.
        """
        ctx = _make_dispatcher()
        ctx.dispatcher.server.rest_log_ignore = set()
        channel_item = _make_channel_item()
        meta = _make_meta(path_info='/api/test', raw_uri='/api/test\x9e\x0e\x1b[2J')

        ctx.dispatcher._log_incoming_request(
            _test_cid, meta, channel_item, 'test.channel', b'', 'TestAgent/1.0\n', '1.2.3.4\x07')

        call_args = mock_logger.info.call_args[0][0]

        self.assertTrue(call_args.isprintable())
        self.assertIn('/api/test\\x9e\\x0e\\x1b[2J', call_args)
        self.assertIn('agent=TestAgent/1.0\\n;', call_args)
        self.assertIn('remote-addr=1.2.3.4\\x07:', call_args)

# ################################################################################################################################
# ################################################################################################################################

class ExtractPostDataMutantKillTestCase(unittest.TestCase):
    """ Additional tests to kill _extract_post_data surviving mutants.
    """

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.util_get_form_data')
    def test_form_data_exact_content_type_match(self, mock_get_form_data:'MagicMock') -> 'None':
        """ Tests that 'application/x-www-form-urlencoded' specifically triggers form data extraction.
        """
        mock_get_form_data.return_value = {'field': 'val'}
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': IO.FORMAT.FORM_DATA})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'application/x-www-form-urlencoded'})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {'field': 'val'})
        mock_get_form_data.assert_called_once_with(request_ctx)

# ################################################################################################################################

    def test_non_form_data_format_lower_does_not_extract(self) -> 'None':
        """ When data_format sorts lower than FORM_DATA ('csv' < 'form'), form data is not extracted.
        Kills the <= mutant.
        """
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': 'csv'})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'application/x-www-form-urlencoded'})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {})

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.util_get_form_data')
    def test_non_form_data_format_higher_does_not_extract(self, mock_get_form_data:'MagicMock') -> 'None':
        """ When data_format sorts higher than FORM_DATA ('json' > 'form') with matching content type,
        form data is still NOT extracted. Kills the >= mutant.
        """
        mock_get_form_data.return_value = {'should_not': 'be_called'}
        ctx = _make_dispatcher()
        channel_item = _make_channel_item({'data_format': DATA_FORMAT.JSON})
        request_ctx = _make_request_ctx({'CONTENT_TYPE': 'application/x-www-form-urlencoded'})

        result = ctx.dispatcher._extract_post_data(channel_item, request_ctx)

        self.assertEqual(result, {})
        mock_get_form_data.assert_not_called()

# ################################################################################################################################
# ################################################################################################################################

class CheckSecurityNoDumpsTestCase(unittest.TestCase):
    """ Tests that authentication leaves no request details in the log.
    """

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_no_payload_or_environ_logged(self, mock_logger:'MagicMock') -> 'None':
        """ Neither the payload nor the WSGI environment is logged during authentication.
        """
        sec = _make_sec('basic_auth')
        ctx = _make_dispatcher(sec=sec)
        channel_item = _make_channel_item()
        meta = _make_meta()
        request_ctx = _make_request_ctx({'HTTP_AUTHORIZATION': 'Basic secret-material'})
        config_manager = MagicMock()

        ctx.dispatcher._check_security(
            _test_cid, meta, channel_item, request_ctx, b'payload', {}, config_manager)

        logged = [str(item) for item in mock_logger.info.call_args_list]

        self.assertFalse(any('secret-material' in item for item in logged))
        self.assertFalse(any('payload' in item for item in logged))

# ################################################################################################################################
# ################################################################################################################################

class HandleDispatchErrorTestCase(unittest.TestCase):
    """ Tests for _handle_dispatch_error - 100% line coverage.
    """

# ################################################################################################################################

    def _call(self, e:'Exception', channel_item:'anydict | None'=None, request_ctx:'anydict | None'=None) -> 'tuple':
        """ Helper that calls _handle_dispatch_error and returns (result, request_ctx).
        """
        ctx = _make_dispatcher()
        if channel_item is None:
            channel_item = _make_channel_item()
        if request_ctx is None:
            request_ctx = _make_request_ctx()
        result = ctx.dispatcher._handle_dispatch_error(_test_cid, e, channel_item, request_ctx)
        return result, request_ctx

# ################################################################################################################################

    def test_unauthorized_sets_401_status(self) -> 'None':
        _, env = self._call(Unauthorized(_test_cid, 'No auth', 'Basic realm="test"'))

        self.assertIn('401', env['zato.http.response.status'])

# ################################################################################################################################

    def test_unauthorized_with_challenge_sets_www_authenticate(self) -> 'None':
        _, env = self._call(Unauthorized(_test_cid, 'No auth', 'Basic realm="test"'))

        self.assertEqual(env['zato.http.response.headers']['WWW-Authenticate'], 'Basic realm="test"')

# ################################################################################################################################

    def test_unauthorized_without_challenge_no_www_authenticate(self) -> 'None':
        _, env = self._call(Unauthorized(_test_cid, 'No auth', ''))

        self.assertNotIn('WWW-Authenticate', env['zato.http.response.headers'])

# ################################################################################################################################

    def test_bad_request_admin_channel_returns_msg(self) -> 'None':
        channel_item = _make_channel_item({'name': MISC.DefaultAdminInvokeChannel})
        result, env = self._call(BadRequest(_test_cid, 'Admin details'), channel_item=channel_item)

        self.assertIn('Admin details', result)
        self.assertIn('400', env['zato.http.response.status'])

# ################################################################################################################################

    def test_bad_request_non_admin_needs_msg_true(self) -> 'None':
        exc = BadRequest(_test_cid, 'Visible msg')
        exc.needs_msg = True
        result, _ = self._call(exc)

        self.assertIn('Visible msg', result)

# ################################################################################################################################

    def test_bad_request_non_admin_needs_msg_false(self) -> 'None':
        exc = BadRequest(_test_cid, 'Secret msg')
        exc.needs_msg = False
        result, _ = self._call(exc)

        self.assertIn('Bad request', result)
        self.assertNotIn('Secret msg', result)

# ################################################################################################################################

    def test_not_found_sets_404_status(self) -> 'None':
        _, env = self._call(NotFound(_test_cid, 'Gone'))

        self.assertIn('404', env['zato.http.response.status'])

# ################################################################################################################################

    def test_method_not_allowed_sets_405_status(self) -> 'None':
        _, env = self._call(MethodNotAllowed(_test_cid, 'No PUT'))

        self.assertIn('405', env['zato.http.response.status'])

# ################################################################################################################################

    def test_forbidden_sets_403_status(self) -> 'None':
        _, env = self._call(Forbidden(_test_cid, 'Denied'))

        self.assertIn('403', env['zato.http.response.status'])

# ################################################################################################################################

    def test_too_many_requests_sets_429_status(self) -> 'None':
        _, env = self._call(TooManyRequests(_test_cid, 'Slow down'))

        self.assertIn('429', env['zato.http.response.status'])

# ################################################################################################################################

    def test_backend_invocation_error_sets_400_status(self) -> 'None':
        _, env = self._call(BackendInvocationError(_test_cid, 'Backend fail'))

        self.assertIn('400', env['zato.http.response.status'])

# ################################################################################################################################

    def test_generic_exception_admin_channel_sets_x_zato_message(self) -> 'None':
        channel_item = _make_channel_item({'name': MISC.DefaultAdminInvokeChannel})
        result, env = self._call(RuntimeError('Test error message'), channel_item=channel_item)

        self.assertIn('X-Zato-Message', env['zato.http.response.headers'])
        self.assertIn('500', env['zato.http.response.status'])

        # The response contains the error and the CID - the traceback goes to the server log only.
        self.assertIn('RuntimeError: Test error message', result)
        self.assertIn(f'CID: {_test_cid}', result)
        self.assertNotIn('Traceback', result)

# ################################################################################################################################

    def test_generic_exception_non_admin_return_tracebacks_true(self) -> 'None':
        ctx = _make_dispatcher()
        ctx.dispatcher.return_tracebacks = True
        channel_item = _make_channel_item({'transport': 'unknown', 'data_format': 'unknown'})
        request_ctx = _make_request_ctx()

        result = ctx.dispatcher._handle_dispatch_error(_test_cid, RuntimeError('details'), channel_item, request_ctx)

        self.assertEqual(result, 'details')

# ################################################################################################################################

    def test_generic_exception_non_admin_return_tracebacks_false(self) -> 'None':
        ctx = _make_dispatcher()
        ctx.dispatcher.return_tracebacks = False
        ctx.dispatcher.default_error_message = 'Oops'
        channel_item = _make_channel_item({'transport': 'unknown', 'data_format': 'unknown'})
        request_ctx = _make_request_ctx()

        result = ctx.dispatcher._handle_dispatch_error(_test_cid, RuntimeError('secret'), channel_item, request_ctx)

        self.assertEqual(result, 'Oops')

# ################################################################################################################################

    def test_json_data_format_sets_json_content_type(self) -> 'None':
        channel_item = _make_channel_item({'data_format': DATA_FORMAT.JSON})
        _, env = self._call(RuntimeError('err'), channel_item=channel_item)

        self.assertEqual(env['zato.http.response.headers']['Content-Type'], CONTENT_TYPE['JSON'])

# ################################################################################################################################

    def test_non_json_data_format_no_json_content_type(self) -> 'None':
        channel_item = _make_channel_item({'data_format': 'xml'})
        _, env = self._call(RuntimeError('err'), channel_item=channel_item)

        self.assertNotEqual(env['zato.http.response.headers'].get('Content-Type'), CONTENT_TYPE['JSON'])

# ################################################################################################################################

    def test_service_missing_exception_no_traceback_logged(self) -> 'None':
        with patch('zato.server.connection.http_soap.channel.logger') as mock_logger:
            mock_logger.isEnabledFor.return_value = False
            _ = self._call(ServiceMissingException(_test_cid, 'Not deployed'))

            info_calls = [str(c) for c in mock_logger.info.call_args_list]
            traceback_logged = any('Caught an exception' in c for c in info_calls)
            self.assertFalse(traceback_logged)

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_non_service_missing_logs_traceback(self, mock_logger:'MagicMock') -> 'None':
        mock_logger.isEnabledFor.return_value = False
        _ = self._call(RuntimeError('Crash'))

        info_calls = [str(c) for c in mock_logger.info.call_args_list]
        traceback_logged = any('Caught an exception' in c for c in info_calls)
        self.assertTrue(traceback_logged)

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.stack_format')
    @patch('zato.server.connection.http_soap.channel.logger')
    def test_stack_format_called_when_available(self, mock_logger:'MagicMock', mock_stack_format:'MagicMock') -> 'None':
        mock_logger.isEnabledFor.return_value = False
        mock_stack_format.return_value = 'formatted'
        _ = self._call(RuntimeError('Err'))

        mock_stack_format.assert_called_once()

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_trace1_enabled_logs_no_wrapper_message(self, mock_logger:'MagicMock') -> 'None':
        mock_logger.isEnabledFor.return_value = True
        channel_item = _make_channel_item({'transport': 'unknown', 'data_format': 'unknown'})
        _ = self._call(RuntimeError('err'), channel_item=channel_item)

        mock_logger.log.assert_called()

# ################################################################################################################################

    @patch('zato.server.connection.http_soap.channel.logger')
    def test_trace1_disabled_no_log(self, mock_logger:'MagicMock') -> 'None':
        mock_logger.isEnabledFor.return_value = False
        channel_item = _make_channel_item({'transport': 'unknown', 'data_format': 'unknown'})
        _ = self._call(RuntimeError('err'), channel_item=channel_item)

        mock_logger.log.assert_not_called()

# ################################################################################################################################

    def test_error_wrapper_applied_for_json(self) -> 'None':
        channel_item = _make_channel_item({'data_format': DATA_FORMAT.JSON, 'transport': 'plain_http'})
        result, _ = self._call(RuntimeError('err'), channel_item=channel_item)

        self.assertIsNotNone(result)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    _ = unittest.main()
