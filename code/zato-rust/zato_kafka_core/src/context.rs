//! The rdkafka client context of the Kafka engine, which hands the log entries of librdkafka to the worker.

use std::sync::Arc;

use rdkafka::client::ClientContext;
use rdkafka::config::RDKafkaLogLevel;
use rdkafka::consumer::ConsumerContext;
use rdkafka::error::KafkaError;

use crate::events::{EventQueue, LogLevel};

/// The context of every consumer and producer of the engine.
pub struct EngineContext {

    /// The queue that the log entries of librdkafka are handed to the worker through.
    events: Arc<EventQueue>,
}

impl EngineContext {

    /// Creates the context of one consumer or producer.
    #[must_use]
    pub const fn new(events: Arc<EventQueue>) -> Self {
        Self { events }
    }
}

impl ClientContext for EngineContext {
    fn log(&self, level: RDKafkaLogLevel, facility: &str, log_message: &str) {
        let level = match level {
            RDKafkaLogLevel::Emerg | RDKafkaLogLevel::Alert | RDKafkaLogLevel::Critical | RDKafkaLogLevel::Error => LogLevel::Error,
            RDKafkaLogLevel::Warning => LogLevel::Warning,
            RDKafkaLogLevel::Notice | RDKafkaLogLevel::Info => LogLevel::Info,
            RDKafkaLogLevel::Debug => LogLevel::Debug,
        };

        self.events.log(level, format!("librdkafka: {facility} {log_message}"));
    }

    fn error(&self, error: KafkaError, reason: &str) {
        self.events.log(LogLevel::Error, format!("librdkafka: {error}: {reason}"));
    }
}

impl ConsumerContext for EngineContext {}
