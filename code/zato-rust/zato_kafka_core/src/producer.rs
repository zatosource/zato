//! The producers of outgoing Kafka connections - the sends that the services of a worker invoke and the pings.

use std::sync::Arc;
use std::time::Duration;

use pyo3::FromPyObject;
use rdkafka::message::{Header, OwnedHeaders};
use rdkafka::producer::{FutureProducer, FutureRecord, Producer};
use rdkafka::util::Timeout;

use crate::config::{OutgoingConfig, build_producer_config};
use crate::context::EngineContext;
use crate::events::{EventQueue, SendOutcome};

/// How long a ping waits for cluster metadata.
const PING_TIMEOUT: Duration = Duration::from_secs(5);

/// The producer of one outgoing connection.
pub type EngineProducer = FutureProducer<EngineContext>;

// ################################################################################################################################

/// What one send asks an outgoing connection to publish.
#[derive(FromPyObject)]
#[pyo3(from_item_all)]
pub struct SendRequest {

    /// The name of the outgoing connection that publishes the message.
    pub conn_name: String,

    /// The payload of the message, empty for a tombstone.
    pub data: Vec<u8>,

    /// The message key, which decides the partition when none is given.
    pub key: Option<Vec<u8>>,

    /// The message headers as name and value pairs.
    pub headers: Vec<(String, Vec<u8>)>,

    /// The partition to publish to, letting Kafka choose when `None`.
    pub partition: Option<i32>,

    /// Whether the message is a tombstone, i.e. a key with no value.
    pub is_tombstone: bool,
}

// ################################################################################################################################

/// Builds the producer of an outgoing connection from its producer options.
///
/// # Errors
///
/// Returns the error text when librdkafka rejects the configuration.
pub fn create_producer(config: &OutgoingConfig, events: &Arc<EventQueue>) -> Result<EngineProducer, String> {
    let client_config = build_producer_config(config, events);
    let context = EngineContext::new(Arc::clone(events));

    client_config
        .create_with_context(context)
        .map_err(|err| format!("Failed to create Kafka producer: {err}"))
}

/// Publishes a single message through the producer of an outgoing connection and waits for its delivery report.
///
/// # Errors
///
/// Returns the error text when the delivery report says the send failed.
pub async fn publish_message(producer: &EngineProducer, config: &OutgoingConfig, request: SendRequest) -> Result<SendOutcome, String> {
    let mut headers = OwnedHeaders::new_with_capacity(request.headers.len());
    for (name, value) in &request.headers {
        headers = headers.insert(Header {
            key: name,
            value: Some(value.as_slice()),
        });
    }

    let mut record: FutureRecord<'_, [u8], [u8]> = FutureRecord::to(&config.topic).headers(headers);

    if let Some(key) = request.key.as_deref() {
        record = record.key(key);
    }

    if let Some(partition) = request.partition {
        record = record.partition(partition);
    }

    // A tombstone has no payload at all, which is what tells Kafka to compact the key away
    if !request.is_tombstone {
        record = record.payload(&request.data);
    }

    // The timeout here only covers waiting for room in the local queue, the delivery
    // itself is bounded by message.timeout.ms set on the producer
    let send_timeout = Duration::from_secs(config.send_timeout);

    let delivery = producer
        .send(record, Timeout::After(send_timeout))
        .await
        .map_err(|(err, _)| format!("Kafka send failed: {err}"))?;

    Ok(SendOutcome {
        partition: delivery.partition,
        offset: delivery.offset,
    })
}

/// Pings a Kafka broker by fetching cluster metadata through the producer of an outgoing connection.
///
/// The fetch blocks the calling thread until the broker responds or the wait elapses.
///
/// # Errors
///
/// Returns the error text when the metadata fetch fails.
pub fn ping(producer: &EngineProducer) -> Result<(), String> {
    producer
        .client()
        .fetch_metadata(None, PING_TIMEOUT)
        .map(|_| ())
        .map_err(|err| format!("Kafka metadata fetch failed: {err}"))
}

/// Waits until the messages that a producer has queued are delivered or the wait elapses.
///
/// # Errors
///
/// Returns the error text when some messages are still queued after the wait.
pub fn flush(producer: &EngineProducer, wait: Duration) -> Result<(), String> {
    producer.flush(Timeout::After(wait)).map_err(|err| err.to_string())
}
