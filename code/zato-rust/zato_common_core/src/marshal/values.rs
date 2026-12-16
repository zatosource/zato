//! The conversion of the values of scalar fields to their types.

use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyDate, PyDateTime, PyDict, PyInt, PyString};

use super::context::MarshalContext;
use crate::iso_datetime::{datetime_from_text, parse_fields};

/// The attributes of a datetime that a datetime with a timezone is built from, in the order of its constructor.
const DATETIME_ATTRIBUTES: [&str; 9] = ["year", "month", "day", "hour", "minute", "second", "microsecond", "tzinfo", "fold"];

/// The conversion that the value of a field goes through, decided by the type of the field.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum ParseKind {
    /// The value is kept as it is.
    Nothing,

    /// A value that is not an int is converted with `int`.
    Integer,

    /// A value that is not a date is parsed into a date.
    Date,

    /// A value that is not a date or a datetime is parsed into a datetime.
    DateTime,

    /// A value that is not a date or a datetime is parsed into a datetime with a timezone.
    DateTimeWithZone,

    /// A text is parsed and converted to its ISO 8601 form.
    Timestamp,
}

impl ParseKind {
    /// Returns the conversion of the values of a field of a given type.
    pub fn of_type(context: &MarshalContext, field_type: &Bound<'_, PyAny>) -> Self {
        let py = field_type.py();

        if field_type.is(py.get_type::<PyInt>()) {
            Self::Integer
        } else if field_type.is(py.get_type::<PyDateTime>()) {
            Self::DateTime
        } else if field_type.is(py.get_type::<PyDate>()) {
            Self::Date
        } else if field_type.is(&context.datetimez) {
            Self::DateTimeWithZone
        } else if field_type.is(&context.isotimestamp) {
            Self::Timestamp
        } else {
            Self::Nothing
        }
    }
}

/// Returns a datetime from a value, parsed in Rust if it is a text in one of the layouts that are parsed there,
/// and by the Python parser otherwise, which also reports what cannot be parsed.
fn to_datetime<'py>(context: &MarshalContext, value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    if let Ok(text) = value.cast::<PyString>()
        && let Ok(text) = text.to_str()
        && let Some(datetime) = datetime_from_text(value.py(), text)
    {
        return Ok(datetime.into_any());
    }

    context.parse_datetime.bind(value.py()).call1((value,))
}

/// Returns a date from a value, parsed in Rust if it is a text in one of the layouts that are parsed there,
/// and by the Python parser otherwise.
fn to_date<'py>(context: &MarshalContext, value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = value.py();

    // A date that does not exist is left to the Python parser, which reports it.
    if let Ok(text) = value.cast::<PyString>()
        && let Ok(text) = text.to_str()
        && let Some(fields) = parse_fields(text.as_bytes())
        && let Ok(date) = PyDate::new(py, i32::from(fields.year), fields.month, fields.day)
    {
        return Ok(date.into_any());
    }

    let datetime = context.parse_datetime.bind(py).call1((value,))?;
    datetime.call_method0(intern!(py, "date"))
}

/// Returns a datetime with a timezone from a value, built from the attributes of the datetime it parses into.
fn to_datetimez<'py>(context: &MarshalContext, value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = value.py();
    let datetime = to_datetime(context, value)?;

    let keywords = PyDict::new(py);
    for attribute in DATETIME_ATTRIBUTES {
        keywords.set_item(attribute, datetime.getattr(attribute)?)?;
    }

    context.datetimez.bind(py).call((), Some(&keywords))
}

/// Converts the value of a field to the type of the field, keeping a value that already is of that type.
pub fn convert<'py>(context: &MarshalContext, kind: ParseKind, value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = value.py();

    match kind {
        ParseKind::Nothing => Ok(value.clone()),

        ParseKind::Integer => {
            if value.is_instance_of::<PyInt>() {
                Ok(value.clone())
            } else {
                py.get_type::<PyInt>().call1((value,))
            }
        }

        ParseKind::Date => {
            if value.is_instance_of::<PyDate>() {
                Ok(value.clone())
            } else {
                to_date(context, value)
            }
        }

        // A datetime is a date too, and so is a datetime with a timezone.
        ParseKind::DateTime => {
            if value.is_instance_of::<PyDate>() {
                Ok(value.clone())
            } else {
                to_datetime(context, value)
            }
        }

        ParseKind::DateTimeWithZone => {
            if value.is_instance_of::<PyDate>() {
                Ok(value.clone())
            } else {
                to_datetimez(context, value)
            }
        }

        ParseKind::Timestamp => {
            if value.is_instance_of::<PyString>() {
                let datetime = to_datetime(context, value)?;
                datetime.call_method0(intern!(py, "isoformat"))
            } else {
                Ok(value.clone())
            }
        }
    }
}
