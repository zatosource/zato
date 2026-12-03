//! The consume loop of one Kafka channel.
//!
//! The loop hands every consumed message to the worker as an event. It never stores an offset on its own -
//! the worker commits each message once the service invocation, a DLQ move or a skip resolved it.

use std::fmt::Display;
use std::sync::Arc;
use std::time::{Duration, Instant};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as BASE64;
use rdkafka::consumer::{CommitMode, Consumer, StreamConsumer};
use rdkafka::error::KafkaError;
use rdkafka::message::{BorrowedMessage, Headers};
use rdkafka::types::RDKafkaErrorCode;
use rdkafka::{Message, TopicPartitionList};
use tokio_util::sync::CancellationToken;

use crate::config::{ChannelConfig, build_consumer_config};
use crate::context::EngineContext;
use crate::events::{Event, EventQueue, LogLevel, ReceivedMessage};

/// Header with the message key when it is valid UTF-8.
const HEADER_KEY: &str = "kafka.key";

/// Header with the topic the message came from.
const HEADER_TOPIC: &str = "kafka.topic";

/// Header with the partition the message came from.
const HEADER_PARTITION: &str = "kafka.partition";

/// Header with the offset of the message in its partition.
const HEADER_OFFSET: &str = "kafka.offset";

/// Header with the message timestamp in milliseconds since the Unix epoch, empty when Kafka has none.
const HEADER_TIMESTAMP: &str = "kafka.timestamp";

/// Header telling whether the message is a tombstone, i.e. a key with no value.
const HEADER_IS_TOMBSTONE: &str = "kafka.is_tombstone";

/// Suffix of the name of a header whose value is not valid UTF-8 and is base64-encoded.
const B64_SUFFIX: &str = ".b64";

/// How long a consumer waits before trying the broker again after a failure.
const RECONNECT_WAIT: Duration = Duration::from_secs(5);

/// How long a consumer waits after one receive error before polling again.
const RECEIVE_ERROR_WAIT: Duration = Duration::from_secs(1);

/// The consumer of one channel.
type ChannelConsumer = StreamConsumer<EngineContext>;

// ################################################################################################################################

/// A request of the worker to mark one message of a channel as resolved.
#[derive(Debug)]
pub struct CommitRequest {
    /// Topic the message came from.
    pub topic: String,

    /// Partition the message came from.
    pub partition: i32,

    /// Offset of the message itself, the consumer stores the one after it.
    pub offset: i64,
}

/// Sender half of the commit queue of one channel.
pub type CommitSender = tokio::sync::mpsc::UnboundedSender<CommitRequest>;

/// Receiver half of the commit queue of one channel.
pub type CommitReceiver = tokio::sync::mpsc::UnboundedReceiver<CommitRequest>;

/// What one consume loop works with.
pub struct ConsumeTask {
    /// The configuration of the channel.
    pub config: ChannelConfig,

    /// The queue that consumed messages and log entries are handed to the worker through.
    pub events: Arc<EventQueue>,

    /// Cancelled when the channel is edited or deleted, or when the engine stops.
    pub cancel: CancellationToken,

    /// The commits of the messages that the worker resolved.
    pub commits: CommitReceiver,
}

// ################################################################################################################################

/// The run of failures of one consumer, from its first failure to its next success.
///
/// The first failure is logged as a warning, the failures that follow it as debug entries,
/// and the end of the outage with its duration.
struct OutageLog {
    /// What the log entries name, i.e. the consumer of a channel.
    component: String,

    /// When the current run of failures began, or `None` while the consumer succeeds.
    failed_at: Option<Instant>,
}

impl OutageLog {
    /// Creates the log of a consumer that has not failed yet.
    const fn new(component: String) -> Self {
        Self {
            component,
            failed_at: None,
        }
    }

    /// Records an operation that failed, the first failure of a run marking the beginning of the outage.
    fn on_failure(&mut self, events: &EventQueue, error: &dyn Display) {
        // A failure within a run that is logged already adds nothing that an operator acts on
        if self.failed_at.is_some() {
            events.log(LogLevel::Debug, format!("{} failed again: {error}", self.component));
        } else {
            self.failed_at = Some(Instant::now());
            events.log(
                LogLevel::Warning,
                format!("{} failed, retrying until it completes: {error}", self.component),
            );
        }
    }

    /// Records an operation that succeeded, logging how long the consumer took to resume if it was failing.
    fn on_success(&mut self, events: &EventQueue) {
        // Only the end of a run of failures is logged, a success that follows another one is not
        if let Some(failed_at) = self.failed_at.take() {
            let elapsed = failed_at.elapsed();
            events.log(LogLevel::Info, format!("{} resumed after {elapsed:?}", self.component));
        }
    }
}

// ################################################################################################################################

/// Appends one header to the list, base64-encoding a value that is not valid UTF-8.
fn push_header(headers: &mut Vec<(String, String)>, name: &str, value: Option<&[u8]>) {
    let Some(bytes) = value else {
        headers.push((name.to_owned(), String::new()));
        return;
    };

    match std::str::from_utf8(bytes) {
        Ok(text) => headers.push((name.to_owned(), text.to_owned())),
        Err(_) => {
            // The suffix tells the service the value had to be encoded
            headers.push((format!("{name}{B64_SUFFIX}"), BASE64.encode(bytes)));
        }
    }
}

/// Builds the event of one consumed message, with its headers and metadata.
///
/// A tombstone is handed over with no payload rather than skipped, because storing its offset here
/// would commit past earlier messages still in flight in the worker.
fn build_received(channel_id: u64, message: &BorrowedMessage<'_>) -> ReceivedMessage {
    let mut headers = Vec::new();

    if let Some(message_headers) = message.headers() {
        for header in message_headers.iter() {
            push_header(&mut headers, header.key, header.value);
        }
    }

    if let Some(key) = message.key() {
        push_header(&mut headers, HEADER_KEY, Some(key));
    }

    let topic = message.topic().to_owned();
    let partition = message.partition();
    let offset = message.offset();
    let payload = message.payload().map(<[u8]>::to_vec);
    let timestamp = message.timestamp().to_millis().map(|millis| millis.to_string()).unwrap_or_default();
    let is_tombstone = payload.is_none();

    headers.push((HEADER_TOPIC.to_owned(), topic.clone()));
    headers.push((HEADER_PARTITION.to_owned(), partition.to_string()));
    headers.push((HEADER_OFFSET.to_owned(), offset.to_string()));
    headers.push((HEADER_TIMESTAMP.to_owned(), timestamp));
    headers.push((HEADER_IS_TOMBSTONE.to_owned(), is_tombstone.to_string()));

    ReceivedMessage {
        channel_id,
        topic,
        partition,
        offset,
        payload,
        headers,
    }
}

// ################################################################################################################################

/// Tracks how many messages a consumer handed to the worker and whether its partitions are paused.
struct InFlight {
    /// Messages handed to the worker and not yet resolved by a commit.
    count: u64,

    /// Whether the assigned partitions are paused because the count hit the limit.
    is_paused: bool,

    /// The count at which partitions pause.
    limit: u64,
}

impl InFlight {
    /// Starts tracking with nothing in flight.
    const fn new(limit: u64) -> Self {
        Self {
            count: 0,
            is_paused: false,
            limit,
        }
    }

    /// Records one more message in flight and says whether the partitions are to be paused now.
    ///
    /// Partitions assigned since the last pause arrive unpaused, so this says yes for every
    /// message at or above the limit rather than only for the first one.
    const fn record_forwarded(&mut self) -> bool {
        self.count = self.count.saturating_add(1);
        self.count >= self.limit
    }

    /// Records one message as resolved and says whether the partitions are to be resumed now.
    ///
    /// They are resumed only once they were paused and the count has dropped below the limit again.
    const fn record_committed(&mut self) -> bool {
        self.count = self.count.saturating_sub(1);
        self.is_paused && self.count < self.limit
    }

    /// Records one more message in flight and pauses the partitions once the limit is reached.
    fn on_forwarded(&mut self, consumer: &ChannelConsumer, events: &EventQueue, channel_name: &str) {
        if !self.record_forwarded() {
            return;
        }

        match consumer.assignment() {
            Ok(assignment) => {
                if let Err(err) = consumer.pause(&assignment) {
                    events.log(
                        LogLevel::Warning,
                        format!("Kafka consumer `{channel_name}`: cannot pause partitions: {err}"),
                    );
                } else if !self.is_paused {
                    events.log(
                        LogLevel::Info,
                        format!("Kafka consumer `{channel_name}`: {} messages in flight, pausing", self.count),
                    );
                }
                self.is_paused = true;
            }
            Err(err) => events.log(
                LogLevel::Warning,
                format!("Kafka consumer `{channel_name}`: cannot read assignment: {err}"),
            ),
        }
    }

    /// Records one message as resolved and resumes the partitions once below the limit.
    fn on_committed(&mut self, consumer: &ChannelConsumer, events: &EventQueue, channel_name: &str) {
        if !self.record_committed() {
            return;
        }

        match consumer.assignment() {
            Ok(assignment) => {
                if let Err(err) = consumer.resume(&assignment) {
                    events.log(
                        LogLevel::Warning,
                        format!("Kafka consumer `{channel_name}`: cannot resume partitions: {err}"),
                    );
                } else {
                    events.log(
                        LogLevel::Info,
                        format!("Kafka consumer `{channel_name}`: {} messages in flight, resuming", self.count),
                    );
                    self.is_paused = false;
                }
            }
            Err(err) => events.log(
                LogLevel::Warning,
                format!("Kafka consumer `{channel_name}`: cannot read assignment: {err}"),
            ),
        }
    }
}

// ################################################################################################################################

/// Whether a resolved message's partition is still among the ones this consumer has.
///
/// After a rebalance it may not be, and then the consumer that has the partition now is
/// the one to commit for it - storing the offset here would be storing it for nobody.
fn is_still_assigned(assignment: &TopicPartitionList, request: &CommitRequest) -> bool {
    assignment.find_partition(&request.topic, request.partition).is_some()
}

/// Stores the offset after a resolved message so the next auto-commit includes it.
///
/// An offset for a partition no longer assigned after a rebalance is dropped, because the
/// consumer that owns the partition now is the one that commits for it.
fn store_resolved_offset(consumer: &ChannelConsumer, events: &EventQueue, channel_name: &str, request: &CommitRequest) {
    let assignment = match consumer.assignment() {
        Ok(assignment) => assignment,
        Err(err) => {
            events.log(
                LogLevel::Warning,
                format!("Kafka consumer `{channel_name}`: cannot read assignment: {err}"),
            );
            return;
        }
    };

    if !is_still_assigned(&assignment, request) {
        events.log(
            LogLevel::Debug,
            format!(
                "Kafka consumer `{channel_name}`: partition {}/{} no longer assigned, dropping offset {}",
                request.topic, request.partition, request.offset
            ),
        );
        return;
    }

    // librdkafka itself stores offset + 1, the position to resume from, so the resolved message's own offset goes in
    if let Err(err) = consumer.store_offset(&request.topic, request.partition, request.offset) {
        events.log(
            LogLevel::Warning,
            format!(
                "Kafka consumer `{channel_name}`: cannot store offset {} for {}/{}: {err}",
                request.offset, request.topic, request.partition
            ),
        );
    }
}

/// Commits every resolved offset before the consumer closes.
///
/// The commits already queued are stored first, so a consumer that replaces this one
/// starts after the last resolved message.
fn commit_before_close(consumer: &ChannelConsumer, task: &mut ConsumeTask) {
    let channel_name = task.config.name.as_str();

    while let Ok(request) = task.commits.try_recv() {
        store_resolved_offset(consumer, &task.events, channel_name, &request);
    }

    // The commit waits for the broker, so the thread of the runtime is handed over to the other tasks meanwhile
    let result = tokio::task::block_in_place(|| consumer.commit_consumer_state(CommitMode::Sync));

    match result {
        // A consumer that resolved nothing since the last commit has nothing to commit
        Ok(()) | Err(KafkaError::ConsumerCommit(RDKafkaErrorCode::NoOffset)) => {}
        Err(err) => {
            task.events.log(
                LogLevel::Warning,
                format!("Kafka consumer `{channel_name}`: cannot commit before closing: {err}"),
            );
        }
    }
}

/// Waits before the consumer tries the broker again, unless it is cancelled meanwhile.
///
/// Returns `true` when the loop should go on, `false` when it was cancelled.
async fn wait_before_retry(cancel: &CancellationToken) -> bool {
    tokio::select! {
        () = cancel.cancelled() => false,
        () = tokio::time::sleep(RECONNECT_WAIT) => true,
    }
}

/// How one consumer stopped serving the channel.
enum ConsumerEnd {
    /// The channel was cancelled, and the loop exits.
    Cancelled,

    /// The consumer failed with an error that librdkafka does not recover from, and a new one is built.
    Rebuild,
}

/// Creates the consumer of the channel and subscribes it to the channel's topics.
fn subscribe(task: &ConsumeTask) -> Result<ChannelConsumer, KafkaError> {
    let client_config = build_consumer_config(&task.config, &task.events);
    let context = EngineContext::new(Arc::clone(&task.events));
    let consumer: ChannelConsumer = client_config.create_with_context(context)?;

    let mut topics = Vec::with_capacity(task.config.topics.len());
    for topic in &task.config.topics {
        topics.push(topic.as_str());
    }

    consumer.subscribe(&topics)?;
    Ok(consumer)
}

/// Serves the channel with one consumer until it is cancelled or fails with a fatal error.
async fn serve(consumer: &ChannelConsumer, task: &mut ConsumeTask, outage: &mut OutageLog) -> ConsumerEnd {
    let channel_id = task.config.id;

    // Every rebuilt consumer starts with nothing in flight - commits for messages the previous
    // one handed over still arrive and are stored, since they are valid positions for the group
    let mut in_flight = InFlight::new(task.config.max_in_flight);

    loop {
        tokio::select! {
            () = task.cancel.cancelled() => {
                return ConsumerEnd::Cancelled;
            }
            commit = task.commits.recv() => {
                if let Some(request) = commit {
                    store_resolved_offset(consumer, &task.events, &task.config.name, &request);
                    in_flight.on_committed(consumer, &task.events, &task.config.name);
                } else {
                    // The sender goes away only together with the channel, after the token was cancelled
                    return ConsumerEnd::Cancelled;
                }
            }
            result = consumer.recv() => {
                match result {
                    Ok(borrowed_message) => {
                        outage.on_success(&task.events);

                        let received = build_received(channel_id, &borrowed_message);
                        task.events.push(Event::Received(received));
                        in_flight.on_forwarded(consumer, &task.events, &task.config.name);
                    }
                    Err(err) => {
                        outage.on_failure(&task.events, &err);

                        // librdkafka reconnects to the brokers and rejoins the group by itself after any other error,
                        // and a rebuilt consumer would rejoin the group under the same static instance id
                        // and start the join over each time, so only a fatal error makes the consumer be rebuilt.
                        if let KafkaError::MessageConsumptionFatal(_) = err {
                            task.events.log(
                                LogLevel::Info,
                                format!("Kafka consumer `{}`: rebuilding after a fatal error", task.config.name),
                            );
                            return ConsumerEnd::Rebuild;
                        }
                        tokio::time::sleep(RECEIVE_ERROR_WAIT).await;
                    }
                }
            }
        }
    }
}

/// Runs the consume loop of one channel until the channel is cancelled.
///
/// A consumer that cannot be created or cannot subscribe is built again after a wait,
/// and one that fails with a fatal error is built again at once.
pub async fn consume_loop(mut task: ConsumeTask) {
    if task.config.topics.is_empty() {
        task.events.log(
            LogLevel::Warning,
            format!("Kafka consumer `{}` has no topics to consume from, stopping", task.config.name),
        );
        return;
    }

    // The failures of the consumer until the broker is available again are logged once for the whole outage
    let mut outage = OutageLog::new(format!("Kafka consumer `{}`", task.config.name));

    while !task.cancel.is_cancelled() {
        let consumer = match subscribe(&task) {
            Ok(consumer) => consumer,
            Err(err) => {
                outage.on_failure(&task.events, &err);
                if wait_before_retry(&task.cancel).await {
                    continue;
                }
                break;
            }
        };

        task.events.log(
            LogLevel::Info,
            format!(
                "Kafka consumer `{}` subscribed to `{}`",
                task.config.name,
                task.config.topics_text()
            ),
        );

        let end = serve(&consumer, &mut task, &mut outage).await;
        commit_before_close(&consumer, &mut task);

        match end {
            ConsumerEnd::Cancelled => break,
            ConsumerEnd::Rebuild => {}
        }
    }

    task.events
        .log(LogLevel::Info, format!("Kafka consumer `{}` stopped", task.config.name));
}

// ################################################################################################################################

#[cfg(test)]
mod tests {
    use super::*;

    /// A commit request for one position of a topic.
    fn commit_request(topic: &str, partition: i32, offset: i64) -> CommitRequest {
        CommitRequest {
            topic: topic.to_owned(),
            partition,
            offset,
        }
    }

    /// Looks a header up by name in the list `push_header` builds.
    fn header_value<'headers>(headers: &'headers [(String, String)], name: &str) -> Option<&'headers str> {
        headers.iter().find(|(key, _)| key == name).map(|(_, value)| value.as_str())
    }

    // Header encoding

    #[test]
    fn a_text_header_is_forwarded_as_it_is() {
        let mut headers = Vec::new();
        push_header(&mut headers, "tenant", Some(b"acme"));

        assert_eq!(header_value(&headers, "tenant"), Some("acme"));
        assert_eq!(headers.len(), 1);
    }

    #[test]
    fn a_header_that_is_not_text_is_encoded_and_renamed() {
        let mut headers = Vec::new();
        push_header(&mut headers, "digest", Some(&[0xff, 0x00, 0xfe]));

        // The service sees the suffix and knows to decode the value
        assert_eq!(header_value(&headers, "digest"), None);
        assert_eq!(header_value(&headers, "digest.b64"), Some("/wD+"));
    }

    #[test]
    fn a_header_without_a_value_is_an_empty_string() {
        let mut headers = Vec::new();
        push_header(&mut headers, "empty", None);

        assert_eq!(header_value(&headers, "empty"), Some(""));
    }

    #[test]
    fn an_empty_value_is_text_and_stays_under_its_own_name() {
        let mut headers = Vec::new();
        push_header(&mut headers, "blank", Some(b""));

        assert_eq!(header_value(&headers, "blank"), Some(""));
        assert_eq!(header_value(&headers, "blank.b64"), None);
    }

    // Offsets across a rebalance

    #[test]
    fn an_offset_for_a_partition_still_held_is_kept() {
        let mut assignment = TopicPartitionList::new();
        assignment.add_partition("orders", 0);
        assignment.add_partition("orders", 2);

        assert!(is_still_assigned(&assignment, &commit_request("orders", 0, 17)));
        assert!(is_still_assigned(&assignment, &commit_request("orders", 2, 3)));
    }

    #[test]
    fn an_offset_for_a_partition_that_moved_away_is_dropped() {
        let mut assignment = TopicPartitionList::new();
        assignment.add_partition("orders", 0);

        // The partition went to another consumer in a rebalance
        assert!(!is_still_assigned(&assignment, &commit_request("orders", 1, 17)));

        // And so did a whole topic
        assert!(!is_still_assigned(&assignment, &commit_request("invoices", 0, 17)));
    }

    #[test]
    fn an_offset_is_dropped_when_nothing_is_held_at_all() {
        let assignment = TopicPartitionList::new();

        assert!(!is_still_assigned(&assignment, &commit_request("orders", 0, 0)));
    }

    // In-flight limit

    #[test]
    fn partitions_pause_once_the_limit_is_reached() {
        let mut in_flight = InFlight::new(3);

        assert!(!in_flight.record_forwarded());
        assert!(!in_flight.record_forwarded());
        assert!(in_flight.record_forwarded());
        assert_eq!(in_flight.count, 3);
    }

    #[test]
    fn the_pause_is_repeated_for_every_message_above_the_limit() {
        let mut in_flight = InFlight::new(2);
        let _ = in_flight.record_forwarded();

        // Partitions assigned after the first pause arrive unpaused, so each message above the limit pauses again
        assert!(in_flight.record_forwarded());
        assert!(in_flight.record_forwarded());
        assert!(in_flight.record_forwarded());
    }

    #[test]
    fn partitions_resume_once_below_the_limit_and_only_if_they_were_paused() {
        let mut in_flight = InFlight::new(2);
        let _ = in_flight.record_forwarded();
        let _ = in_flight.record_forwarded();

        // Nothing was told to pause yet, so there is nothing to resume
        assert!(!in_flight.record_committed());

        in_flight.count = 2;
        in_flight.is_paused = true;

        assert!(in_flight.record_committed());
        assert_eq!(in_flight.count, 1);
    }

    #[test]
    fn a_commit_at_the_limit_does_not_resume() {
        let mut in_flight = InFlight::new(2);
        in_flight.count = 3;
        in_flight.is_paused = true;

        // Three down to two is still at the limit
        assert!(!in_flight.record_committed());
        assert!(in_flight.record_committed());
    }

    #[test]
    fn a_commit_with_nothing_in_flight_does_not_go_below_zero() {
        let mut in_flight = InFlight::new(2);

        assert!(!in_flight.record_committed());
        assert_eq!(in_flight.count, 0);
    }
}
