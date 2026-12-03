//! Kafka engine of the Zato server worker.
//!
//! Runs the consumers of Kafka channels and the producers of outgoing Kafka connections on a Tokio runtime
//! inside the worker process, and hands their events to the gevent greenlets of the worker through an eventfd.

pub mod config;
pub mod consumer;
pub mod context;
pub mod engine;
pub mod events;
pub mod producer;

use pyo3::prelude::*;

/// `PyO3` module initializer.
///
/// Registers the Kafka engine class exported to Python.
#[pymodule]
fn zato_kafka_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<engine::KafkaEngine>()?;
    Ok(())
}
