//! Bridge state management and Tokio-based bridge loop for the standalone queue bridge binary.
//!
//! Manages IBM MQ channel (consumer) and outgoing (producer) connections. The bridge loop runs
//! inside a Tokio multi-threaded runtime on its own OS thread, forwarding consumed messages
//! through an `mpsc` channel to be published to Redis.

use std::collections::HashMap;
use std::sync::Arc;

use parking_lot::Mutex;
use serde::{Deserialize, Deserializer, Serialize};
use tokio_util::sync::CancellationToken;

/// Connection type marker for IBM MQ channels.
pub const TYPE_CHANNEL_IBM_MQ: &str = "channel-ibm-mq";

/// Connection type marker for IBM MQ outgoing connections.
pub const TYPE_OUTCONN_IBM_MQ: &str = "outconn-ibm-mq";

// ################################################################################################################################

/// A boolean flag as serialized by the various config sources.
///
/// The ODB stores flags like `ssl` as `null` for connections that have never
/// touched the toggle, while dashboard broker messages contain an empty string
/// for an unchecked toggle and a real boolean for a checked one.
#[derive(Deserialize)]
#[serde(untagged)]
enum FlagValue {
    /// A real boolean, as stored by enmasse and checked dashboard toggles.
    Bool(bool),
    /// An empty string from an unchecked dashboard toggle, or a "true"/"false" text.
    Text(String),
}

impl FlagValue {
    /// Reads the flag as a boolean, treating any text other than "true" as `false`.
    fn as_bool(&self) -> bool {
        match self {
            Self::Bool(value) => *value,
            Self::Text(text) => text == "true",
        }
    }
}

/// Deserializes a JSON value that may be `null`, a boolean or a string into a `bool`,
/// treating `null` and the empty string as `false`.
fn deserialize_nullable_bool<'de, D: Deserializer<'de>>(deserializer: D) -> Result<bool, D::Error> {
    let parsed = Option::<FlagValue>::deserialize(deserializer)?;
    let out = parsed.as_ref().is_some_and(FlagValue::as_bool);
    Ok(out)
}

/// Deserializes a JSON value that may be `null` or a string into a `String`.
///
/// A `null` becomes an empty string, which is needed because ODB columns such as
/// `username` are `NULL` for connections that do not use them.
fn deserialize_nullable_string<'de, D: Deserializer<'de>>(deserializer: D) -> Result<String, D::Error> {
    Option::<String>::deserialize(deserializer).map(std::option::Option::unwrap_or_default)
}

/// A connection ID as serialized by the various config sources.
///
/// Enmasse and the ODB store real numbers, while dashboard forms may send
/// the same value as text.
#[derive(Deserialize)]
#[serde(untagged)]
enum NumberValue {
    /// A real number.
    Number(u64),
    /// The number as text.
    Text(String),
}

/// Deserializes a JSON value that may be `null`, a number or a numeric string into an optional `u64`.
///
/// A `null`, an empty string or text that is not a number stays `None`.
fn deserialize_optional_u64<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Option<u64>, D::Error> {
    let parsed = Option::<NumberValue>::deserialize(deserializer)?;

    let out = match parsed {
        Some(NumberValue::Number(value)) => Some(value),
        Some(NumberValue::Text(text)) => text.trim().parse::<u64>().ok(),
        None => None,
    };

    Ok(out)
}

// ################################################################################################################################

/// Configuration for an IBM MQ channel (consumer) connection.
///
/// Field names match the ODB `GenericConnection` model so the server can
/// forward the dict from the database without renaming anything.
#[derive(Clone, Deserialize, Serialize)]
pub struct ChannelConfig {
    /// Connection ID as stored in the ODB, which names the channel's recv stream.
    #[serde(default, deserialize_with = "deserialize_optional_u64")]
    pub id: Option<u64>,
    /// Connection name as registered in Zato.
    pub name: String,
    /// Connection type, `channel-ibm-mq`.
    pub type_: String,
    /// Queue manager address as `host:port`.
    pub address: String,
    /// Zato service name to invoke for each received message.
    pub service: String,
    /// Queue manager name.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub queue_manager: String,
    /// Server-connection channel name, e.g. `DEV.APP.SVRCONN`.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub mq_channel_name: String,
    /// Queue to consume from.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub queue: String,
    /// Username, empty when the queue manager does not require credentials.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub username: String,
    /// Password matching the username.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub password: String,
    /// Whether to strip the MQRFH2 header from message payloads.
    #[serde(default, deserialize_with = "deserialize_nullable_bool")]
    pub remove_jms_headers: bool,
    /// TLS cipher specification, e.g. `ANY_TLS12_OR_HIGHER`.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub cipher_spec: String,
    /// Whether SSL/TLS is enabled for this connection.
    #[serde(default, deserialize_with = "deserialize_nullable_bool")]
    pub ssl: bool,
    /// Path to the CA certificate file for SSL verification.
    pub ssl_ca_file: Option<String>,
    /// Path to the client certificate file for mutual TLS.
    pub ssl_cert_file: Option<String>,
    /// Path to the client private key file for mutual TLS.
    pub ssl_key_file: Option<String>,
}

impl ChannelConfig {
    /// Returns the connection ID, or zero for a config that has none.
    pub fn id(&self) -> u64 {
        self.id.unwrap_or(0)
    }
}

// ################################################################################################################################

/// Configuration for an IBM MQ outgoing (producer) connection.
#[derive(Clone, Deserialize, Serialize)]
pub struct OutgoingConfig {
    /// Connection name as registered in Zato.
    pub name: String,
    /// Connection type, `outconn-ibm-mq`.
    pub type_: String,
    /// Queue manager address as `host:port`.
    pub address: String,
    /// Queue manager name.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub queue_manager: String,
    /// Server-connection channel name, e.g. `DEV.APP.SVRCONN`.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub mq_channel_name: String,
    /// Queue to publish to.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub queue: String,
    /// Username, empty when the queue manager does not require credentials.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub username: String,
    /// Password matching the username.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub password: String,
    /// TLS cipher specification, e.g. `ANY_TLS12_OR_HIGHER`.
    #[serde(default, deserialize_with = "deserialize_nullable_string")]
    pub cipher_spec: String,
    /// Whether SSL/TLS is enabled for this connection.
    #[serde(default, deserialize_with = "deserialize_nullable_bool")]
    pub ssl: bool,
    /// Path to the CA certificate file for SSL verification.
    pub ssl_ca_file: Option<String>,
    /// Path to the client certificate file for mutual TLS.
    pub ssl_cert_file: Option<String>,
    /// Path to the client private key file for mutual TLS.
    pub ssl_key_file: Option<String>,
}

// ################################################################################################################################

/// A message consumed from a queue, ready to be published to Redis.
pub struct RecvEvent {
    /// ID of the channel connection that produced this message, which names its recv stream.
    pub channel_id: u64,
    /// Channel connection name that produced this message.
    pub channel_name: String,
    /// Queue the message was received from.
    pub topic: String,
    /// Zato service name to invoke.
    pub service: String,
    /// Raw message payload bytes.
    pub payload: Vec<u8>,
    /// JSON object string with the MQMD fields and MQRFH2 folders of the message.
    pub headers: String,
    /// Reply-to queue from the incoming message, empty when there is none.
    pub reply_to_queue: String,
    /// Reply-to queue manager from the incoming message, empty when there is none.
    pub reply_to_queue_manager: String,
    /// Hex-encoded message ID of the incoming message.
    pub message_id: String,
}

/// A reply to a command, published to the reply stream by the reply publisher thread.
pub struct ReplyEvent {
    /// Correlation ID of the command being answered.
    pub correlation_id: String,
    /// Outcome of the command, `ok` or `error`.
    pub status: String,
    /// Result data for `ok`, or the error text for `error`.
    pub data: String,
}

// ################################################################################################################################

/// Stores all registered channel and outgoing connection configurations.
#[derive(Default)]
pub struct BridgeState {
    /// Consumer connections keyed by connection name.
    pub channels: HashMap<String, ChannelConfig>,
    /// Producer connections keyed by connection name.
    pub outgoing: HashMap<String, OutgoingConfig>,
}

impl BridgeState {
    /// Creates an empty bridge state with no registered connections.
    pub fn new() -> Self {
        Self::default()
    }
}

/// Shared state accessible from multiple threads in the standalone binary.
pub struct BridgeShared {
    /// Mutex-protected bridge connection state.
    pub state: Mutex<BridgeState>,
    /// Per-channel cancellation tokens so individual consumer tasks can be stopped.
    pub channel_tokens: Mutex<HashMap<String, CancellationToken>>,
    /// Sender to notify the bridge loop that channels changed and need re-syncing.
    pub config_notify: tokio::sync::Notify,
    /// Replies to commands handled on the bridge runtime, drained by the reply publisher thread.
    pub reply_sender: std::sync::mpsc::Sender<ReplyEvent>,
    /// Handle of the bridge runtime, on which sends run so the command thread never blocks.
    pub runtime_handle: tokio::runtime::Handle,
}

impl BridgeShared {
    /// Creates a new shared state with an empty bridge.
    pub fn new(reply_sender: std::sync::mpsc::Sender<ReplyEvent>, runtime_handle: tokio::runtime::Handle) -> Self {
        Self {
            state: Mutex::new(BridgeState::new()),
            channel_tokens: Mutex::new(HashMap::new()),
            config_notify: tokio::sync::Notify::new(),
            reply_sender,
            runtime_handle,
        }
    }

    /// Cancels and removes the token for the given channel name.
    pub fn cancel_channel(&self, name: &str) {
        // The guard is released here rather than inside the branch below, so the lock is not
        // held while the token is cancelled.
        let mut tokens = self.channel_tokens.lock();
        let token = tokens.remove(name);
        drop(tokens);

        if let Some(token) = token {
            tracing::info!("Cancelling consumer task for channel `{name}`");
            token.cancel();
        }
    }

    /// Cancels all running channel consumer tasks.
    pub fn cancel_all_channels(&self) {
        let mut tokens = self.channel_tokens.lock();
        for (name, token) in tokens.drain() {
            tracing::info!("Cancelling consumer task for channel `{name}`");
            token.cancel();
        }
    }

    /// Hands a reply to the reply publisher thread.
    pub fn publish_reply(&self, correlation_id: &str, result: Result<String, String>) {
        let (status, data) = match result {
            Ok(data) => ("ok", data),
            Err(err) => ("error", err),
        };

        let event = ReplyEvent {
            correlation_id: correlation_id.to_string(),
            status: status.to_string(),
            data,
        };

        // The publisher thread is gone only at shutdown, when nobody waits for the reply anyway.
        if self.reply_sender.send(event).is_err() {
            tracing::info!("Reply publisher is gone, dropping reply for correlation_id={correlation_id}");
        }
    }
}

// ################################################################################################################################

/// Builds the Tokio multi-threaded runtime the bridge loop and sends run on.
///
/// # Errors
///
/// Returns an error when the runtime's worker threads cannot be started.
pub fn build_runtime() -> std::io::Result<tokio::runtime::Runtime> {
    tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .thread_name("zato-queue-bridge-rt")
        .build()
}

/// Runs the bridge loop, consuming messages from all registered channels
/// and forwarding them through the provided sender to the recv event publisher thread.
///
/// This function blocks on the given runtime until the recv publisher thread is gone.
/// It should be called from a dedicated OS thread.
pub fn bridge_loop(runtime: &tokio::runtime::Runtime, shared: &Arc<BridgeShared>, recv_sender: &std::sync::mpsc::Sender<RecvEvent>) {
    runtime.block_on(async {
        let (consume_sender, mut consume_receiver) = tokio::sync::mpsc::unbounded_channel::<RecvEvent>();

        spawn_consumers_for_current_config(shared, &consume_sender);

        loop {
            tokio::select! {
                msg = consume_receiver.recv() => {
                    match msg {
                        Some(event) => {
                            if recv_sender.send(event).is_err() {
                                break;
                            }
                        }
                        None => break,
                    }
                }
                () = shared.config_notify.notified() => {
                    spawn_consumers_for_current_config(shared, &consume_sender);
                }
            }
        }
    });

    tracing::info!("Bridge loop exiting");
}

/// Spawns a consumer task for every channel in the current config that does
/// not already have a running task (i.e. no token in `channel_tokens`).
fn spawn_consumers_for_current_config(shared: &Arc<BridgeShared>, consume_sender: &tokio::sync::mpsc::UnboundedSender<RecvEvent>) {
    let channel_configs: Vec<ChannelConfig> = {
        let bridge_state = shared.state.lock();
        bridge_state.channels.values().cloned().collect()
    };

    let mut tokens = shared.channel_tokens.lock();

    for config in &channel_configs {
        if tokens.contains_key(&config.name) {
            continue;
        }
        let token = CancellationToken::new();
        tokens.insert(config.name.clone(), token.clone());

        let sender = consume_sender.clone();
        let config = config.clone();

        tracing::info!("Spawned consumer task for channel `{}` (type {})", config.name, config.type_);

        match config.type_.as_str() {
            #[cfg(feature = "ibm-mq")]
            TYPE_CHANNEL_IBM_MQ => {
                tokio::spawn(async move {
                    crate::ibm_mq::consume_loop(config, sender, token).await;
                });
            }
            other => {
                tracing::warn!("No queue backend compiled for channel type `{other}`");
            }
        }
    }

    // Nothing below needs the map, so the lock is released before returning.
    drop(tokens);
}

// ################################################################################################################################

/// Looks up the config of a named outgoing connection.
fn outgoing_config(shared: &BridgeShared, conn_name: &str) -> Result<OutgoingConfig, String> {
    let outgoing_config = {
        let bridge_state = shared.state.lock();
        bridge_state.outgoing.get(conn_name).cloned()
    };

    outgoing_config.ok_or_else(|| format!("Unknown outgoing connection: {conn_name}"))
}

/// Publishes a message to a named outgoing connection on the bridge runtime.
///
/// # Errors
///
/// Returns the error text when the connection is unknown, has no backend compiled in,
/// or the backend reports a failure.
pub async fn publish_message(shared: &Arc<BridgeShared>, conn_name: &str, payload: Vec<u8>) -> Result<(), String> {
    let config = outgoing_config(shared, conn_name)?;

    match config.type_.as_str() {
        #[cfg(feature = "ibm-mq")]
        TYPE_OUTCONN_IBM_MQ => {
            // MQPUT1 blocks the thread, so it runs on the blocking pool rather than a worker.
            let join_result = tokio::task::spawn_blocking(move || crate::ibm_mq::publish_message(&config, &payload)).await;

            join_result.map_err(|err| format!("Send task panicked: {err}"))?
        }
        other => Err(format!("No queue backend compiled for connection `{conn_name}` of type `{other}`")),
    }
}

// ################################################################################################################################

/// Where a reply is to be delivered, as given in the descriptor of the incoming message.
pub struct ReplyTarget<'msg> {
    /// Name of the channel that received the message being replied to.
    pub channel_name: &'msg str,

    /// Queue the reply goes to, taken from the original message's `ReplyToQ`.
    pub reply_to_queue: &'msg str,

    /// Queue manager owning that queue, taken from the original message's `ReplyToQMgr`.
    pub reply_to_queue_manager: &'msg str,

    /// Identifier of the original message, used as the reply's correlation ID.
    pub message_id: &'msg str,
}

/// Sends a reply through the channel that received the original message.
///
/// Used by IBM MQ channels to deliver `self.response.payload` to the `ReplyToQ`
/// and `ReplyToQMgr` given in the incoming message descriptor.
pub fn send_reply_sync(shared: &BridgeShared, target: &ReplyTarget<'_>, payload: &[u8]) -> Result<(), String> {
    let channel_name = target.channel_name;

    let channel_config = {
        let bridge_state = shared.state.lock();
        bridge_state.channels.get(channel_name).cloned()
    };

    let config = channel_config.ok_or_else(|| format!("Unknown channel: {channel_name}"))?;

    match config.type_.as_str() {
        #[cfg(feature = "ibm-mq")]
        TYPE_CHANNEL_IBM_MQ => crate::ibm_mq::send_reply(
            &config,
            target.reply_to_queue,
            target.reply_to_queue_manager,
            target.message_id,
            payload,
        ),
        other => Err(format!("Channel `{channel_name}` of type `{other}` does not support replies")),
    }
}
