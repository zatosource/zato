//! Tests of the parsing of ISO 8601 dates and times of a fixed layout.

use super::parse_fields;

/// Returns the fields of a parsed text as a tuple, or None if the text is not parsed.
fn parsed(text: &str) -> Option<(u16, u8, u8, u8, u8, u8)> {
    let fields = parse_fields(text.as_bytes())?;
    Some((fields.year, fields.month, fields.day, fields.hour, fields.minute, fields.second))
}

#[test]
fn parses_date() {
    assert_eq!(parsed("2026-11-30"), Some((2026, 11, 30, 0, 0, 0)));
}

#[test]
fn parses_extended_time_with_seconds() {
    assert_eq!(parsed("2026-11-30T06:45:59"), Some((2026, 11, 30, 6, 45, 59)));
    assert_eq!(parsed("1999-01-01 23:59:01"), Some((1999, 1, 1, 23, 59, 1)));
}

#[test]
fn parses_extended_time_without_seconds() {
    assert_eq!(parsed("2026-11-30T06:45"), Some((2026, 11, 30, 6, 45, 0)));
}

#[test]
fn parses_basic_time() {
    assert_eq!(parsed("2022-01-11T1250"), Some((2022, 1, 11, 12, 50, 0)));
    assert_eq!(parsed("2022-01-11T125037"), Some((2022, 1, 11, 12, 50, 37)));
}

#[test]
fn rejects_other_layouts() {
    assert_eq!(parsed("2026-11-30T06:45:59.123456"), None);
    assert_eq!(parsed("2026-11-30T06:45:59Z"), None);
    assert_eq!(parsed("20261130"), None);
    assert_eq!(parsed("Nov 30 2026"), None);
    assert_eq!(parsed(""), None);
}

#[test]
fn rejects_wrong_separators() {
    assert_eq!(parsed("2026/11/30"), None);
    assert_eq!(parsed("2026-11-30X06:45:59"), None);
    assert_eq!(parsed("2026-11-30T06-45-59"), None);
}

#[test]
fn rejects_non_digits() {
    assert_eq!(parsed("2O26-11-30"), None);
    assert_eq!(parsed("2026-11-30T06:4a:59"), None);
    assert_eq!(parsed("2026-11-30T06:45:5/"), None);
    assert_eq!(parsed("2026-1\u{1}-30"), None);
}

#[test]
fn rejects_out_of_range_fields() {
    assert_eq!(parsed("2026-13-30"), None);
    assert_eq!(parsed("2026-00-30"), None);
    assert_eq!(parsed("2026-11-00"), None);
    assert_eq!(parsed("2026-11-32"), None);
    assert_eq!(parsed("2026-11-30T24:00:00"), None);
    assert_eq!(parsed("2026-11-30T06:60:00"), None);
    assert_eq!(parsed("2026-11-30T06:45:60"), None);
}

#[test]
fn parses_every_digit_in_every_position() {
    for digit in 0..=9_u8 {
        let character = char::from(b'0' + digit);
        let text = format!("1{character}{character}{character}-0{character}-1{character}T0{character}:1{character}:2{character}");
        let expected_year = 1000 + u16::from(digit) * 111;
        let expected = (expected_year, digit, 10 + digit, digit, 10 + digit, 20 + digit);

        // Month zero and day ten to nineteen are the only values of this text outside of the bounds.
        if digit == 0 {
            assert_eq!(parsed(&text), None);
        } else {
            assert_eq!(parsed(&text), Some(expected));
        }
    }
}
