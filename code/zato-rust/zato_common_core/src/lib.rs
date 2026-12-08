//! Core utilities shared across all Zato Rust crates.

/// Parsing of ISO 8601 dates and times of a fixed layout, with SSE2 on `x86_64`.
pub mod iso_datetime;

/// Building of Zato models from the dicts of service input, with their validation.
pub mod marshal;

/// Encoding of the pull responses and push bodies of pub/sub into JSON with the GIL released.
pub mod json;

/// Building of the messages that pulls of pub/sub hand out.
pub mod pulled_messages;

/// The subscriber and topic pairs of every pub/sub subscription in the configuration database.
pub mod pubsub_subscription_list;

/// The response of one invocation of a service, with its payload, status, headers and content type.
pub mod response;

/// Extraction of the words of audit log payloads that the free-text search indexes.
pub mod search_text;

/// Time-related helpers (UTC clock, datetime conversions).
pub mod time;

use pyo3::prelude::*;

/// `PyO3` module initializer - registers all `#[pyfunction]`s exported by this crate.
#[pymodule]
fn zato_common_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<marshal::context::MarshalContext>()?;
    module.add_class::<marshal::plan::ModelPlan>()?;
    module.add_class::<pulled_messages::PulledMessageBuilder>()?;
    module.add_class::<pubsub_subscription_list::SubscriptionList>()?;
    module.add_class::<response::Response>()?;
    module.add_function(wrap_pyfunction!(response::types::configure_response_types, module)?)?;
    module.add_function(wrap_pyfunction!(json::encode_pull_response, module)?)?;
    module.add_function(wrap_pyfunction!(json::escape_push_payload, module)?)?;
    module.add_function(wrap_pyfunction!(json::encode_push_envelope_parts, module)?)?;
    module.add_function(wrap_pyfunction!(search_text::extract_search_text, module)?)?;
    module.add_function(wrap_pyfunction!(time::utc_now, module)?)?;
    module.add_function(wrap_pyfunction!(iso_datetime::parse_iso_datetime, module)?)?;
    Ok(())
}
