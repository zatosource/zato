//! `KafkaEngine`, the Tokio runtime that runs the Kafka channels and outgoing connections of one worker process.
//!
//! The consumers and producers run on the threads of the runtime and of librdkafka, without the GIL.
//! Everything that the worker is to act on arrives as an event on the queue, whose eventfd wakes
//! the greenlet that takes the events and dispatches them.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use foldhash::HashMap;
use parking_lot::Mutex;
use pyo3::exceptions::{PyOSError, PyRuntimeError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyTuple};
use tokio::runtime::{Handle, Runtime};
use tokio::task::JoinHandle;
use tokio_util::sync::CancellationToken;

use crate::config::{ChannelConfig, OutgoingConfig};
use crate::consumer::{CommitRequest, CommitSender, ConsumeTask, consume_loop};
use crate::events::{Event, EventQueue, LogLevel, ReceivedMessage};
use crate::producer::{EngineProducer, SendRequest, create_producer, flush, ping, publish_message};

/// How many threads the runtime polls the consumers and the sends on.
const WORKER_THREADS: usize = 2;

/// The name of the threads of the runtime.
const THREAD_NAME: &str = "zato-kafka";

/// The kind of the event of a consumed message.
const EVENT_RECEIVED: &str = "received";

/// The kind of the event of a completed send.
const EVENT_SEND_DONE: &str = "send_done";

/// The kind of the event of a completed ping.
const EVENT_PING_DONE: &str = "ping_done";

/// The kind of the event of a log entry.
const EVENT_LOG: &str = "log";

// ################################################################################################################################

/// The consume loop of one channel and what the engine reaches it through.
struct ChannelHandle {

    /// Cancelled when the channel is edited or deleted, or when the engine stops.
    cancel: CancellationToken,

    /// The commits of the messages that the worker resolved.
    commits: CommitSender,

    /// The task of the consume loop, which completes once the consumer committed and closed.
    task: JoinHandle<()>,
}

/// One outgoing connection and its producer.
struct OutgoingEntry {

    /// The configuration of the connection.
    config: Arc<OutgoingConfig>,

    /// The producer of the connection, `None` until one can be built from the configuration.
    producer: Option<Arc<EngineProducer>>,
}

/// The runtime that runs the Kafka channels and outgoing connections of one worker process.
#[pyclass(module = "zato_kafka_core", frozen)]
pub struct KafkaEngine {

    /// The events not yet taken by the worker.
    events: Arc<EventQueue>,

    /// The runtime, taken when the engine stops.
    runtime: Mutex<Option<Runtime>>,

    /// The handle that tasks are spawned on the runtime through.
    handle: Handle,

    /// Whether the engine was stopped, after which it accepts no work.
    is_stopped: AtomicBool,

    /// The running channels by their IDs.
    channels: Mutex<HashMap<u64, ChannelHandle>>,

    /// The outgoing connections by their names.
    outgoing: Mutex<HashMap<String, OutgoingEntry>>,
}

impl KafkaEngine {

    /// Fails when the engine was stopped.
    fn ensure_running(&self) -> PyResult<()> {
        if self.is_stopped.load(Ordering::Acquire) {
            return Err(PyRuntimeError::new_err("The Kafka engine is stopped"));
        }
        Ok(())
    }

    /// Starts the consume loop of a channel, replacing the one that already runs for its ID.
    fn start_channel(&self, config: ChannelConfig) -> PyResult<()> {
        self.ensure_running()?;

        let channel_id = config.id;
        let cancel = CancellationToken::new();
        let (commit_sender, commit_receiver) = tokio::sync::mpsc::unbounded_channel::<CommitRequest>();

        let task = ConsumeTask {
            config,
            events: Arc::clone(&self.events),
            cancel: cancel.clone(),
            commits: commit_receiver,
        };

        let mut channels = self.channels.lock();

        // The previous consumer is cancelled, and the new one starts only once the previous one committed
        // and closed, so the two never share the static member ID of the channel at the same time
        let previous_task = channels.remove(&channel_id).map(|previous| {
            previous.cancel.cancel();
            previous.task
        });

        let join_handle = self.handle.spawn(async move {
            if let Some(previous_task) = previous_task {
                previous_task.await.ok();
            }
            consume_loop(task).await;
        });

        let channel = ChannelHandle {
            cancel,
            commits: commit_sender,
            task: join_handle,
        };
        channels.insert(channel_id, channel);
        drop(channels);

        Ok(())
    }

    /// Stores the configuration of an outgoing connection and builds its producer, replacing any previous one.
    ///
    /// A connection whose producer cannot be built is stored without one, and the next send
    /// tries to build it again, so a corrected broker address or certificate takes effect.
    fn set_outgoing(&self, config: OutgoingConfig) -> PyResult<()> {
        self.ensure_running()?;

        let producer = match create_producer(&config, &self.events) {
            Ok(producer) => Some(Arc::new(producer)),
            Err(err) => {
                self.events
                    .log(LogLevel::Warning, format!("Kafka producer `{}` not created: {err}", config.name));
                None
            }
        };

        let entry = OutgoingEntry {
            config: Arc::new(config),
            producer,
        };

        let name = entry.config.name.clone();

        // A previous producer is released once the sends still using it complete
        let _ = self.outgoing.lock().insert(name, entry);

        Ok(())
    }

    /// Returns the configuration and the producer of an outgoing connection, building the producer when missing.
    fn producer_for(&self, conn_name: &str) -> Result<(Arc<OutgoingConfig>, Arc<EngineProducer>), String> {
        let mut outgoing = self.outgoing.lock();

        let entry = outgoing
            .get_mut(conn_name)
            .ok_or_else(|| format!("Unknown outgoing connection: {conn_name}"))?;

        let producer = if let Some(producer) = &entry.producer {
            Arc::clone(producer)
        } else {
            let producer = Arc::new(create_producer(&entry.config, &self.events)?);
            entry.producer = Some(Arc::clone(&producer));
            producer
        };

        let config = Arc::clone(&entry.config);
        drop(outgoing);

        Ok((config, producer))
    }

    /// Cancels every channel and waits until their consumers committed and closed, then flushes every producer.
    ///
    /// Returns whether everything completed before the deadline.
    fn shut_down(&self, runtime: &Runtime, deadline: Instant) -> bool {
        let channels = std::mem::take(&mut *self.channels.lock());
        let mut tasks = Vec::with_capacity(channels.len());

        for channel in channels.into_values() {
            channel.cancel.cancel();
            tasks.push(channel.task);
        }

        let mut is_complete = runtime.block_on(async move {
            let mut has_all_completed = true;
            let tokio_deadline = tokio::time::Instant::from_std(deadline);

            for task in tasks {
                if tokio::time::timeout_at(tokio_deadline, task).await.is_err() {
                    has_all_completed = false;
                }
            }

            has_all_completed
        });

        let outgoing = std::mem::take(&mut *self.outgoing.lock());

        for entry in outgoing.into_values() {
            let Some(producer) = entry.producer else {
                continue;
            };

            let remaining = deadline.saturating_duration_since(Instant::now());

            if let Err(err) = flush(&producer, remaining) {
                self.events.log(
                    LogLevel::Warning,
                    format!("Kafka producer `{}` not flushed: {err}", entry.config.name),
                );
                is_complete = false;
            }
        }

        is_complete
    }
}

#[pymethods]
impl KafkaEngine {

    /// Starts the runtime of the engine with nothing configured.
    #[new]
    fn new() -> PyResult<Self> {
        let events =
            EventQueue::new().map_err(|errno| PyOSError::new_err(format!("Could not create the eventfd of the Kafka engine: {errno}")))?;

        let runtime = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(WORKER_THREADS)
            .thread_name(THREAD_NAME)
            .enable_all()
            .build()
            .map_err(|err| PyOSError::new_err(format!("Could not start the runtime of the Kafka engine: {err}")))?;

        let handle = runtime.handle().clone();

        Ok(Self {
            events: Arc::new(events),
            runtime: Mutex::new(Some(runtime)),
            handle,
            is_stopped: AtomicBool::new(false),
            channels: Mutex::new(HashMap::default()),
            outgoing: Mutex::new(HashMap::default()),
        })
    }

    /// The descriptor that becomes readable when an event is queued.
    fn fileno(&self) -> i32 {
        self.events.fileno()
    }

    /// Starts consuming for a new channel.
    fn add_channel(&self, config: ChannelConfig) -> PyResult<()> {
        self.start_channel(config)
    }

    /// Replaces the configuration of a channel, its new consumer starting once the previous one closed.
    fn edit_channel(&self, config: ChannelConfig) -> PyResult<()> {
        self.start_channel(config)
    }

    /// Stops consuming for a channel, its consumer committing the resolved messages before it closes.
    fn delete_channel(&self, channel_id: u64) {
        let channel = self.channels.lock().remove(&channel_id);

        if let Some(channel) = channel {
            channel.cancel.cancel();
        }
    }

    /// Adds an outgoing connection and builds its producer.
    fn add_outgoing(&self, config: OutgoingConfig) -> PyResult<()> {
        self.set_outgoing(config)
    }

    /// Replaces the configuration of an outgoing connection and rebuilds its producer.
    fn edit_outgoing(&self, config: OutgoingConfig) -> PyResult<()> {
        self.set_outgoing(config)
    }

    /// Removes an outgoing connection, its producer released once the sends still using it complete.
    fn delete_outgoing(&self, name: &str) {
        let _ = self.outgoing.lock().remove(name);
    }

    /// Marks one message of a channel as resolved, so its offset is committed.
    fn commit(&self, channel_id: u64, topic: String, partition: i32, offset: i64) {
        let channels = self.channels.lock();

        // A channel deleted or edited meanwhile does not commit, and its message is delivered again
        if let Some(channel) = channels.get(&channel_id) {
            let request = CommitRequest { topic, partition, offset };

            // A closed queue means the consume loop ended, and the message is delivered again
            channel.commits.send(request).ok();
        }
    }

    /// Publishes one message through an outgoing connection, its outcome arriving as an event with the job ID.
    fn send(&self, job_id: u64, request: SendRequest) -> PyResult<()> {
        self.ensure_running()?;

        let (config, producer) = match self.producer_for(&request.conn_name) {
            Ok(found) => found,
            Err(err) => {
                self.events.push(Event::SendDone { job_id, result: Err(err) });
                return Ok(());
            }
        };

        let events = Arc::clone(&self.events);

        self.handle.spawn(async move {
            let result = publish_message(&producer, &config, request).await;
            events.push(Event::SendDone { job_id, result });
        });

        Ok(())
    }

    /// Pings the brokers of an outgoing connection, its outcome arriving as an event with the job ID.
    fn ping(&self, job_id: u64, conn_name: &str) -> PyResult<()> {
        self.ensure_running()?;

        let producer = match self.producer_for(conn_name) {
            Ok((_, producer)) => producer,
            Err(err) => {
                self.events.push(Event::PingDone { job_id, result: Err(err) });
                return Ok(());
            }
        };

        let events = Arc::clone(&self.events);

        // The metadata fetch blocks its thread, so it runs on the blocking pool of the runtime
        self.handle.spawn_blocking(move || {
            let result = ping(&producer);
            events.push(Event::PingDone { job_id, result });
        });

        Ok(())
    }

    /// Takes the events queued since the previous call, each a tuple whose first element names its kind.
    fn take_events<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let events = self
            .events
            .take_all()
            .map_err(|errno| PyOSError::new_err(format!("Could not read the eventfd of the Kafka engine: {errno}")))?;

        let out = PyList::empty(py);

        for event in events {
            out.append(build_event_tuple(py, event)?)?;
        }

        Ok(out)
    }

    /// Stops the engine and returns whether it stopped within the timeout, in seconds.
    ///
    /// Every consumer commits the resolved messages and closes, every producer delivers
    /// the messages it queued, and the runtime shuts down.
    fn stop(&self, py: Python<'_>, timeout: f64) -> bool {
        self.is_stopped.store(true, Ordering::Release);

        let Some(runtime) = self.runtime.lock().take() else {
            // The engine was stopped already
            return true;
        };

        let wait = Duration::try_from_secs_f64(timeout).unwrap_or(Duration::ZERO);
        let deadline = Instant::now().checked_add(wait).unwrap_or_else(Instant::now);

        // The GIL is released while the consumers close and the producers flush, so the other interpreter threads proceed
        py.detach(|| {
            let is_complete = self.shut_down(&runtime, deadline);
            let remaining = deadline.saturating_duration_since(Instant::now());
            runtime.shutdown_timeout(remaining);
            is_complete
        })
    }
}

// ################################################################################################################################

/// Builds the tuple of a consumed message.
///
/// The tuple contains the kind, the channel ID, the topic, the partition, the offset,
/// the payload or `None` for a tombstone, and the headers.
fn build_received_tuple(py: Python<'_>, message: ReceivedMessage) -> PyResult<Bound<'_, PyTuple>> {
    let headers = PyDict::new(py);

    for (name, value) in message.headers {
        headers.set_item(name, value)?;
    }

    let payload = message.payload.map(|payload| PyBytes::new(py, &payload));

    let items = (
        EVENT_RECEIVED,
        message.channel_id,
        message.topic,
        message.partition,
        message.offset,
        payload,
        headers,
    );

    items.into_pyobject(py)
}

/// Builds the tuple that one event is returned to Python as.
///
/// A completed send is the kind, the job ID, the error or `None`, the partition and the offset,
/// a completed ping is the kind, the job ID and the error or `None`, and a log entry is the kind,
/// the level of the Python `logging` module and the text.
fn build_event_tuple(py: Python<'_>, event: Event) -> PyResult<Bound<'_, PyTuple>> {
    match event {
        Event::Received(message) => build_received_tuple(py, message),
        Event::SendDone { job_id, result } => {
            let (error, partition, offset) = match result {
                Ok(outcome) => (None, Some(outcome.partition), Some(outcome.offset)),
                Err(err) => (Some(err), None, None),
            };
            (EVENT_SEND_DONE, job_id, error, partition, offset).into_pyobject(py)
        }
        Event::PingDone { job_id, result } => {
            let error = result.err();
            (EVENT_PING_DONE, job_id, error).into_pyobject(py)
        }
        Event::Log { level, message } => (EVENT_LOG, level.python_level(), message).into_pyobject(py),
    }
}
