//! Low-level fd I/O with gevent yield-on-block.
//!
//! Each operation retries on `EWOULDBLOCK` by registering a gevent IO watcher and
//! yielding the current greenlet until the fd becomes ready.

use pyo3::intern;
use pyo3::prelude::*;

use super::{GEVENT_IO_READ, GEVENT_IO_WRITE, READ_BUF};

/// Message of the error that closes a connection whose wait for data exceeded its timeout.
///
/// The accept loop treats errors that contain "timed out" as a disconnect of the client.
const ERR_TIMED_OUT: &str = "connection timed out";

/// Gevent event loop references needed for non-blocking I/O.
pub(super) struct GeventLoop<'py> {
    /// The gevent hub instance.
    pub hub: Bound<'py, PyAny>,
    /// The underlying event loop from the hub.
    pub loop_obj: Bound<'py, PyAny>,
    /// The `gevent.Timeout` class, whose instances bound the waits of connections with timeouts.
    pub timeout_type: Bound<'py, PyAny>,
}

/// Readiness event that an fd operation waits for, together with the timeout of each wait.
#[derive(Clone, Copy)]
struct IoWait {
    /// Gevent IO event, `GEVENT_IO_READ` or `GEVENT_IO_WRITE`.
    event: i32,
    /// Seconds after which a wait for readiness closes the connection, or `None` to wait without a limit.
    timeout: Option<f64>,
}

/// Waits until `fd` is ready for the event of `wait`, yielding the current greenlet to gevent.
///
/// When a timeout is given, a `gevent.Timeout` bounds the wait, and its expiry is reported as a disconnect.
fn wait_ready(py: Python<'_>, fd: i32, wait: IoWait, gev: &GeventLoop<'_>) -> PyResult<()> {
    let io_watcher = gev.loop_obj.call_method1(intern!(py, "io"), (fd, wait.event))?;

    // Without a timeout the greenlet waits until the fd is ready ..
    let Some(seconds) = wait.timeout else {
        gev.hub.call_method1(intern!(py, "wait"), (&io_watcher,))?;
        return Ok(());
    };

    // .. otherwise a timer is armed for the duration of the wait ..
    let timer = gev.timeout_type.call1((seconds,))?;
    timer.call_method0(intern!(py, "start"))?;
    let wait_result = gev.hub.call_method1(intern!(py, "wait"), (&io_watcher,));
    timer.call_method0(intern!(py, "close"))?;

    // .. and gevent raises the timer itself in the greenlet when it expires.
    match wait_result {
        Ok(_) => Ok(()),
        Err(err) if err.value(py).is(&timer) => Err(pyo3::exceptions::PyConnectionError::new_err(ERR_TIMED_OUT)),
        Err(err) => Err(err),
    }
}

/// Retries a raw fd operation, yielding to gevent on `EWOULDBLOCK` and retrying on `EINTR`.
///
/// The operation runs without the GIL, so that other interpreter threads proceed during the syscall.
fn with_gevent_io<F>(py: Python<'_>, fd: i32, wait: IoWait, gev: &GeventLoop<'_>, mut op_fn: F) -> PyResult<isize>
where
    F: FnMut() -> isize + Send,
{
    loop {
        // errno is read before the GIL is acquired again, so that nothing in between can overwrite it
        let outcome = py.detach(|| {
            let result = op_fn();
            if result >= 0 {
                Ok(result)
            } else {
                Err(std::io::Error::last_os_error())
            }
        });
        let err = match outcome {
            Ok(result) => return Ok(result),
            Err(err) => err,
        };
        if err.kind() == std::io::ErrorKind::WouldBlock {
            wait_ready(py, fd, wait, gev)?;
            continue;
        }
        if err.raw_os_error() == Some(libc::EINTR) {
            continue;
        }
        return Err(pyo3::exceptions::PyConnectionError::new_err(format!("fd {fd}: {err}")));
    }
}

/// Reads bytes from `fd` into `buf`, yielding to gevent if the fd would block.
///
/// Returns the number of bytes read (0 means EOF). A wait for data longer than `timeout` seconds,
/// when given, ends with a `ConnectionError`.
pub(super) fn fd_read(py: Python<'_>, fd: i32, buf: &mut Vec<u8>, gev: &GeventLoop<'_>, timeout: Option<f64>) -> PyResult<usize> {
    let mut read_buf = [0u8; READ_BUF];
    let wait = IoWait {
        event: GEVENT_IO_READ,
        timeout,
    };
    let bytes_read = with_gevent_io(py, fd, wait, gev, || {
        // SAFETY: fd is a valid socket, read_buf is a stack-local array whose pointer
        // and length are correctly passed. libc::read returns -1 on error (handled above)
        // or the number of bytes read.
        unsafe { libc::read(fd, read_buf.as_mut_ptr().cast::<libc::c_void>(), read_buf.len()) }
    })?
    .cast_unsigned();
    if bytes_read > 0 {
        buf.extend_from_slice(read_buf.get(..bytes_read).unwrap_or(&read_buf));
    }
    Ok(bytes_read)
}

/// Writes all of `data` to `fd`, yielding to gevent as needed until everything is flushed.
pub(super) fn fd_write_all(py: Python<'_>, fd: i32, data: &[u8], gev: &GeventLoop<'_>) -> PyResult<()> {
    let wait = IoWait {
        event: GEVENT_IO_WRITE,
        timeout: None,
    };
    let mut offset = 0;
    while offset < data.len() {
        let written = with_gevent_io(py, fd, wait, gev, || {
            // SAFETY: fd is a valid socket, data[offset..] is a valid slice whose pointer
            // and remaining length are correctly passed. libc::write returns -1 on error
            // (handled above) or the number of bytes written.
            unsafe { libc::write(fd, data.as_ptr().add(offset).cast::<libc::c_void>(), data.len() - offset) }
        })?;
        if written == 0 {
            return Err(pyo3::exceptions::PyConnectionError::new_err("write returned 0"));
        }
        offset += written.cast_unsigned();
    }
    Ok(())
}

/// The decimal base ASCII digits are accumulated in.
const DECIMAL_BASE: usize = 10;

/// Hand-rolled ASCII decimal parser for Content-Length header values.
///
/// Returns `None` when the declared length overflows or exceeds `max_msg_size`. Clamping to the
/// cap instead would leave the caller reading fewer body bytes than the client announced, and the
/// remainder would then be parsed as the next request on the same connection.
#[inline]
#[expect(clippy::as_conversions, reason = "ASCII digit subtraction yields 0..=9, always fits in usize")]
pub fn parse_content_length(raw: &[u8], max_msg_size: usize) -> Option<usize> {
    let mut result: usize = 0;
    for &byte in raw {
        match byte {
            b'0'..=b'9' => {
                let digit = (byte - b'0') as usize;
                let scaled = result.checked_mul(DECIMAL_BASE)?;
                let accumulated = scaled.checked_add(digit)?;

                // A value past the cap can never become acceptable again, so stop here
                if accumulated > max_msg_size {
                    return None;
                }

                result = accumulated;
            }
            b' ' | b'\t' => {}
            _ => break,
        }
    }
    Some(result)
}

/// Case-insensitive HTTP header value comparison.
///
/// Strips leading/trailing optional whitespace (OWS) before comparing.
#[inline]
pub fn header_value_eq(raw: &[u8], target: &[u8]) -> bool {
    let trimmed = trim_ows(raw);
    if trimmed.len() != target.len() {
        return false;
    }
    trimmed
        .iter()
        .zip(target)
        .all(|(actual, expected)| actual.to_ascii_lowercase() == *expected)
}

/// Trims optional whitespace (spaces and tabs) from both ends of a byte slice.
#[inline]
#[expect(
    clippy::indexing_slicing,
    reason = "start and end are computed from position/rposition which guarantee they are within bounds"
)]
pub fn trim_ows(raw: &[u8]) -> &[u8] {
    let start = raw.iter().position(|&byte| byte != b' ' && byte != b'\t').unwrap_or(raw.len());
    let end = raw
        .iter()
        .rposition(|&byte| byte != b' ' && byte != b'\t')
        .map_or(start, |pos| pos + 1);
    &raw[start..end]
}
