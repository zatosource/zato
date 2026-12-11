# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The words of a payload that the free-text search indexes, stored in PostgreSQL for payloads whose distinct words
# take more than the text search vector of PostgreSQL can have, with the words up to the limit found by the search
# and the words after it not found.

# stdlib
from hashlib import blake2b
from json import dumps

# pytest
import pytest

# SQLAlchemy
from sqlalchemy import func, literal_column, select

# Zato
from support import Server_Name
from zato.common.audit_log.api import AuditEvent, AuditLog, AuditOutcome, AuditSource
from zato.common.audit_log.common import event_payload_table
from zato.common.audit_log.search import search_events
from zato.common.db_env.database import get_database_engine
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import anydict, anylist, intlist, strlist

    anydict = anydict
    anylist = anylist
    intlist = intlist
    strlist = strlist

# ################################################################################################################################
# ################################################################################################################################

# The most bytes that the words of one payload take in the text search vector of PostgreSQL
Max_Indexed_Bytes = 512 * 1024

# The bytes of the header of a text search vector and of the entry of each of its lexemes
_vector_header_bytes = 8
_vector_entry_bytes  = 4

# The outgoing connection the responses of the tests are received from
_object_name = 'audit.test.search-text-limit'

# The letters that the distinct words of the tests are spelled with, and how many letters follow the prefix of each
_letters = 'abcdefghijklmnopqrstuvwxyz'
_word_suffix_letters = 7

# How many rows the response of a remote system has in the test of many distinct words
_response_row_count = 30_000

# How many words of the form that PostgreSQL splits into several lexemes the payload of their test has
_split_word_count = 200_000

# How many words of eleven bytes fill the limit exactly, each taking sixteen bytes of the text search vector
_fitting_word_count = Max_Indexed_Bytes // 16

# How many times the repeated payload repeats its line, making it over 16 MB
_repeated_line_count = 400_000

# How many events the page of a search may return
_search_page_size = 100

# ################################################################################################################################
# ################################################################################################################################

def _letter_code(index:'int') -> 'str':
    """ Returns a code of letters only, of a fixed length, unique for each index.
    """
    letters:'strlist' = []
    remainder = index

    for _ in range(_word_suffix_letters):
        letter_index = remainder % len(_letters)
        remainder //= len(_letters)
        letters.append(_letters[letter_index])

    letters.reverse()

    out = ''.join(letters)
    return out

# ################################################################################################################################

def _fitting_words(prefix:'str') -> 'strlist':
    """ Returns the words of eleven bytes each, with the given prefix, that fill the limit exactly.
    """
    out:'strlist' = []

    for index in range(_fitting_word_count):
        code = _letter_code(index)
        out.append(f'{prefix}{code}')

    return out

# ################################################################################################################################

def _response_body(row_count:'int') -> 'str':
    """ Returns a JSON response of a remote system with a version history - each row with an account code of letters,
    an ETag, a GUID and a time of its own.
    """
    rows:'anylist' = []

    for index in range(row_count):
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

# The response of many distinct words, built once, before the tests whose event loop is monitored
_response_of_distinct_words = _response_body(_response_row_count)

# ################################################################################################################################

def _insert_response(data:'str') -> 'int':
    """ Writes the event of one response of the outgoing connection with the given payload and returns its id.
    """
    audit_log = AuditLog(Server_Name)

    event_id = audit_log.insert(AuditSource.REST_Outgoing, AuditEvent.Response_Received, _object_name,
        cid='cid-search-text-limit', outcome=AuditOutcome.OK, status='200 OK', data=data)

    out = cast_('int', event_id)
    return out

# ################################################################################################################################

def _search(query:'str') -> 'intlist':
    """ Returns the ids of the events of the outgoing connection that the free-text search finds for a query.
    """
    engine = get_database_engine()
    found = search_events(engine, source=AuditSource.REST_Outgoing, query=query, page_size=_search_page_size)

    out:'intlist' = []

    for row in found:
        out.append(row['id'])

    return out

# ################################################################################################################################

def _stored_payload(data:'str') -> 'anydict':
    """ Returns the stored payload, its search text and the size of the text search vector of PostgreSQL over
    the search text - the count of its lexemes and the bytes of their text and positions.
    """
    engine = get_database_engine()

    vector = func.to_tsvector(literal_column("'simple'"), event_payload_table.c.search_text)

    query = select(
        event_payload_table.c.data,
        event_payload_table.c.search_text,
        func.length(vector).label('lexeme_count'),
        func.pg_column_size(vector).label('vector_bytes'),
    )
    query = query.where(event_payload_table.c.data == data)

    with engine.connect() as connection:
        row = connection.execute(query).one()

    out = dict(row._mapping)

    entry_bytes = out['lexeme_count'] * _vector_entry_bytes
    out['indexed_bytes'] = out['vector_bytes'] - _vector_header_bytes - entry_bytes

    return out

# ################################################################################################################################
# ################################################################################################################################

def test_response_of_many_distinct_words(audit_backend:'str') -> 'None':
    """ A response of 30,000 rows, each with an ETag, a GUID and a time of its own, is stored in full, and the search
    finds the account of its first row but not that of its last row, which is past the limit.
    """
    data = _response_of_distinct_words
    event_id = _insert_response(data)

    stored = _stored_payload(data)

    # Payloads of this size are compared as flags, because pytest compares unequal strings character by character
    is_stored_in_full = stored['data'] == data

    assert len(data) > 5_000_000
    assert is_stored_in_full
    assert stored['indexed_bytes'] <= Max_Indexed_Bytes

    first_account = _letter_code(0)
    last_account = _letter_code(_response_row_count - 1)

    assert _search(f'acct{first_account}') == [event_id]
    assert _search(f'acct{last_account}') == []

# ################################################################################################################################

def test_words_that_split_into_several_lexemes(audit_backend:'str') -> 'None':
    """ Words that PostgreSQL splits into several lexemes each are counted with every lexeme,
    so their text search vector stays within the limit.
    """
    words:'strlist' = []

    for index in range(_split_word_count):
        words.append(f'{index}.5ж{index}.5ж')

    data = ' '.join(words)
    event_id = _insert_response(data)

    stored = _stored_payload(data)
    indexed_words = stored['search_text'].split(' ')

    assert stored['indexed_bytes'] <= Max_Indexed_Bytes
    assert stored['lexeme_count'] > len(indexed_words)
    assert len(indexed_words) < _split_word_count

    assert _search('100.5ж100.5ж') == [event_id]

# ################################################################################################################################

@pytest.mark.parametrize('prefix', ['word', 'жж'])
def test_words_that_fit_exactly(audit_backend:'str', prefix:'str') -> 'None':
    """ Words that fill the limit to the byte are all indexed, ASCII ones and those with characters of two bytes alike.
    """
    words = _fitting_words(prefix)

    data = ' '.join(words)
    event_id = _insert_response(data)

    stored = _stored_payload(data)
    indexed_words = stored['search_text'].split(' ')

    assert len(words[0].encode('utf8')) == 11
    assert len(indexed_words) == _fitting_word_count
    assert indexed_words[-1] == words[-1]
    assert stored['indexed_bytes'] == Max_Indexed_Bytes

    assert _search(words[0]) == [event_id]
    assert _search(words[-1]) == [event_id]

# ################################################################################################################################

def test_word_past_the_limit(audit_backend:'str') -> 'None':
    """ The first word that does not fit and every new word after it are left out, while the words
    that fit are indexed.
    """
    words = _fitting_words('word')
    over_word = 'over' + _letter_code(0)

    data = ' '.join(words) + f' {over_word} fit'
    event_id = _insert_response(data)

    stored = _stored_payload(data)
    indexed_words = stored['search_text'].split(' ')

    assert len(indexed_words) == _fitting_word_count
    assert indexed_words[-1] == words[-1]
    assert stored['indexed_bytes'] == Max_Indexed_Bytes

    assert _search(words[-1]) == [event_id]
    assert _search(over_word) == []
    assert _search('fit') == []

# ################################################################################################################################

def test_repeated_words_of_a_large_payload(audit_backend:'str') -> 'None':
    """ A payload of over 16 MB that repeats its words is indexed in full, up to its last word.
    """
    data = 'Invoice line for Maria Johnson 42.50 USD\n' * _repeated_line_count
    data += 'Closing remark of Jane Doe'

    event_id = _insert_response(data)

    stored = _stored_payload(data)

    assert len(data) > 16_000_000
    assert stored['search_text'] == 'invoice line for maria johnson 42.50 usd closing remark jane doe'

    assert _search('remark') == [event_id]

# ################################################################################################################################

def test_batch_with_a_payload_past_the_limit(audit_backend:'str') -> 'None':
    """ A batch that commits a payload past the limit together with other events stores all of them,
    and each is found by the words of its own payload.
    """
    audit_log = AuditLog(Server_Name)

    payloads = [
        'Order of John Smith for Springfield',
        _response_of_distinct_words,
        'Refund of Anna Miller for Shelbyville',
    ]

    batch:'anylist' = []

    for index, data in enumerate(payloads):
        pending = audit_log.new_pending_event(AuditSource.REST_Outgoing, AuditEvent.Response_Received, _object_name,
            cid=f'cid-search-text-batch-{index}', outcome=AuditOutcome.OK, status='200 OK', data=data)
        batch.append(pending)

    audit_log.write_pending(batch)

    first, large, last = batch

    assert _search('springfield') == [first.event_id]
    assert _search('shelbyville') == [last.event_id]
    assert _search('acct' + _letter_code(0)) == [large.event_id]

# ################################################################################################################################
# ################################################################################################################################
