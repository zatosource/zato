//! Parsing of ISO 8601 dates and times of a fixed layout into Python datetime objects.
//!
//! The digits of the first 16 bytes are validated and converted with SSE2 on `x86_64`,
//! and with scalar code on other architectures. A text in any other layout is not parsed,
//! and the caller parses it in Python instead.

use pyo3::prelude::*;
use pyo3::types::PyDateTime;

/// How many bytes the vector of the first part of a text has.
const VECTOR_LEN: usize = 16;

/// The bits of a byte movemask of a vector whose every byte is set.
const ALL_BYTES_BITS: i32 = 0xFFFF;

/// The largest value of one digit.
const LAST_DIGIT: u8 = 9;

/// The length of a date, e.g. `2026-11-30`.
const DATE_LEN: usize = 10;

/// The length of a date with hours and minutes in the basic format, e.g. `2026-11-30T0630`.
const BASIC_MINUTES_LEN: usize = 15;

/// The length of a date with hours and minutes in the extended format, e.g. `2026-11-30T06:30`.
const EXTENDED_MINUTES_LEN: usize = 16;

/// The length of a date with hours, minutes and seconds in the basic format, e.g. `2026-11-30T063015`.
const BASIC_SECONDS_LEN: usize = 17;

/// The length of a date with hours, minutes and seconds in the extended format, e.g. `2026-11-30T06:30:15`.
const EXTENDED_SECONDS_LEN: usize = 19;

/// The offset of the first two digits of the year.
const CENTURY_OFFSET: usize = 0;

/// The offset of the last two digits of the year.
const YEAR_OF_CENTURY_OFFSET: usize = 2;

/// The offset of the month.
const MONTH_OFFSET: usize = 5;

/// The offset of the day of the month.
const DAY_OFFSET: usize = 8;

/// The offset of the hour.
const HOUR_OFFSET: usize = 11;

/// The offset of the minute of a time in the basic format.
const BASIC_MINUTE_OFFSET: usize = 13;

/// The offset of the minute of a time in the extended format.
const EXTENDED_MINUTE_OFFSET: usize = 14;

/// The offset of the second of a time in the basic format.
const BASIC_SECOND_OFFSET: usize = 15;

/// The offset of the second of a time in the extended format.
const EXTENDED_SECOND_OFFSET: usize = 17;

/// The offset of the dash between the year and the month.
const FIRST_DASH_OFFSET: usize = 4;

/// The offset of the dash between the month and the day.
const SECOND_DASH_OFFSET: usize = 7;

/// The offset of the separator between the date and the time.
const TIME_SEPARATOR_OFFSET: usize = 10;

/// The offset of the colon between the hour and the minute of a time in the extended format.
const MINUTE_COLON_OFFSET: usize = 13;

/// The offset of the colon between the minute and the second of a time in the extended format.
const SECOND_COLON_OFFSET: usize = 16;

/// The separator between the year, the month and the day.
const DASH: u8 = b'-';

/// The separator between the hour, the minute and the second of a time in the extended format.
const COLON: u8 = b':';

/// The separator between the date and the time that ISO 8601 specifies.
const TIME_SEPARATOR: u8 = b'T';

/// The separator between the date and the time that RFC 3339 also allows.
const TIME_SEPARATOR_SPACE: u8 = b' ';

/// The byte that the vector of a text shorter than 16 bytes is padded with.
const PADDING: u8 = b'0';

/// The first month of a year.
const FIRST_MONTH: u8 = 1;

/// The last month of a year.
const LAST_MONTH: u8 = 12;

/// The first day of a month.
const FIRST_DAY: u8 = 1;

/// The last day of the longest months, with the shorter months checked by Python when it builds the datetime.
const LAST_DAY: u8 = 31;

/// The last hour of a day.
const LAST_HOUR: u8 = 23;

/// The last minute of an hour.
const LAST_MINUTE: u8 = 59;

/// The last second of a minute, with leap seconds not parsed, since Python does not represent them.
const LAST_SECOND: u8 = 59;

/// How many bits one byte of a vector has.
const BITS_PER_BYTE: usize = 8;

/// A mask of all the bits of the lowest byte of a vector.
const LOWEST_BYTE_MASK: u128 = 0xFF;

/// The value of the first digit of a pair of digits.
const TENS: u8 = 10;

/// The value of the first pair of digits of a year.
const CENTURY: u16 = 100;

/// The fractions of a second of every parsed time, which none of the layouts has.
const NO_MICROSECONDS: u32 = 0;

/// The positions of the digits of the first 16 bytes of a layout.
struct DigitPositions {
    /// The mask of the digits, with all bits of a byte set for a digit and none for a separator.
    bytes: [u8; VECTOR_LEN],

    /// The same mask with one bit per byte, in the order of the bits of an SSE2 byte movemask.
    bits: i32,
}

/// The positions of the digits of a date, with the padding counted as digits.
const DATE_DIGITS: DigitPositions = digit_positions(&[FIRST_DASH_OFFSET, SECOND_DASH_OFFSET]);

/// The positions of the digits of a date and a time in the basic format.
const BASIC_DIGITS: DigitPositions = digit_positions(&[FIRST_DASH_OFFSET, SECOND_DASH_OFFSET, TIME_SEPARATOR_OFFSET]);

/// The positions of the digits of a date and a time in the extended format.
const EXTENDED_DIGITS: DigitPositions =
    digit_positions(&[FIRST_DASH_OFFSET, SECOND_DASH_OFFSET, TIME_SEPARATOR_OFFSET, MINUTE_COLON_OFFSET]);

/// Returns the digit positions of a vector whose every byte other than the given separators is a digit.
const fn digit_positions(separators: &[usize]) -> DigitPositions {
    let mut separator_bytes: u128 = 0;
    let mut separator_bits: i32 = 0;
    let mut remaining = separators;

    // A const function cannot iterate over a slice, so the separators are taken off its front one by one.
    while let Some((separator, rest)) = remaining.split_first() {
        separator_bytes |= LOWEST_BYTE_MASK << (*separator * BITS_PER_BYTE);
        separator_bits |= 1 << *separator;
        remaining = rest;
    }

    DigitPositions {
        bytes: (!separator_bytes).to_le_bytes(),
        bits: ALL_BYTES_BITS & !separator_bits,
    }
}

/// The layouts of a date and a time that are parsed.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Layout {
    /// A date with no time.
    Date,

    /// A time with no separators between hours, minutes and seconds.
    Basic {
        /// Whether the time has seconds.
        has_seconds: bool,
    },

    /// A time with colons between hours, minutes and seconds.
    Extended {
        /// Whether the time has seconds.
        has_seconds: bool,
    },
}

impl Layout {
    /// Returns the layout of a text of a given length, if a text of that length can be in a parsed layout.
    const fn from_len(len: usize) -> Option<Self> {
        match len {
            DATE_LEN => Some(Self::Date),
            BASIC_MINUTES_LEN => Some(Self::Basic { has_seconds: false }),
            BASIC_SECONDS_LEN => Some(Self::Basic { has_seconds: true }),
            EXTENDED_MINUTES_LEN => Some(Self::Extended { has_seconds: false }),
            EXTENDED_SECONDS_LEN => Some(Self::Extended { has_seconds: true }),
            _ => None,
        }
    }

    /// Returns the positions of the digits of the first 16 bytes of a text of this layout.
    const fn digits(self) -> &'static DigitPositions {
        match self {
            Self::Date => &DATE_DIGITS,
            Self::Basic { .. } => &BASIC_DIGITS,
            Self::Extended { .. } => &EXTENDED_DIGITS,
        }
    }
}

/// The two-digit fields of the first 16 bytes of a text, each the value of its pair of digits.
struct VectorFields {
    /// The first two digits of the year.
    century: u8,

    /// The last two digits of the year.
    year_of_century: u8,

    /// The month, 1 to 12 if the text is valid.
    month: u8,

    /// The day of the month.
    day: u8,

    /// The hour, zero for a date with no time.
    hour: u8,

    /// The minute of a time in the basic format.
    basic_minute: u8,

    /// The minute of a time in the extended format.
    extended_minute: u8,
}

/// Returns the value of the two digits at an offset of a text, if both are digits.
fn two_digits(bytes: &[u8], offset: usize) -> Option<u8> {
    let first = bytes.get(offset)?.checked_sub(PADDING)?;
    let second = bytes.get(offset + 1)?.checked_sub(PADDING)?;

    // A byte below the digit zero failed the subtraction above, so only the upper bound is left.
    if first > LAST_DIGIT || second > LAST_DIGIT {
        return None;
    }

    Some(first * TENS + second)
}

/// Converts the first 16 bytes of a text with SSE2, which every `x86_64` processor has.
#[cfg(target_feature = "sse2")]
fn vector_fields(vector: [u8; VECTOR_LEN], digits: &DigitPositions) -> Option<VectorFields> {
    use safe_arch::{
        add_i8_m128i, bitand_m128i, byte_shr_imm_u128_m128i, cmp_eq_mask_i8_m128i, m128i, max_u8_m128i, move_mask_i8_m128i,
        set_splat_i8_m128i, shl_imm_u16_m128i, sub_i8_m128i,
    };

    // Each byte minus the digit zero, which is 0 to 9 for a digit and above 9 for anything else,
    // since the subtraction wraps around for the bytes below the digit zero ..
    let text = m128i::from(vector);
    let zero = set_splat_i8_m128i(i8::try_from(PADDING).ok()?);
    let values = sub_i8_m128i(text, zero);
    let nine = set_splat_i8_m128i(i8::try_from(LAST_DIGIT).ok()?);
    let largest = max_u8_m128i(values, nine);
    let is_digit = cmp_eq_mask_i8_m128i(largest, nine);

    // .. every digit position of the layout has to have a digit ..
    let found_bits = move_mask_i8_m128i(is_digit);
    if found_bits & digits.bits != digits.bits {
        return None;
    }

    // .. the separators become zero, so that the shifts below move nothing but digits between bytes ..
    let digit_mask = m128i::from(digits.bytes);
    let values = bitand_m128i(values, digit_mask);

    // .. each digit times ten is the digit shifted by three plus the digit shifted by one, and no byte
    // overflows into the next one because a digit times eight is at most 72 ..
    let times_eight = shl_imm_u16_m128i::<3>(values);
    let times_two = shl_imm_u16_m128i::<1>(values);
    let tens = add_i8_m128i(times_eight, times_two);

    // .. and each byte plus the byte after it is the value of the pair of digits that begins at it.
    let next = byte_shr_imm_u128_m128i::<1>(values);
    let pairs = add_i8_m128i(tens, next);
    let pairs = <[u8; VECTOR_LEN]>::from(pairs);

    Some(VectorFields {
        century: *pairs.get(CENTURY_OFFSET)?,
        year_of_century: *pairs.get(YEAR_OF_CENTURY_OFFSET)?,
        month: *pairs.get(MONTH_OFFSET)?,
        day: *pairs.get(DAY_OFFSET)?,
        hour: *pairs.get(HOUR_OFFSET)?,
        basic_minute: *pairs.get(BASIC_MINUTE_OFFSET)?,
        extended_minute: *pairs.get(EXTENDED_MINUTE_OFFSET)?,
    })
}

/// Converts the first 16 bytes of a text one pair of digits at a time.
#[cfg(not(target_feature = "sse2"))]
fn vector_fields(vector: [u8; VECTOR_LEN], digits: &DigitPositions) -> Option<VectorFields> {
    // Every digit position of the layout has to have a digit ..
    for (byte, digit_mask) in vector.iter().zip(digits.bytes.iter()) {
        if *digit_mask != 0 && !byte.is_ascii_digit() {
            return None;
        }
    }

    // .. and the positions of a pair that the layout does not have are padding or separators, which are never read.
    Some(VectorFields {
        century: two_digits(&vector, CENTURY_OFFSET)?,
        year_of_century: two_digits(&vector, YEAR_OF_CENTURY_OFFSET)?,
        month: two_digits(&vector, MONTH_OFFSET)?,
        day: two_digits(&vector, DAY_OFFSET)?,
        hour: two_digits(&vector, HOUR_OFFSET).unwrap_or(0),
        basic_minute: two_digits(&vector, BASIC_MINUTE_OFFSET).unwrap_or(0),
        extended_minute: two_digits(&vector, EXTENDED_MINUTE_OFFSET).unwrap_or(0),
    })
}

/// The fields of a parsed date and time.
pub(crate) struct Fields {
    /// The year, 0 to 9999.
    pub(crate) year: u16,

    /// The month, 1 to 12.
    pub(crate) month: u8,

    /// The day of the month, 1 to 31.
    pub(crate) day: u8,

    /// The hour, 0 to 23.
    pub(crate) hour: u8,

    /// The minute, 0 to 59.
    pub(crate) minute: u8,

    /// The second, 0 to 59.
    pub(crate) second: u8,
}

/// Returns the fields of a text in one of the parsed layouts.
pub(crate) fn parse_fields(bytes: &[u8]) -> Option<Fields> {
    let layout = Layout::from_len(bytes.len())?;

    // The separators of the date, which every layout has ..
    if bytes.get(FIRST_DASH_OFFSET) != Some(&DASH) || bytes.get(SECOND_DASH_OFFSET) != Some(&DASH) {
        return None;
    }

    // .. the separator of the date and the time, which is a letter T or a space ..
    if layout != Layout::Date {
        let separator = bytes.get(TIME_SEPARATOR_OFFSET)?;
        if *separator != TIME_SEPARATOR && *separator != TIME_SEPARATOR_SPACE {
            return None;
        }
    }

    // .. the colons of a time in the extended format ..
    if let Layout::Extended { has_seconds } = layout {
        if bytes.get(MINUTE_COLON_OFFSET) != Some(&COLON) {
            return None;
        }
        if has_seconds && bytes.get(SECOND_COLON_OFFSET) != Some(&COLON) {
            return None;
        }
    }

    // .. the first 16 bytes, with a shorter text padded by digits that no field of its layout reads ..
    let mut vector = [PADDING; VECTOR_LEN];
    let prefix_len = bytes.len().min(VECTOR_LEN);
    vector.get_mut(..prefix_len)?.copy_from_slice(bytes.get(..prefix_len)?);
    let vector_fields = vector_fields(vector, layout.digits())?;

    // .. the fields of the time that this layout has, the seconds past the first 16 bytes read one pair at a time ..
    let (hour, minute, second) = match layout {
        Layout::Date => (0, 0, 0),
        Layout::Basic { has_seconds } => {
            let second = if has_seconds { two_digits(bytes, BASIC_SECOND_OFFSET)? } else { 0 };
            (vector_fields.hour, vector_fields.basic_minute, second)
        }
        Layout::Extended { has_seconds } => {
            let second = if has_seconds {
                two_digits(bytes, EXTENDED_SECOND_OFFSET)?
            } else {
                0
            };
            (vector_fields.hour, vector_fields.extended_minute, second)
        }
    };

    // .. and the bounds of each field, with the days of each month checked by Python when it builds the datetime.
    let month = vector_fields.month;
    let day = vector_fields.day;
    if !(FIRST_MONTH..=LAST_MONTH).contains(&month) || !(FIRST_DAY..=LAST_DAY).contains(&day) {
        return None;
    }
    if hour > LAST_HOUR || minute > LAST_MINUTE || second > LAST_SECOND {
        return None;
    }

    let century = u16::from(vector_fields.century) * CENTURY;
    let year = century + u16::from(vector_fields.year_of_century);

    Some(Fields {
        year,
        month,
        day,
        hour,
        minute,
        second,
    })
}

/// Parses an ISO 8601 date, or a date and a time with no fractions of a second and no offset, into a naive datetime.
///
/// Returns None for a text in any other layout and for a date that does not exist, e.g. February 30.
#[pyfunction]
pub fn parse_iso_datetime<'py>(py: Python<'py>, value: &str) -> Option<Bound<'py, PyDateTime>> {
    datetime_from_text(py, value)
}

/// Returns the naive datetime of a text in one of the parsed layouts, or None for a text in any other layout
/// and for a date that does not exist.
pub(crate) fn datetime_from_text<'py>(py: Python<'py>, value: &str) -> Option<Bound<'py, PyDateTime>> {
    let fields = parse_fields(value.as_bytes())?;

    // A date that does not exist is left to the parser of the caller, which reports it.
    PyDateTime::new(
        py,
        i32::from(fields.year),
        fields.month,
        fields.day,
        fields.hour,
        fields.minute,
        fields.second,
        NO_MICROSECONDS,
        None,
    )
    .ok()
}

#[cfg(test)]
#[path = "iso_datetime_tests.rs"]
mod tests;
