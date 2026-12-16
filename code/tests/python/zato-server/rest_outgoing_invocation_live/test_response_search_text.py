# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Responses whose distinct words take more than the text search vector of PostgreSQL can have, received by
# an outgoing REST connection of a running server - the call returns the response, the audit log stores it in full,
# and the free-text search finds the words of its beginning.

# stdlib
from hashlib import blake2b
from http.client import OK
from json import dumps, loads

# SQLAlchemy
from sqlalchemy import select

# Zato
from zato.common.audit_log.api import AuditEvent, AuditSource
from zato.common.audit_log.common import event_payload_table
from zato.common.audit_log.search import search_events

# Test support
from http_endpoint.endpoint import EndpointResponse
from live_config import Basic_Outconn_Name, Invoke_Service_Name
from live_environment.audit import events, new_database_engine

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, anydict, anylist, intlist, strlist, strstrdict
    from http_endpoint.endpoint import TestEndpoint
    from live_config import InvokeClient

# ################################################################################################################################
# ################################################################################################################################

# The letters that the account codes of the rows are spelled with, and how many letters each code has
_letters = 'abcdefghijklmnopqrstuvwxyz'
_code_letters = 7

# How many rows the response with a version history has
_response_row_count = 30_000

# How many words of the form that PostgreSQL splits into several lexemes the other response has
_split_word_count = 200_000

# How many events the page of a search may return
_search_page_size = 100

# The headers of the JSON responses of the endpoint
_json_headers = [('Content-Type', 'application/json; charset=utf-8')]

# ################################################################################################################################
# ################################################################################################################################

def _letter_code(index:'int') -> 'str':
    """ Returns a code of letters only, of a fixed length, unique for each index.
    """
    letters:'strlist' = []
    remainder = index

    for _ in range(_code_letters):
        letter_index = remainder % len(_letters)
        remainder //= len(_letters)
        letters.append(_letters[letter_index])

    letters.reverse()

    out = ''.join(letters)
    return out

# ################################################################################################################################

def _history_body() -> 'str':
    """ Returns the JSON response of a remote system with a version history - each row with an account code of letters,
    an ETag, a GUID and a time of its own.
    """
    rows:'anylist' = []

    for index in range(_response_row_count):
        digest = blake2b(str(index).encode('utf8'), digest_size=16).hexdigest()
        guid = f'{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:]}'

        minute, second = divmod(index % 3600, 60)
        hour = index // 3600

        account = _letter_code(index)

        row = {
            'account': f'acct{account}',
            'etag': f'W/"{digest}"',
            'guid': guid,
            'modified': f'2026-12-10T{hour:02d}:{minute:02d}:{second:02d}.{index % 1000:03d}Z',
            'customer': 'Maria Johnson',
        }
        rows.append(row)

    out = dumps({'value': rows})
    return out

# ################################################################################################################################

def _split_words_body() -> 'str':
    """ Returns a JSON response whose words PostgreSQL splits into several lexemes each.
    """
    words:'strlist' = []

    for index in range(_split_word_count):
        words.append(f'{index}.5ж{index}.5ж')

    out = dumps({'value': words}, ensure_ascii=False)
    return out

# ################################################################################################################################

def _invoke_get(invoke_client:'InvokeClient', customer_id:'int') -> 'anydict':
    """ Invokes a GET of the Basic Auth connection through the deployed service and returns what the service reported.
    """
    payload = {
        'conn_name': Basic_Outconn_Name,
        'method': 'get',
        'data': None,
        'params': {'customer_id': customer_id},
    }

    out = invoke_client.invoke(Invoke_Service_Name, payload)
    return out

# ################################################################################################################################

def _response_event(database_env:'strstrdict', cid:'str') -> 'anydict':
    """ Returns the only event of a received response that the server wrote under the given correlation ID.
    """
    response_events = events(database_env, event_type=AuditEvent.Response_Received, cid=cid)

    out, = response_events
    return out

# ################################################################################################################################

def _stored_payload(database_env:'strstrdict', payload_id:'int') -> 'str':
    """ Returns the stored payload of an event.
    """
    engine = new_database_engine(database_env)

    query = select(event_payload_table.c.data)
    query = query.where(event_payload_table.c.id == payload_id)

    with engine.connect() as connection:
        out = connection.execute(query).scalar_one()

    engine.dispose()

    return out

# ################################################################################################################################

def _search(database_env:'strstrdict', query:'str') -> 'intlist':
    """ Returns the ids of the events of the Basic Auth connection that the free-text search finds for a query.
    """
    engine = new_database_engine(database_env)

    found = search_events(engine, source=AuditSource.REST_Outgoing, object_name=Basic_Outconn_Name, query=query,
        page_size=_search_page_size)

    engine.dispose()

    out:'intlist' = []

    for row in found:
        out.append(row['id'])

    return out

# ################################################################################################################################
# ################################################################################################################################

def test_response_of_many_distinct_words(endpoint:'TestEndpoint', invoke_client:'InvokeClient', zato_server:'any_') -> 'None':
    """ A response of 30,000 rows, each with an ETag, a GUID and a time of its own, reaches the service, the audit log
    stores it in full, and the search finds the account of its first row but not that of its last row.
    """
    database_env = zato_server['database_env']

    path = '/live/basic/customers/700'
    body = _history_body()

    endpoint.set_response(path, EndpointResponse(body=body, headers=_json_headers))

    result = _invoke_get(invoke_client, 700)

    # Payloads of this size are compared as flags, because pytest compares unequal strings character by character
    is_text_returned = result['text'] == body

    assert result['error'] == ''
    assert result['status_code'] == OK
    assert is_text_returned

    event = _response_event(database_env, result['cid'])
    stored = _stored_payload(database_env, event['payload_id'])

    is_stored_in_full = stored == body
    assert is_stored_in_full

    first_account = 'acct' + _letter_code(0)
    last_account = 'acct' + _letter_code(_response_row_count - 1)

    assert _search(database_env, first_account) == [event['id']]
    assert _search(database_env, last_account) == []

# ################################################################################################################################

def test_words_that_split_into_several_lexemes(
    endpoint:'TestEndpoint',
    invoke_client:'InvokeClient',
    zato_server:'any_',
    ) -> 'None':
    """ A response of words that PostgreSQL splits into several lexemes each reaches the service, and the audit log
    stores it and finds it by a word of its beginning.
    """
    database_env = zato_server['database_env']

    path = '/live/basic/customers/701'
    body = _split_words_body()

    endpoint.set_response(path, EndpointResponse(body=body, headers=_json_headers))

    result = _invoke_get(invoke_client, 701)

    is_data_returned = result['data'] == loads(body)

    assert result['error'] == ''
    assert result['status_code'] == OK
    assert is_data_returned

    event = _response_event(database_env, result['cid'])

    assert _search(database_env, '100.5ж100.5ж') == [event['id']]

# ################################################################################################################################
# ################################################################################################################################
