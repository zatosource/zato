# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os

# A place for storing all the defaults values.

web_admin_host = '0.0.0.0'
web_admin_port = 8182

http_plain_server_port = 17010

# The default upper bound on the size of a single incoming message, in megabytes, and the variable that changes it
max_msg_size_mb      = 8
env_max_msg_size_mb  = 'Zato_TCP_Max_Msg_Size'

def get_max_msg_size() -> 'int':
    """ Returns the upper bound on the size of a single incoming message, in bytes.
    """
    if value := os.environ.get(env_max_msg_size_mb):
        size_mb = int(value)
    else:
        size_mb = max_msg_size_mb

    out = size_mb * 1024 * 1024
    return out

default_env_base_dir    = os.path.expanduser('~/env/qs-1')
default_server_base_dir = os.path.join(default_env_base_dir, 'server1')

# Fields whose values must be masked in logs and query strings
secret_fields_exact = {'auth_data', 'auth_token', 'password', 'secret', 'secret_key', 'tls_pem_passphrase', 'token', 'api_key',
    'apiKey', 'xApiKey'}
secret_fields_prefix:'set[str]' = set()
secret_fields_suffix:'set[str]' = set()
