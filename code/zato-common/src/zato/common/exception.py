# -*- coding: utf-8 -*-

"""
Copyright (C) 2022, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from http.client import BAD_REQUEST, CONFLICT, FORBIDDEN, INTERNAL_SERVER_ERROR, METHOD_NOT_ALLOWED, NOT_FOUND, \
     SERVICE_UNAVAILABLE, UNAUTHORIZED

# Zato
from zato.common.http_ import HTTP_RESPONSES

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

# https://tools.ietf.org/html/rfc6585
TOO_MANY_REQUESTS = 429

# ################################################################################################################################
# ################################################################################################################################

class ZatoException(Exception):
    """ Base class for all Zato custom exceptions.
    """
    def __init__(self, cid:'any_'=None, msg:'any_'=None) -> 'None':
        super(ZatoException, self).__init__(msg)
        self.cid = cid
        self.msg = msg

    def __repr__(self):
        return '<{} at {} cid:`{}`, msg:`{}`>'.format(
            self.__class__.__name__, hex(id(self)), self.cid, self.msg)

    __str__ = __repr__

# ################################################################################################################################

class ServiceMissingException(ZatoException):
    pass

# ################################################################################################################################

class RuntimeInvocationError(ZatoException):
    pass

# ################################################################################################################################

class ClientSecurityException(ZatoException):
    """ An exception for signalling errors stemming from security problems
    on the client side, such as invalid username or password.
    """

# ################################################################################################################################

class ConnectionException(ZatoException):
    """ Encountered a problem with an external connections, such as to AMQP brokers.
    """

# ################################################################################################################################

class TimeoutException(ConnectionException):
    pass

# ################################################################################################################################

class StatusAwareException(ZatoException):
    """ Raised when the underlying error condition can be easily expressed
    as one of the HTTP status codes.
    """
    def __init__(self, cid:'any_', msg:'any_', status:'int', needs_msg:'bool'=False) -> 'None':
        super(StatusAwareException, self).__init__(cid, msg)
        self.status = status
        self.reason = HTTP_RESPONSES[status]
        self.needs_msg = needs_msg

    def __repr__(self):
        return '<{} at {} cid:`{}`, status:`{}`, msg:`{}`>'.format(
            self.__class__.__name__, hex(id(self)), self.cid, self.status, self.msg)

# ################################################################################################################################

class HTTPException(StatusAwareException):
    pass

# ################################################################################################################################

class ParsingException(ZatoException):
    """ Raised when the error is to do with parsing of documents, such as an input
    XML document.
    """

# ################################################################################################################################

class NoDistributionFound(ZatoException):
    """ Raised when an attempt is made to import services from a Distutils2 archive
    or directory but they don't contain a proper Distutils2 distribution.
    """
    def __init__(self, path:'str') -> 'None':
        super(NoDistributionFound, self).__init__(None, 'No Disutils distribution in path:[{}]'.format(path))

# ################################################################################################################################

class Inactive(ZatoException):
    """ Raised when an attempt was made to use an inactive resource, such
    as an outgoing connection or a channel.
    """
    def __init__(self, name:'str') -> 'None':
        super(Inactive, self).__init__(None, '`{}` is inactive'.format(name))

# ################################################################################################################################

class PingNotSupported(ZatoException):
    """ Raised when a connection is pinged whose type has no ping implementation.
    """
    def __init__(self, name:'str', type_:'str') -> 'None':
        super(PingNotSupported, self).__init__(None, 'Connection `{}` of type `{}` does not support ping'.format(name, type_))

# ################################################################################################################################
# ################################################################################################################################

# Below are HTTP exceptions

class Reportable(HTTPException):
    def __init__(self, cid:'any_', msg:'any_', status:'int', needs_msg:'bool'=False) -> 'None':
        super(ClientHTTPError, self).__init__(cid, msg, status, needs_msg)

# Backward compatibility with pre 3.0
ClientHTTPError = Reportable

# ################################################################################################################################

class BackendInvocationError(Reportable):
    """ An outgoing call that failed before any response arrived - the transport status names how,
    e.g. a timeout or a connection error, in the words the audit log stores a failed call under.
    """
    def __init__(self, cid:'any_', msg:'any_'='REST invocation error', needs_msg:'bool'=False,
        transport_status:'str'='') -> 'None':
        super(BackendInvocationError, self).__init__(cid, msg, BAD_REQUEST, needs_msg)
        self.transport_status = transport_status

# ################################################################################################################################

class BadRequest(Reportable):
    def __init__(self, cid:'any_', msg:'any_'='Bad request', needs_msg:'bool'=False) -> 'None':
        super(BadRequest, self).__init__(cid, msg, BAD_REQUEST, needs_msg)

# ################################################################################################################################

class Conflict(Reportable):
    def __init__(self, cid:'any_', msg:'any_') -> 'None':
        super(Conflict, self).__init__(cid, msg, CONFLICT)

# ################################################################################################################################

class Forbidden(Reportable):
    def __init__(self, cid:'any_', msg:'any_'='You are not allowed to access this resource', *ignored_args:'any_',
        **ignored_kwargs:'any_') -> 'None':
        super(Forbidden, self).__init__(cid, msg, FORBIDDEN)

# ################################################################################################################################

class MethodNotAllowed(Reportable):
    def __init__(self, cid:'any_', msg:'any_') -> 'None':
        super(MethodNotAllowed, self).__init__(cid, msg, METHOD_NOT_ALLOWED)

# ################################################################################################################################

class NotFound(Reportable):
    def __init__(self, cid:'any_', msg:'any_') -> 'None':
        super(NotFound, self).__init__(cid, msg, NOT_FOUND)

# ################################################################################################################################

class Unauthorized(Reportable):
    def __init__(self, cid:'any_', msg:'any_', challenge:'any_') -> 'None':
        super(Unauthorized, self).__init__(cid, msg, UNAUTHORIZED)
        self.challenge = challenge

# ################################################################################################################################

class TooManyRequests(Reportable):
    def __init__(self, cid:'any_', msg:'any_') -> 'None':
        super(TooManyRequests, self).__init__(cid, msg, TOO_MANY_REQUESTS)

# ################################################################################################################################

class InternalServerError(Reportable):
    def __init__(self, cid:'any_', msg:'any_'='Internal server error') -> 'None':
        super(InternalServerError, self).__init__(cid, msg, INTERNAL_SERVER_ERROR)

# ################################################################################################################################

class ServiceUnavailable(Reportable):
    def __init__(self, cid:'any_', msg:'any_') -> 'None':
        super(ServiceUnavailable, self).__init__(cid, msg, SERVICE_UNAVAILABLE)

# ################################################################################################################################

class ConnectorClosedException(Exception):
    def __init__(self, exc:'Exception', message:'str') -> 'None':
        self.inner_exc = exc
        super().__init__(message)

# ################################################################################################################################

class JobRunFailed(Exception):
    """ Raised by the service of a scheduler job whose run failed after the service logged and recorded the failure.
    The scheduler records the run as failed with the message of the exception and logs it without a traceback.
    """

# ################################################################################################################################
