//! HTTP response builder - serializes status, headers and body into a byte buffer.

use http::StatusCode;
use pyo3::exceptions::PyTypeError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyTuple};

use super::io::header_value_eq;

/// The `Connection` header value with which a client keeps its connection open.
pub(super) const KEEP_ALIVE_TOKEN: &[u8] = b"keep-alive";

/// The protocol version of the requests that the API portal relays, as `ResponseParts` encodes it.
const RELAY_HTTP_VERSION: u8 = 1;

/// Parses a status string like `"200 OK"` into an `http::StatusCode`.
pub fn parse_status_code(status_str: &str) -> StatusCode {
    let code_str = status_str.split_whitespace().next().map_or("200", |code| code);
    code_str.parse::<StatusCode>().unwrap_or(StatusCode::OK)
}

/// Message of the `TypeError` raised for a headers element that is neither a dictionary nor a list.
const ERR_HEADERS_TYPE: &str = "response headers must be a dict or a list of (str, str) tuples";

/// Response headers in the form that the Python request handler returns them.
#[derive(Clone, Copy)]
pub(super) enum PyHeaders<'resp, 'py> {
    /// Dictionary of header names to values, as the request handler of the Zato server returns them.
    Dict(&'resp Bound<'py, PyDict>),

    /// List of `(name, value)` tuples in which a name can repeat, as WSGI applications return them.
    Pairs(&'resp Bound<'py, PyList>),
}

impl<'resp, 'py> PyHeaders<'resp, 'py> {
    /// Classifies the headers element of the result of a request handler.
    ///
    /// Raises `TypeError` for any object other than a dictionary or a list.
    pub(super) fn from_object(headers: &'resp Bound<'py, PyAny>) -> PyResult<Self> {
        if let Ok(headers_dict) = headers.cast::<PyDict>() {
            return Ok(Self::Dict(headers_dict));
        }
        if let Ok(header_pairs) = headers.cast::<PyList>() {
            return Ok(Self::Pairs(header_pairs));
        }
        Err(PyTypeError::new_err(ERR_HEADERS_TYPE))
    }
}

/// Headers that the server adds on its own unless the request handler already set them.
#[derive(Default)]
struct HandlerSetHeaders {
    /// Whether the handler set `Content-Length`.
    content_length: bool,

    /// Whether the handler set `Connection`.
    connection: bool,
}

/// Parts of an HTTP response to serialize.
pub(super) struct ResponseParts<'resp, 'py> {
    /// HTTP version: 0 for HTTP/1.0, 1 for HTTP/1.1.
    pub version: u8,
    /// Status string like `"200 OK"`.
    pub status_str: &'resp str,
    /// Response headers of the Python request handler, if any.
    pub py_headers: Option<PyHeaders<'resp, 'py>>,
    /// Response body bytes.
    pub body: &'resp [u8],
    /// Whether to include `Connection: keep-alive`.
    pub keep_alive: bool,
    /// Whether the request is a `HEAD` request, whose response has the headers of the body but not the body.
    pub is_head: bool,
}

/// Size in bytes from which a response body is written after its head by one vectored write
/// instead of being copied after the head into one buffer.
pub(super) const VECTORED_BODY_MIN_SIZE: usize = 16_384;

/// Whether the body of a response is written after its head by a vectored write, without being copied.
///
/// The response to a `HEAD` request has no body, so its head alone is written.
pub(super) const fn is_body_written_separately(parts: &ResponseParts<'_, '_>) -> bool {
    !parts.is_head && parts.body.len() >= VECTORED_BODY_MIN_SIZE
}

/// Writes the status line of a response into `buf`, which is cleared first.
fn write_status_line(parts: &ResponseParts<'_, '_>, buf: &mut Vec<u8>) {
    let status = parse_status_code(parts.status_str);

    buf.clear();

    let version_prefix: &[u8] = if parts.version == 0 { b"HTTP/1.0 " } else { b"HTTP/1.1 " };

    buf.extend_from_slice(version_prefix);
    buf.extend_from_slice(status.as_str().as_bytes());
    buf.push(b' ');
    buf.extend_from_slice(status.canonical_reason().unwrap_or("").as_bytes());
    buf.extend_from_slice(b"\r\n");
}

/// Writes one header line into `buf`, skipping a name or a value that is not valid in HTTP.
fn write_header_line(header_name: &str, header_value: &str, buf: &mut Vec<u8>, handler_set: &mut HandlerSetHeaders) {
    if let (Ok(name), Ok(val)) = (
        http::header::HeaderName::from_bytes(header_name.as_bytes()),
        http::header::HeaderValue::from_str(header_value),
    ) {
        buf.extend_from_slice(name.as_str().as_bytes());
        buf.extend_from_slice(b": ");
        buf.extend_from_slice(val.as_bytes());
        buf.extend_from_slice(b"\r\n");

        if name == http::header::CONTENT_LENGTH {
            handler_set.content_length = true;
        }
        if name == http::header::CONNECTION {
            handler_set.connection = true;
        }
    }
}

/// Writes the headers of the request handler into `buf`, one line per dictionary item or per pair.
fn write_handler_headers(py_headers: Option<PyHeaders<'_, '_>>, buf: &mut Vec<u8>) -> PyResult<HandlerSetHeaders> {
    let mut handler_set = HandlerSetHeaders::default();

    match py_headers {
        Some(PyHeaders::Dict(headers_dict)) => {
            for (key_obj, val_obj) in headers_dict.iter() {
                let header_name: &str = key_obj.extract()?;
                let header_value: &str = val_obj.extract()?;
                write_header_line(header_name, header_value, buf, &mut handler_set);
            }
        }
        Some(PyHeaders::Pairs(header_pairs)) => {
            for pair_obj in header_pairs.iter() {
                let pair = pair_obj.cast::<PyTuple>().map_err(|_err| PyTypeError::new_err(ERR_HEADERS_TYPE))?;
                let name_obj = pair.get_item(0)?;
                let value_obj = pair.get_item(1)?;
                let header_name: &str = name_obj.extract()?;
                let header_value: &str = value_obj.extract()?;
                write_header_line(header_name, header_value, buf, &mut handler_set);
            }
        }
        None => {}
    }

    Ok(handler_set)
}

/// Writes the `Connection` header that matches the keep-alive state of the connection.
fn write_connection_header(keep_alive: bool, buf: &mut Vec<u8>) {
    let conn_header: &[u8] = if keep_alive {
        b"connection: keep-alive\r\n"
    } else {
        b"connection: close\r\n"
    };
    buf.extend_from_slice(conn_header);
}

/// Serializes a complete HTTP response (status line, headers, body) into `buf`.
///
/// Adds `Content-Length` and `Connection` headers if not already present.
/// The response to a `HEAD` request has the `Content-Length` of the body and no body.
pub(super) fn build_response(parts: &ResponseParts<'_, '_>, buf: &mut Vec<u8>) -> PyResult<()> {
    write_response_head(parts, buf)?;

    if !parts.is_head {
        buf.extend_from_slice(parts.body);
    }

    Ok(())
}

/// Serializes the status line and the headers of a complete HTTP response into `buf`, without its body.
///
/// Adds `Content-Length` of the body and `Connection` headers if not already present.
pub(super) fn write_response_head(parts: &ResponseParts<'_, '_>, buf: &mut Vec<u8>) -> PyResult<()> {
    write_status_line(parts, buf);

    let handler_set = write_handler_headers(parts.py_headers, buf)?;

    if !handler_set.content_length {
        buf.extend_from_slice(b"content-length: ");
        let _fmt = std::io::Write::write_fmt(buf, format_args!("{}", parts.body.len()));
        buf.extend_from_slice(b"\r\n");
    }
    if !handler_set.connection {
        write_connection_header(parts.keep_alive, buf);
    }
    buf.extend_from_slice(b"\r\n");

    Ok(())
}

/// Serializes only the HTTP response header block into `buf` for streaming responses.
///
/// Writes the status line, Python-supplied headers, `Transfer-Encoding: chunked` unless the handler
/// set `Content-Length`, and the terminating blank line. Does not write any body and never adds `Content-Length`.
/// Returns whether the body is to be written in chunked frames.
pub(super) fn build_response_headers_only(parts: &ResponseParts<'_, '_>, buf: &mut Vec<u8>) -> PyResult<bool> {
    // Write the status line ..
    write_status_line(parts, buf);

    // .. write the headers of the handler, tracking whether Content-Length and Connection were already set ..
    let handler_set = write_handler_headers(parts.py_headers, buf)?;

    // .. a body of a length known to the handler is written as it is, any other one in chunked frames ..
    let is_chunked = !handler_set.content_length;
    if is_chunked {
        buf.extend_from_slice(b"transfer-encoding: chunked\r\n");
    }

    // .. add Connection if not already present ..
    if !handler_set.connection {
        write_connection_header(parts.keep_alive, buf);
    }

    // .. and terminate the header block with the blank line.
    buf.extend_from_slice(b"\r\n");

    Ok(is_chunked)
}

/// Serializes the status line and the headers that the HTTP server writes for a response.
///
/// The API portal relay receives responses from `handle_http_request` without a connection
/// of its own and reports the headers that a client calling the channel directly receives.
#[pyfunction]
#[pyo3(signature = (status_str, headers, body, is_streaming, connection_header=None))]
pub fn build_response_head<'py>(
    status_str: &str,
    headers: &Bound<'py, PyDict>,
    body: &[u8],
    is_streaming: bool,
    connection_header: Option<&str>,
) -> PyResult<Bound<'py, PyBytes>> {
    // An HTTP/1.1 connection stays open unless the client's own Connection header names another option
    let keep_alive = connection_header.is_none_or(|value| header_value_eq(value.as_bytes(), KEEP_ALIVE_TOKEN));

    let parts = ResponseParts {
        version: RELAY_HTTP_VERSION,
        status_str,
        py_headers: Some(PyHeaders::Dict(headers)),
        body,
        keep_alive,
        is_head: false,
    };

    let mut buf = Vec::new();

    // A streaming response is written with the same header block as on a connection ..
    if is_streaming {
        let _is_chunked = build_response_headers_only(&parts, &mut buf)?;
    } else {
        // .. and a regular one is written without the body that follows the header block.
        write_response_head(&parts, &mut buf)?;
    }

    Ok(PyBytes::new(headers.py(), &buf))
}

/// Closes the body iterator of a streaming response to a `HEAD` request without reading any chunk of it.
///
/// `close` is optional in the iterator protocol and is called only when the iterator has it.
pub(super) fn close_body_iterator(iterator: &Bound<'_, PyAny>) -> PyResult<()> {
    let py = iterator.py();
    if iterator.hasattr(pyo3::intern!(py, "close"))? {
        iterator.call_method0(pyo3::intern!(py, "close"))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Helper to build a `ResponseParts` without Python headers.
    fn make_parts(version: u8, status_str: &str, keep_alive: bool) -> ResponseParts<'_, '_> {
        ResponseParts {
            version,
            status_str,
            py_headers: None,
            body: b"",
            keep_alive,
            is_head: false,
        }
    }

    #[test]
    fn headers_only_produces_valid_status_line() {
        let parts = make_parts(1, "200 OK", true);
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");
        });

        let output = String::from_utf8_lossy(&buf);
        assert!(output.starts_with("HTTP/1.1 200 OK\r\n"), "unexpected start: {output}");
    }

    #[test]
    fn headers_only_has_no_content_length() {
        let parts = make_parts(1, "200 OK", true);
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");
        });

        let output = String::from_utf8_lossy(&buf).to_lowercase();
        assert!(
            !output.contains("content-length"),
            "content-length must not appear in streaming headers"
        );
    }

    #[test]
    fn headers_only_has_transfer_encoding_chunked() {
        let parts = make_parts(1, "200 OK", true);
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");
        });

        let output = String::from_utf8_lossy(&buf);
        assert!(
            output.contains("transfer-encoding: chunked\r\n"),
            "must include chunked transfer-encoding"
        );
    }

    #[test]
    fn headers_only_ends_with_blank_line() {
        let parts = make_parts(1, "200 OK", false);
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");
        });

        assert!(buf.ends_with(b"\r\n\r\n"), "header block must end with double CRLF");
    }

    #[test]
    fn headers_only_includes_connection_keep_alive() {
        let parts = make_parts(1, "200 OK", true);
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");
        });

        let output = String::from_utf8_lossy(&buf);
        assert!(
            output.contains("connection: keep-alive\r\n"),
            "must include keep-alive connection header"
        );
    }

    #[test]
    fn headers_only_includes_connection_close() {
        let parts = make_parts(1, "200 OK", false);
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");
        });

        let output = String::from_utf8_lossy(&buf);
        assert!(output.contains("connection: close\r\n"), "must include close connection header");
    }

    #[test]
    fn headers_only_includes_python_supplied_headers() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let headers = PyDict::new(py);
            headers.set_item("x-custom-header", "test-value").expect("should set header");

            let parts = ResponseParts {
                version: 1,
                status_str: "200 OK",
                py_headers: Some(PyHeaders::Dict(&headers)),
                body: b"",
                keep_alive: true,
                is_head: false,
            };
            let mut buf = Vec::new();
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");

            let output = String::from_utf8_lossy(&buf);
            assert!(output.contains("x-custom-header: test-value\r\n"), "must include custom header");
        });
    }

    #[test]
    fn relay_head_of_regular_response_has_length_and_no_body() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let headers = PyDict::new(py);
            let head = build_response_head("200 OK", &headers, b"{\"id\":1}", false, None).expect("should serialize head");

            let output = String::from_utf8_lossy(head.as_bytes());
            assert!(output.contains("content-length: 8\r\n"), "must report the body length");
            assert!(output.ends_with("\r\n\r\n"), "must end with the header block, without the body");
        });
    }

    #[test]
    fn relay_head_keeps_length_set_by_service() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let headers = PyDict::new(py);
            headers.set_item("Content-Length", "8").expect("should set header");
            let head = build_response_head("200 OK", &headers, b"{\"id\":1}", false, None).expect("should serialize head");

            let output = String::from_utf8_lossy(head.as_bytes()).to_lowercase();
            assert_eq!(output.matches("content-length").count(), 1, "must not repeat the length");
        });
    }

    #[test]
    fn relay_head_of_streaming_response_is_chunked() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let headers = PyDict::new(py);
            let head = build_response_head("200 OK", &headers, b"chunk", true, None).expect("should serialize head");

            let output = String::from_utf8_lossy(head.as_bytes());
            assert!(output.contains("transfer-encoding: chunked\r\n"), "must be chunked");
            assert!(!output.contains("content-length"), "must have no length");
        });
    }

    #[test]
    fn relay_head_follows_connection_header_of_request() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let headers = PyDict::new(py);
            let kept = build_response_head("200 OK", &headers, b"", false, None).expect("should serialize head");
            let closed = build_response_head("200 OK", &headers, b"", false, Some("close")).expect("should serialize head");

            assert!(
                String::from_utf8_lossy(kept.as_bytes()).contains("connection: keep-alive\r\n"),
                "must keep alive"
            );
            assert!(
                String::from_utf8_lossy(closed.as_bytes()).contains("connection: close\r\n"),
                "must close"
            );
        });
    }

    #[test]
    fn header_pairs_write_each_set_cookie_on_a_line_of_its_own() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let first = ("Set-Cookie", "sessionid=abc123; HttpOnly; Path=/");
            let second = ("Set-Cookie", "csrftoken=def456; Path=/");
            let pairs = PyList::new(py, [first, second]).expect("should build the list of pairs");
            let headers = PyHeaders::from_object(pairs.as_any()).expect("should accept a list of pairs");

            let parts = ResponseParts {
                version: 1,
                status_str: "200 OK",
                py_headers: Some(headers),
                body: b"",
                keep_alive: true,
                is_head: false,
            };
            let mut buf = Vec::new();
            build_response(&parts, &mut buf).expect("should serialize response");

            let output = String::from_utf8_lossy(&buf);
            assert!(
                output.contains("set-cookie: sessionid=abc123; HttpOnly; Path=/\r\n"),
                "must write the first cookie"
            );
            assert!(
                output.contains("set-cookie: csrftoken=def456; Path=/\r\n"),
                "must write the second cookie"
            );
        });
    }

    #[test]
    fn head_response_has_length_of_body_and_no_body() {
        let parts = ResponseParts {
            version: 1,
            status_str: "200 OK",
            py_headers: None,
            body: b"{\"id\":1}",
            keep_alive: true,
            is_head: true,
        };
        let mut buf = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response(&parts, &mut buf).expect("should serialize response");
        });

        let output = String::from_utf8_lossy(&buf);
        assert!(output.contains("content-length: 8\r\n"), "must report the length of the body");
        assert!(output.ends_with("\r\n\r\n"), "must end with the header block, without the body");
    }

    #[test]
    fn head_response_on_streaming_path_closes_iterator_without_chunks() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let parts = ResponseParts {
                version: 1,
                status_str: "200 OK",
                py_headers: None,
                body: b"",
                keep_alive: true,
                is_head: true,
            };
            let mut buf = Vec::new();
            build_response_headers_only(&parts, &mut buf).expect("should serialize headers");

            let output = String::from_utf8_lossy(&buf);
            assert!(output.ends_with("\r\n\r\n"), "must end with the header block, without chunks");

            let locals = PyDict::new(py);
            py.run(
                c"
class Body:
    is_closed = False
    def __iter__(self):
        return self
    def __next__(self):
        return b'chunk'
    def close(self):
        self.is_closed = True
body = Body()
",
                None,
                Some(&locals),
            )
            .expect("should define the body iterator");

            let body = locals.get_item("body").expect("should look up the body").expect("body must exist");
            close_body_iterator(&body).expect("should close the body iterator");

            let is_closed: bool = body
                .getattr("is_closed")
                .expect("should read the flag")
                .extract()
                .expect("must be a bool");
            assert!(is_closed, "must close the body iterator");
        });
    }

    #[test]
    fn headers_only_with_length_of_handler_is_not_chunked() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let pairs = PyList::new(py, [("Content-Length", "8")]).expect("should build the list of pairs");
            let headers = PyHeaders::from_object(pairs.as_any()).expect("should accept a list of pairs");

            let parts = ResponseParts {
                version: 1,
                status_str: "200 OK",
                py_headers: Some(headers),
                body: b"",
                keep_alive: true,
                is_head: false,
            };
            let mut buf = Vec::new();
            let is_chunked = build_response_headers_only(&parts, &mut buf).expect("should serialize headers");

            let output = String::from_utf8_lossy(&buf);
            assert!(!is_chunked, "must write the body as it is");
            assert!(!output.contains("transfer-encoding"), "must not announce chunked frames");
        });
    }

    #[test]
    fn headers_of_another_type_raise_type_error() {
        pyo3::Python::initialize();
        pyo3::Python::attach(|py| {
            let headers = pyo3::types::PyString::new(py, "Content-Type: text/plain");
            let Err(error) = PyHeaders::from_object(headers.as_any()) else {
                panic!("must reject a string as headers");
            };
            assert!(error.is_instance_of::<PyTypeError>(py), "must raise TypeError");
        });
    }

    /// Helper to build the parts of a response with a body and without Python headers.
    fn make_parts_with_body(body: &[u8], is_head: bool) -> ResponseParts<'_, '_> {
        ResponseParts {
            version: 1,
            status_str: "200 OK",
            py_headers: None,
            body,
            keep_alive: true,
            is_head,
        }
    }

    #[test]
    fn body_below_threshold_is_copied_after_head() {
        let body = vec![b'a'; VECTORED_BODY_MIN_SIZE - 1];
        let parts = make_parts_with_body(&body, false);
        assert!(
            !is_body_written_separately(&parts),
            "a body below the threshold must be copied after the head"
        );
    }

    #[test]
    fn body_at_threshold_is_written_separately() {
        let body = vec![b'a'; VECTORED_BODY_MIN_SIZE];
        let parts = make_parts_with_body(&body, false);
        assert!(
            is_body_written_separately(&parts),
            "a body at the threshold must be written by a vectored write"
        );
    }

    #[test]
    fn head_request_with_large_body_writes_head_alone() {
        let body = vec![b'a'; VECTORED_BODY_MIN_SIZE * 2];
        let parts = make_parts_with_body(&body, true);
        assert!(
            !is_body_written_separately(&parts),
            "the response to HEAD must have no body to write"
        );
    }

    #[test]
    fn head_and_body_written_separately_match_full_response() {
        let body = vec![b'a'; VECTORED_BODY_MIN_SIZE];
        let parts = make_parts_with_body(&body, false);
        let mut full = Vec::new();
        let mut head = Vec::new();

        pyo3::Python::initialize();
        pyo3::Python::attach(|_py| {
            build_response(&parts, &mut full).expect("should serialize the full response");
            write_response_head(&parts, &mut head).expect("should serialize the head");
        });

        let content_length = format!("content-length: {}\r\n", body.len());
        assert!(
            String::from_utf8_lossy(&head).contains(&content_length),
            "the head must announce the length of the body"
        );
        assert!(head.ends_with(b"\r\n\r\n"), "the head must end with the blank line");

        head.extend_from_slice(&body);
        assert_eq!(head, full, "the head followed by the body must equal the full response");
    }
}
