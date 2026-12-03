//! The events that the threads of the Kafka engine hand to the greenlets of a Zato server worker.
//!
//! A thread of the engine puts an event on the queue and writes to an eventfd. One greenlet per worker process
//! waits for the eventfd to become readable, takes every queued event and dispatches each in Python.

use std::collections::VecDeque;
use std::os::fd::{AsRawFd, OwnedFd, RawFd};

use parking_lot::Mutex;
use rustix::event::{EventfdFlags, eventfd};
use rustix::io::{Errno, read, write};

/// Value written to the eventfd for each queued event.
const WAKE_INCREMENT: u64 = 1;

/// Initial counter of the eventfd.
const INITIAL_COUNT: u32 = 0;

/// The level of the Python `logging` module that a debug entry is logged at.
const PYTHON_LEVEL_DEBUG: u8 = 10;

/// The level of the Python `logging` module that an informational entry is logged at.
const PYTHON_LEVEL_INFO: u8 = 20;

/// The level of the Python `logging` module that a warning is logged at.
const PYTHON_LEVEL_WARNING: u8 = 30;

/// The level of the Python `logging` module that an error is logged at.
const PYTHON_LEVEL_ERROR: u8 = 40;

// ################################################################################################################################

/// The level of a log entry that the engine hands to the logger of the worker.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LogLevel {

    /// Details that only matter when the behavior of a connection is investigated.
    Debug,

    /// A change of state of a connection, e.g. a consumer that subscribed to its topics.
    Info,

    /// A condition that the engine recovers from on its own, e.g. a broker that is not available.
    Warning,

    /// A condition that the engine does not recover from without a change of the configuration.
    Error,
}

impl LogLevel {

    /// Returns the numeric level of the Python `logging` module that the entry is logged at.
    #[must_use]
    pub const fn python_level(self) -> u8 {
        match self {
            Self::Debug => PYTHON_LEVEL_DEBUG,
            Self::Info => PYTHON_LEVEL_INFO,
            Self::Warning => PYTHON_LEVEL_WARNING,
            Self::Error => PYTHON_LEVEL_ERROR,
        }
    }
}

// ################################################################################################################################

/// One message that a Kafka channel consumed, to be handed to the service of the channel.
#[derive(Debug, PartialEq, Eq)]
pub struct ReceivedMessage {

    /// The ID of the channel that consumed the message.
    pub channel_id: u64,

    /// The topic that the message came from.
    pub topic: String,

    /// The partition that the message came from.
    pub partition: i32,

    /// The offset of the message in its partition.
    pub offset: i64,

    /// The payload of the message, `None` for a tombstone.
    pub payload: Option<Vec<u8>>,

    /// The headers of the message, followed by the metadata headers that the engine adds.
    pub headers: Vec<(String, String)>,
}

/// The partition and the offset that a message sent through an outgoing connection was written at.
#[derive(Debug, PartialEq, Eq)]
pub struct SendOutcome {

    /// The partition that the message was written to.
    pub partition: i32,

    /// The offset that the message was written at.
    pub offset: i64,
}

/// One event that the engine hands to the worker.
#[derive(Debug, PartialEq, Eq)]
pub enum Event {

    /// A channel consumed a message.
    Received(ReceivedMessage),

    /// A send through an outgoing connection completed, with its outcome or the text of its error.
    SendDone {

        /// The ID that the worker submitted the send with.
        job_id: u64,

        /// Where the message was written, or the text of the error.
        result: Result<SendOutcome, String>,
    },

    /// A ping of an outgoing connection completed, with the text of its error if it failed.
    PingDone {

        /// The ID that the worker submitted the ping with.
        job_id: u64,

        /// The text of the error, if the broker could not be reached.
        result: Result<(), String>,
    },

    /// An entry for the log of the worker.
    Log {

        /// The level that the entry is logged at.
        level: LogLevel,

        /// The text of the entry.
        message: String,
    },
}

// ################################################################################################################################

/// The events not yet taken by the worker, and the eventfd that wakes the greenlet that takes them.
pub struct EventQueue {

    /// The events in the order they were queued.
    events: Mutex<VecDeque<Event>>,

    /// Written to for each queued event, so the greenlet that waits on it wakes up.
    wake: OwnedFd,
}

impl EventQueue {

    /// Creates an empty queue with its eventfd.
    ///
    /// # Errors
    ///
    /// Returns the error of the system when the eventfd cannot be created.
    pub fn new() -> Result<Self, Errno> {
        let wake = eventfd(INITIAL_COUNT, EventfdFlags::NONBLOCK | EventfdFlags::CLOEXEC)?;

        Ok(Self {
            events: Mutex::new(VecDeque::new()),
            wake,
        })
    }

    /// The descriptor that becomes readable when an event is queued.
    #[must_use]
    pub fn fileno(&self) -> RawFd {
        self.wake.as_raw_fd()
    }

    /// Queues one event and wakes the greenlet that takes the events.
    pub fn push(&self, event: Event) {
        // The event is queued before the wake-up, so the greenlet that wakes up finds it
        self.events.lock().push_back(event);

        // A counter at its maximum already wakes the greenlet, so a refused increment changes nothing,
        // and no other error of an eventfd write is possible for a valid descriptor
        write(&self.wake, &WAKE_INCREMENT.to_ne_bytes()).ok();
    }

    /// Queues one entry for the log of the worker.
    pub fn log(&self, level: LogLevel, message: String) {
        self.push(Event::Log { level, message });
    }

    /// Takes every event queued since the previous call, clearing the wake-ups that they caused.
    ///
    /// # Errors
    ///
    /// Returns the error of the system when the eventfd cannot be read.
    pub fn take_all(&self) -> Result<VecDeque<Event>, Errno> {
        let mut bytes = [0_u8; 8];

        // The wake-ups are cleared before the events are taken, so an event queued in between wakes the greenlet again
        match read(&self.wake, &mut bytes) {
            Ok(_) | Err(Errno::AGAIN) => {}
            Err(errno) => return Err(errno),
        }

        let out = std::mem::take(&mut *self.events.lock());
        Ok(out)
    }
}

// ################################################################################################################################

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use rustix::event::{PollFd, PollFlags, Timespec, poll};

    use super::*;

    /// Returns whether the eventfd of the queue is readable right now.
    fn is_readable(queue: &EventQueue) -> bool {
        let no_wait = Timespec { tv_sec: 0, tv_nsec: 0 };
        let mut descriptors = [PollFd::new(&queue.wake, PollFlags::IN)];
        let ready = poll(&mut descriptors, Some(&no_wait)).expect("the eventfd can be polled");

        ready == 1
    }

    /// Returns an informational log event with the given text.
    fn info(message: &str) -> Event {
        Event::Log {
            level: LogLevel::Info,
            message: message.to_owned(),
        }
    }

    #[test]
    fn an_event_queued_on_a_thread_of_the_runtime_wakes_the_reader_and_keeps_its_order() {
        let queue = Arc::new(EventQueue::new().expect("the queue is created"));
        let runtime = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .build()
            .expect("the runtime is built");

        let task_queue = Arc::clone(&queue);
        let task = runtime.spawn(async move {
            task_queue.push(info("First entry"));
            task_queue.push(info("Second entry"));
        });
        runtime.block_on(task).expect("the task completes");

        assert!(is_readable(&queue));

        let events = queue.take_all().expect("the events are taken");
        assert_eq!(events, VecDeque::from([info("First entry"), info("Second entry")]));

        // Taking the events cleared the wake-ups that they caused
        assert!(!is_readable(&queue));
    }

    #[test]
    fn taking_from_an_empty_queue_returns_nothing() {
        let queue = EventQueue::new().expect("the queue is created");

        assert!(!is_readable(&queue));
        assert!(queue.take_all().expect("the events are taken").is_empty());
        assert!(!is_readable(&queue));
    }

    #[test]
    fn an_event_queued_after_a_take_wakes_the_reader_again() {
        let queue = EventQueue::new().expect("the queue is created");

        queue.push(info("First entry"));
        let _ = queue.take_all().expect("the events are taken");

        queue.log(LogLevel::Warning, "Second entry".to_owned());
        assert!(is_readable(&queue));

        let events = queue.take_all().expect("the events are taken");
        let expected = Event::Log {
            level: LogLevel::Warning,
            message: "Second entry".to_owned(),
        };
        assert_eq!(events, VecDeque::from([expected]));
    }
}
