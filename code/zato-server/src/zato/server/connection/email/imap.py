# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
from base64 import b64decode
from contextlib import contextmanager
from io import BytesIO
from json import dumps
from logging import getLogger
from mimetypes import guess_type as guess_mime_type
from traceback import format_exc

# imbox
from zato.common.ext.imbox import Imbox as _Imbox
from zato.common.ext.imbox.imap import ImapTransport as _ImapTransport
from zato.common.ext.imbox.parser import parse_email, Struct

# Zato
from zato.common.api import IMAPMessage, EMAIL
from zato.common.audit_log.api import AuditEvent, AuditLog, AuditOutcome, AuditSource
from zato.common.audit_log.attachment import build_attachment
from zato.common.typing_ import cast_
from zato.common.util.api import new_cid_server
from zato.server.connection.cloud.microsoft_365 import Microsoft365Client
from zato.server.connection.email.common import is_auth_error, join_addresses, BaseConnection
from zato.server.store import BaseAPI, BaseStore

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from O365.mailbox import MailBox
    from O365.message import Message as MS365Message
    from zato.common.api import SMTPMessage
    from zato.common.typing_ import any_, anylist, anylistnone, strlist, strnone
    anylistnone = anylistnone
    MailBox = MailBox
    MS365Message = MS365Message
    SMTPMessage = SMTPMessage

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# How a Graph message says what its body is written in
_body_type_html = 'HTML'
_body_type_text = 'Text'

# ################################################################################################################################
# ################################################################################################################################

def _uid_as_str(uid:'any_') -> 'str':
    """ Generic IMAP servers report uids as bytes while Microsoft 365 uses str, this normalizes them.
    """
    if isinstance(uid, bytes):
        out = uid.decode('utf-8')
    else:
        out = uid

    return out

# ################################################################################################################################

def _get_message_summary(data:'any_') -> 'str':
    """ Builds a JSON summary of an IMAP message for the audit log.
    """

    # The subject header is optional in e-mail messages
    if 'subject' in data.keys():
        subject = data.subject
    else:
        subject = ''

    # A message has a plain-text body, an HTML one or both - the first available one goes to the summary ..
    body = data.body

    if body['plain']:
        body_text = body['plain'][0]
    elif body['html']:
        body_text = body['html'][0]
    else:
        body_text = ''

    # .. body parts may arrive as bytes, depending on the message's encoding ..
    if isinstance(body_text, bytes):
        body_text = body_text.decode('utf-8', errors='replace')

    # .. and now the summary can be serialized.
    out = dumps({
        'subject': subject,
        'sent_from': data.sent_from,
        'sent_to': data.sent_to,
        'body': body_text,
    })

    return out

# ################################################################################################################################

def _insert_imap_audit_event(
    audit_log:'AuditLog',
    is_export_payload_active:'bool',
    event_type:'str',
    conn_name:'str',
    *,
    cid:'str',
    msg_id:'str' = '',
    folder:'str' = '',
    outcome:'str',
    data:'str' = '',
    attachments:'anylistnone' = None,
    ) -> 'None':
    """ Writes one audit event describing an IMAP operation.
    """
    audit_log.insert(
        AuditSource.Email_IMAP,
        event_type,
        conn_name,
        cid=cid,
        msg_id=msg_id,
        endpoint=folder,
        size=len(data),
        outcome=outcome,
        data=data,
        attachments=attachments,
        is_export_payload_active=is_export_payload_active,
    )

# ################################################################################################################################

def _build_attachment_envelopes(attachments:'any_') -> 'anylist':
    """ Turns the attachments of a parsed message into audit envelopes. The bytes are read
    through getvalue, which leaves the stream's position untouched, so the service receiving
    the message afterwards still reads every attachment in full.
    """
    out:'anylist' = []

    for item in attachments:
        content = item['content']
        data = content.getvalue()

        out.append(build_attachment(item['filename'], item['content-type'], data))

    return out

# ################################################################################################################################
# ################################################################################################################################

class GenericIMAPMessage(IMAPMessage):

    # The audit context is attached by the connection that yields the message
    audit_log: 'AuditLog'
    audit_conn_name: 'str'
    audit_folder: 'str'
    audit_cid: 'str'
    needs_audit: 'bool'
    is_export_payload_active: 'bool'

    def delete(self) -> 'None':

        # The message's uid goes to the audit log in its textual form
        msg_id = _uid_as_str(self.uid)

        try:
            self.conn.delete(self.uid)
        except Exception:

            # Record the failed deletion before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Deleted, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=msg_id, folder=self.audit_folder, outcome=AuditOutcome.Error, data=error)
            raise

        else:
            if self.needs_audit:
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Deleted, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=msg_id, folder=self.audit_folder, outcome=AuditOutcome.OK)

# ################################################################################################################################

    def mark_seen(self) -> 'None':

        # The message's uid goes to the audit log in its textual form
        msg_id = _uid_as_str(self.uid)

        try:
            self.conn.mark_seen(self.uid)
        except Exception:

            # Record the failed operation before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Marked_Seen, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=msg_id, folder=self.audit_folder, outcome=AuditOutcome.Error, data=error)
            raise

        else:
            if self.needs_audit:
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Marked_Seen, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=msg_id, folder=self.audit_folder, outcome=AuditOutcome.OK)

# ################################################################################################################################
# ################################################################################################################################

class Microsoft365IMAPMessage(IMAPMessage):
    impl: 'MS365Message'

    # The audit context is attached by the connection that yields the message
    audit_log: 'AuditLog'
    audit_conn_name: 'str'
    audit_folder: 'str'
    audit_cid: 'str'
    needs_audit: 'bool'
    is_export_payload_active: 'bool'

    def delete(self) -> 'None':

        try:
            _ = self.impl.delete()
        except Exception:

            # Record the failed deletion before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Deleted, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=self.uid, folder=self.audit_folder, outcome=AuditOutcome.Error, data=error)
            raise

        else:
            if self.needs_audit:
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Deleted, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=self.uid, folder=self.audit_folder, outcome=AuditOutcome.OK)

# ################################################################################################################################

    def mark_seen(self) -> 'None':

        try:
            _ = self.impl.mark_as_read()
        except Exception:

            # Record the failed operation before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Marked_Seen, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=self.uid, folder=self.audit_folder, outcome=AuditOutcome.Error, data=error)
            raise

        else:
            if self.needs_audit:
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Marked_Seen, self.audit_conn_name,
                    cid=self.audit_cid, msg_id=self.uid, folder=self.audit_folder, outcome=AuditOutcome.OK)

# ################################################################################################################################
# ################################################################################################################################

class Imbox(_Imbox):

    def __init__(self, config:'any_', config_no_sensitive:'any_') -> 'None':
        self.config = config
        self.config_no_sensitive = config_no_sensitive
        self.server = ImapTransport(self.config.host, self.config.port, self.config.mode==EMAIL.IMAP.MODE.SSL)

        # A connection without credentials keeps None as its password
        password = self.config.password
        if password is None:
            password = ''

        self.connection = self.server.connect(self.config.username, password, self.config.debug_level)

    def __repr__(self) -> 'str':
        return '<{} at {}, config:`{}`>'.format(self.__class__.__name__, hex(id(self)), self.config_no_sensitive)

    def fetch_by_uid(self, uid:'any_') -> 'any_':
        _, data = self.connection.uid('fetch', uid, '(BODY.PEEK[])')
        raw_email = data[0][1]

        if not isinstance(raw_email, str):
            raw_email = raw_email.decode('utf8')

        email_object = parse_email(raw_email)

        return email_object

    def search(self, criteria:'str') -> 'any_':
        _, data = self.connection.uid('search', cast_('str', None), criteria)
        return data[0].split()

    def fetch_list(self, criteria:'str') -> 'any_':
        uid_list = self.search(criteria)

        for uid in uid_list:
            yield (uid, self.fetch_by_uid(uid))

    def close(self) -> 'None':
        _ = self.connection.close()

# ################################################################################################################################
# ################################################################################################################################

class ImapTransport(_ImapTransport):
    def connect(self, username:'str', password:'str', debug_level:'int') -> 'any_':
        self.server.debug = debug_level
        _ = self.server.login(username, password)
        _ = self.server.select()

        return self.server

# ################################################################################################################################
# ################################################################################################################################

class _IMAPConnection(BaseConnection):

    def __init__(self, config:'any_', config_no_sensitive:'any_', audit_log:'AuditLog') -> 'None':
        self.config = config
        self.config_no_sensitive = config_no_sensitive
        self.audit_log = audit_log

        # Each connection can have its audit log turned off individually
        self.needs_audit = config['is_audit_log_active']

        # The payloads leave with the audit export only if the connection says so
        self.is_export_payload_active = bool(config.get('is_audit_export_payload_active'))

    def get(self, *args:'any_', **kwargs:'any_') -> 'any_':
        raise NotImplementedError('Must be implemented by subclasses')

    def ping(self, *args:'any_', **kwargs:'any_') -> 'any_':
        raise NotImplementedError('Must be implemented by subclasses')

    def delete(self, *args:'any_', **kwargs:'any_') -> 'any_':
        raise NotImplementedError('Must be implemented by subclasses')

    def mark_seen(self, *args:'any_', **kwargs:'any_') -> 'any_':
        raise NotImplementedError('Must be implemented by subclasses')

# ################################################################################################################################
# ################################################################################################################################

class GenericIMAPConnection(_IMAPConnection):

    @contextmanager
    def get_connection(self):
        conn = Imbox(self.config, self.config_no_sensitive)
        yield conn
        conn.close()
        conn.server.server.sock.close()

    def get(self, folder:'str'='INBOX') -> 'any_':

        # All messages received in this call share one correlation ID
        cid = new_cid_server()

        try:
            conn: 'Imbox'
            with self.get_connection() as conn:
                _ = conn.connection.select(folder)

                for uid, msg in conn.fetch_list(' '.join(self.config.get_criteria.splitlines())):

                    # Build the message wrapper first ..
                    message = GenericIMAPMessage(uid, conn, msg)

                    # .. attach the audit context so that message-level operations share this call's correlation ID ..
                    message.audit_log = self.audit_log
                    message.audit_conn_name = self.config.name
                    message.audit_folder = folder
                    message.audit_cid = cid
                    message.needs_audit = self.needs_audit
                    message.is_export_payload_active = self.is_export_payload_active

                    # .. record the received message in the audit log, its attachments included ..
                    if self.needs_audit:
                        msg_id = _uid_as_str(uid)
                        data = _get_message_summary(msg)
                        attachment_envelopes = _build_attachment_envelopes(msg.attachments)

                        _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Received, self.config.name,
                            cid=cid, msg_id=msg_id, folder=folder, outcome=AuditOutcome.OK, data=data,
                            attachments=attachment_envelopes)

                    # .. and hand the message over to the caller.
                    yield (uid, message)

        except Exception as e:

            # Record the failure before letting the exception propagate -
            # a login rejection gets the auth-failed event type, which alerting counts separately
            if self.needs_audit:
                error = format_exc()

                if is_auth_error(e):
                    event_type = AuditEvent.Auth_Failed
                else:
                    event_type = AuditEvent.Message_Received

                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, event_type, self.config.name,
                    cid=cid, folder=folder, outcome=AuditOutcome.Error, data=error)
            raise

# ################################################################################################################################

    def ping(self):

        cid = new_cid_server()

        # A failed ping is recorded too, before the caller learns about it -
        # a login rejection gets the auth-failed event type, which alerting counts separately
        try:
            conn: 'Imbox'
            with self.get_connection() as conn:
                _ = conn.connection.noop()
        except Exception as e:
            if self.needs_audit:
                error = format_exc()

                if is_auth_error(e):
                    event_type = AuditEvent.Auth_Failed
                else:
                    event_type = AuditEvent.Request_Sent

                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, event_type, self.config.name,
                    cid=cid, outcome=AuditOutcome.Error, data=error)
            raise

        # A ping is traffic like any other to the audit log
        if self.needs_audit:
            _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Request_Sent, self.config.name,
                cid=cid, outcome=AuditOutcome.OK)

# ################################################################################################################################

    def delete(self, *uids:'any_') -> 'None':

        # All deletions in this call share one correlation ID
        cid = new_cid_server()

        try:
            conn: 'Imbox'
            with self.get_connection() as conn:
                for uid in uids:

                    # Flag the message as deleted first ..
                    _ = conn.connection.uid('STORE', uid, '+FLAGS', '(\\Deleted)')

                    # .. and record the deletion in the audit log.
                    if self.needs_audit:
                        msg_id = _uid_as_str(uid)
                        _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Deleted, self.config.name,
                            cid=cid, msg_id=msg_id, outcome=AuditOutcome.OK)

                _ = conn.connection.expunge()

        except Exception:

            # Record the failure before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Deleted, self.config.name,
                    cid=cid, outcome=AuditOutcome.Error, data=error)
            raise

# ################################################################################################################################

    def mark_seen(self, *uids:'any_') -> 'None':

        # All operations in this call share one correlation ID
        cid = new_cid_server()

        try:
            conn: 'Imbox'
            with self.get_connection() as conn:
                for uid in uids:

                    # Flag the message as seen first ..
                    _ = conn.connection.uid('STORE', uid, '+FLAGS', '\\Seen')

                    # .. and record the operation in the audit log.
                    if self.needs_audit:
                        msg_id = _uid_as_str(uid)
                        _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Marked_Seen, self.config.name,
                            cid=cid, msg_id=msg_id, outcome=AuditOutcome.OK)

        except Exception:

            # Record the failure before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Marked_Seen, self.config.name,
                    cid=cid, outcome=AuditOutcome.Error, data=error)
            raise

# ################################################################################################################################
# ################################################################################################################################

class Microsoft365IMAPConnection(_IMAPConnection):

    def _extract_list_of_addresses(self, native_elem:'any_') -> 'anylist':

        out = []
        elems = ((elem.name, elem.address) for elem in list(native_elem))

        for display_name, email in elems:
            out.append({
                'name': display_name,
                'email': email,
            })

        return out

# ################################################################################################################################

    def _extract_attachments(self, native_message:'MS365Message') -> 'anylist':

        # Our response to produce
        out = []

        attachments = list(native_message.attachments)
        for elem in attachments:

            mime_type, _ = guess_mime_type(elem.name)
            if not mime_type:
                mime_type = 'text/plain'

            content = elem.content
            if content:
                content = b64decode(content)
            else:
                content = b''

            size = len(content)
            content = BytesIO(content)

            out.append({
                'filename': elem.name,
                'size': size,
                'content': content,
                'content-type': mime_type
            })

        return out

# ################################################################################################################################

    def _convert_to_imap_message(self, msg_id:'str', native_message:'MS365Message') -> 'Microsoft365IMAPMessage':

        # A dict object to base the resulting message's struct on ..
        data_dict = {}

        # .. the message's body (always HTML)..
        body = {}
        body['plain'] = []
        body['html'] = [native_message.body]
        data_dict['body'] = body

        # .. who sent the message ..
        sent_from = {
            'name': native_message.sender.name,
            'email': native_message.sender.address
        }

        sent_to = self._extract_list_of_addresses(native_message.to)
        sent_cc = self._extract_list_of_addresses(native_message.cc)

        # .. populate the correspondents fields ..
        data_dict['sent_from'] = [sent_from]
        data_dict['sent_to'] = sent_to
        data_dict['cc'] = sent_cc

        # .. populate attachments ..
        attachments = self._extract_attachments(native_message)
        data_dict['attachments'] = attachments

        # .. build the remaining fields ..
        data_dict['message_id'] = msg_id
        data_dict['subject'] = native_message.subject

        # .. build the messages internal Struct object (as in generic IMAP connections) ..
        data = Struct(**data_dict)

        # .. now, construct the response ..
        out = Microsoft365IMAPMessage(msg_id, self, data)
        out.impl = native_message

        # .. and return it to our caller.
        return out

# ################################################################################################################################

    def _get_mailbox(self) -> 'MailBox':

        # Obtain a new connection ..
        client = Microsoft365Client(self.config)

        # .. get a handle to the user's underlying mailbox - the lookup goes through
        # .. the client itself, which is what builds the account on first use ..
        mailbox = client.mailbox(resource=self.config['username'])

        # .. and return it to the caller.
        return mailbox

# ################################################################################################################################

    def get(self, folder:'str'='INBOX', filter:'strnone'=None) -> 'any_':

        filter = filter or self.config['filter_criteria']

        # What a call that finds no folder returns
        default = []

        # All messages received in this call share one correlation ID
        cid = new_cid_server()

        try:

            # Obtain a handle to a mailbox ..
            mailbox = self._get_mailbox()

            # .. try to look up a folder by its name ..
            mailbox_folder = mailbox.get_folder(folder_name=folder)

            # .. a folder that exists yields all of its messages ..
            if mailbox_folder:
                messages = mailbox_folder.get_messages(limit=10_000, query=filter, download_attachments=True)
                for item in messages:
                    msg_id = item.internet_message_id
                    imap_message = self._convert_to_imap_message(msg_id, item)

                    # Attach the audit context so that message-level operations share this call's correlation ID ..
                    imap_message.audit_log = self.audit_log
                    imap_message.audit_conn_name = self.config['name']
                    imap_message.audit_folder = folder
                    imap_message.audit_cid = cid
                    imap_message.needs_audit = self.needs_audit
                    imap_message.is_export_payload_active = self.is_export_payload_active

                    # .. record the received message in the audit log, its attachments included ..
                    if self.needs_audit:
                        data = _get_message_summary(imap_message.data)
                        attachment_envelopes = _build_attachment_envelopes(imap_message.data.attachments)

                        _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Received, self.config['name'],
                            cid=cid, msg_id=msg_id, folder=folder, outcome=AuditOutcome.OK, data=data,
                            attachments=attachment_envelopes)

                    # .. and hand the message over to the caller.
                    yield msg_id, imap_message

            else:
                for item in default:
                    yield item

        except Exception:

            # Record the failure before letting the exception propagate
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Message_Received, self.config['name'],
                    cid=cid, folder=folder, outcome=AuditOutcome.Error, data=error)
            raise

# ################################################################################################################################

    def send(self, msg:'SMTPMessage', cid:'str'='') -> 'bool':
        """ Sends one message through the mailbox over Graph - what an alert about an object
        that names this connection as its email connection leaves through. The message is the
        same object the SMTP connections send, so a caller does not care which kind it has.
        Returns True for a message that was sent and raises an exception for one that was not.
        """
        if not cid:
            cid = new_cid_server()

        mailbox = self._get_mailbox()

        native_message = mailbox.new_message()
        native_message.to.add(msg.to)

        if msg.cc:
            native_message.cc.add(msg.cc)

        if msg.bcc:
            native_message.bcc.add(msg.bcc)

        native_message.subject = msg.subject
        native_message.body = msg.body

        # A plain-text body is sent as such rather than as the HTML a new Graph message defaults to
        if msg.is_html:
            native_message.body_type = _body_type_html
        else:
            native_message.body_type = _body_type_text

        # A failed send is recorded too, before the caller learns about it
        try:
            is_sent = native_message.send()

            # An account configured not to raise reports a refusal as False
            if not is_sent:
                raise Exception(f'Message could not be sent through `{self.config.name}`')

        except Exception:
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Request_Sent, self.config.name,
                    cid=cid, outcome=AuditOutcome.Error, data=error)
            raise

        if self.needs_audit:
            _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Request_Sent, self.config.name,
                cid=cid, outcome=AuditOutcome.OK, data=join_addresses(msg.to))

        return True

# ################################################################################################################################

    def ping(self):

        cid = new_cid_server()

        mailbox = self._get_mailbox()

        # A failed ping is recorded too, before the caller learns about it
        try:
            result = mailbox.get_folders()
        except Exception:
            if self.needs_audit:
                error = format_exc()
                _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Request_Sent, self.config.name,
                    cid=cid, outcome=AuditOutcome.Error, data=error)
            raise

        # A ping is traffic like any other to the audit log
        if self.needs_audit:
            _insert_imap_audit_event(self.audit_log, self.is_export_payload_active, AuditEvent.Request_Sent, self.config.name,
                cid=cid, outcome=AuditOutcome.OK)

        return result

# ################################################################################################################################
# ################################################################################################################################

class IMAPConnStore(BaseStore):
    """ Stores connections to IMAP.
    """

    _impl_class = {
        EMAIL.IMAP.ServerType.Generic: GenericIMAPConnection,
        EMAIL.IMAP.ServerType.Microsoft365: Microsoft365IMAPConnection,
    }

    def __init__(self, server_name:'str') -> 'None':
        super().__init__()

        # All IMAP connections write their audit events through this object
        self.audit_log = AuditLog(server_name)

    def create_impl(self, config:'any_', config_no_sensitive:'any_') -> '_IMAPConnection':

        server_type = config.server_type or EMAIL.IMAP.ServerType.Generic
        class_ = self._impl_class[server_type]
        instance = class_(config, config_no_sensitive, self.audit_log)

        return instance

# ################################################################################################################################
# ################################################################################################################################

class IMAPAPI(BaseAPI):
    """ API to obtain IMAP connections through.
    """
    def get_active_sender_names(self) -> 'strlist':
        """ Returns the names of the active connections that also send emails, which only the Microsoft 365 ones do, sorted.
        """
        out:'strlist' = []

        for name in self.get_active_names():
            item = self[name]
            if item.config.server_type == EMAIL.IMAP.ServerType.Microsoft365:
                out.append(name)

        return out

# ################################################################################################################################
# ################################################################################################################################
