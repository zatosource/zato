# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.webapp.server import WSGIRequestHandler

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import anydict, callable_, strstrdict

# ################################################################################################################################
# ################################################################################################################################

class ServerCtx:

    # The address that the handler reports in the environ
    Server_Name = '127.0.0.1'
    Server_Port = 8183

    # The Server header that the handler adds when the application does not set one
    Server_Software = 'Zato-Test'

    # The peer of each request
    Remote_Addr = '127.0.0.1'
    Remote_Port = 51234

    Server_Protocol = 'HTTP/1.1'
    Query_Separator = '?'

# ################################################################################################################################
# ################################################################################################################################

def make_request(method:'str', raw_uri:'str', body:'bytes', headers:'strstrdict') -> 'anydict':
    """ Builds a request dictionary in the form that the HTTP server of zato_server_core produces.
    """
    # The server splits the request target at the first question mark without decoding either part ..
    if ServerCtx.Query_Separator in raw_uri:
        path_info, query_string = raw_uri.split(ServerCtx.Query_Separator, 1)
    else:
        path_info = raw_uri
        query_string = ''

    out:'anydict' = {
        'REQUEST_METHOD': method,
        'PATH_INFO': path_info,
        'QUERY_STRING': query_string,
        'RAW_URI': raw_uri,
        'SERVER_PROTOCOL': ServerCtx.Server_Protocol,
        'SERVER_SOFTWARE': ServerCtx.Server_Software,
        'REMOTE_ADDR': ServerCtx.Remote_Addr,
        'REMOTE_PORT': ServerCtx.Remote_Port,
    }

    # .. adds the headers under their CGI names ..
    out.update(headers)

    # .. and passes the body as bytes.
    out['zato.http.raw_request'] = body

    return out

# ################################################################################################################################

def make_handler(application:'callable_') -> 'WSGIRequestHandler':
    """ Builds a request handler for a WSGI application, without an access log.
    """
    out = WSGIRequestHandler(
        application,
        ServerCtx.Server_Name,
        ServerCtx.Server_Port,
        ServerCtx.Server_Software,
        None,
    )
    return out

# ################################################################################################################################
# ################################################################################################################################
