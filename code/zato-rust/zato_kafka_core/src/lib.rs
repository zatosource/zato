//! Kafka engine of the Zato server worker.
//!
//! Runs the consumers of Kafka channels and the producers of outgoing Kafka connections on a Tokio runtime
//! inside the worker process, and hands their events to the gevent greenlets of the worker through an eventfd.

/// The configuration of channels and outgoing connections, and the rdkafka client configuration built from it.
pub mod config;

/// The consume loop of one Kafka channel.
pub mod consumer;

/// The rdkafka client context, which hands the log entries of librdkafka to the worker.
pub mod context;

/// The `KafkaEngine` class exposed to Python.
pub mod engine;

/// The events that the engine hands to the worker, and the eventfd that wakes the worker.
pub mod events;

/// The producers of outgoing connections.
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
