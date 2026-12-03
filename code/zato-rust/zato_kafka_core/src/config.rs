//! The configuration of Kafka channels and outgoing connections, and the rdkafka client configuration built from it.
//!
//! The worker resolves every default before it hands a configuration to the engine, so each field is always present.

use pyo3::FromPyObject;
use rdkafka::ClientConfig;

use crate::events::{EventQueue, LogLevel};

/// The sasl.mechanism value for PLAIN.
const MECHANISM_PLAIN: &str = "PLAIN";

/// The sasl.mechanism value for SCRAM-SHA-256.
const MECHANISM_SCRAM_SHA_256: &str = "SCRAM-SHA-256";

/// The sasl.mechanism value for SCRAM-SHA-512.
const MECHANISM_SCRAM_SHA_512: &str = "SCRAM-SHA-512";

/// The sasl.mechanism value for OAUTHBEARER.
const MECHANISM_OAUTHBEARER: &str = "OAUTHBEARER";

/// The acks value under which librdkafka allows idempotent writes.
const ACKS_ALL: &str = "all";

/// Milliseconds in one second, for the send timeout configured in seconds.
const MS_PER_SECOND: u64 = 1_000;

/// Bytes librdkafka needs in `receive.message.max.bytes` on top of the largest fetch.
const RECEIVE_OVERHEAD: u64 = 512;

/// The librdkafka default of `receive.message.max.bytes`, left alone for messages that fit in it.
const DEFAULT_RECEIVE_MESSAGE_MAX_BYTES: u64 = 100_000_000;

// ################################################################################################################################

/// Connection security settings shared by Kafka channels and outgoing connections.
#[derive(Clone, Debug, FromPyObject)]
#[pyo3(from_item_all)]
pub struct SecurityConfig {

    /// Whether the broker connection is wrapped in TLS.
    pub ssl: bool,

    /// Path to the CA certificate the broker's certificate is verified against.
    pub ssl_ca_file: Option<String>,

    /// Path to the client certificate for mutual TLS.
    pub ssl_cert_file: Option<String>,

    /// Path to the client private key for mutual TLS.
    pub ssl_key_file: Option<String>,

    /// Password of the client private key, empty when the key is not encrypted.
    pub ssl_key_password: String,

    /// SASL mechanism name, empty when the broker does not use SASL.
    pub sasl_mechanism: String,

    /// SASL username for the PLAIN and SCRAM mechanisms.
    pub username: String,

    /// SASL password for the PLAIN and SCRAM mechanisms.
    pub password: String,

    /// Token endpoint for the OAUTHBEARER mechanism.
    pub oauth_token_url: String,

    /// OAuth client ID for the OAUTHBEARER mechanism.
    pub oauth_client_id: String,

    /// OAuth client secret for the OAUTHBEARER mechanism.
    pub oauth_client_secret: String,

    /// Space-separated OAuth scopes for the OAUTHBEARER mechanism, empty when none are requested.
    pub oauth_scope: String,
}

/// The configuration of one Kafka channel, which consumes messages and invokes a service for each.
#[derive(Clone, Debug, FromPyObject)]
#[pyo3(from_item_all)]
pub struct ChannelConfig {

    /// The ID of the channel in the ODB.
    pub id: u64,

    /// The name of the channel.
    pub name: String,

    /// Comma-separated `host:port` addresses of the bootstrap brokers.
    pub address: String,

    /// The topics that the channel consumes from.
    pub topics: Vec<String>,

    /// The consumer group that the channel's consumer belongs to.
    pub group_id: String,

    /// The static member ID of the consumer, so a restarted worker takes over its partitions at once.
    pub group_instance_id: String,

    /// Where the consumer starts when its group has no committed offset, `earliest` or `latest`.
    pub auto_offset_reset: String,

    /// The largest message, in bytes, that the consumer fetches.
    pub max_message_size: u64,

    /// How many messages may be handed to the worker and not yet resolved before the partitions pause.
    pub max_in_flight: u64,

    /// The TLS and SASL settings of the connection.
    pub security: SecurityConfig,
}

impl ChannelConfig {

    /// Returns the topics as one comma-separated text for log entries.
    #[must_use]
    pub fn topics_text(&self) -> String {
        self.topics.join(", ")
    }
}

/// The configuration of one outgoing Kafka connection, which publishes messages to a topic.
#[derive(Clone, Debug, FromPyObject)]
#[pyo3(from_item_all)]
pub struct OutgoingConfig {

    /// The name of the outgoing connection.
    pub name: String,

    /// Comma-separated `host:port` addresses of the bootstrap brokers.
    pub address: String,

    /// The topic that messages are published to.
    pub topic: String,

    /// Compression applied to messages, one of none, gzip, snappy, lz4 or zstd.
    pub compression: String,

    /// Acknowledgments a send waits for, one of all, 1 or 0.
    pub acks: String,

    /// Whether a message that had to be sent again is written exactly once.
    pub is_idempotent: bool,

    /// The largest message, in bytes, that the producer accepts.
    pub max_message_size: u64,

    /// How long, in milliseconds, messages are gathered into a batch before being sent.
    pub linger_ms: u64,

    /// How long, in seconds, a send waits for its confirmation.
    pub send_timeout: u64,

    /// The TLS and SASL settings of the connection.
    pub security: SecurityConfig,
}

// ################################################################################################################################

/// Applies TLS and SASL properties to an rdkafka `ClientConfig`.
fn apply_security_config(client_config: &mut ClientConfig, security: &SecurityConfig, events: &EventQueue) {
    let has_sasl = !security.sasl_mechanism.is_empty();

    // Plaintext without SASL is the librdkafka default.
    let protocol = match (security.ssl, has_sasl) {
        (false, false) => None,
        (true, false) => Some("ssl"),
        (false, true) => Some("sasl_plaintext"),
        (true, true) => Some("sasl_ssl"),
    };

    if let Some(protocol) = protocol {
        client_config.set("security.protocol", protocol);
    }

    if security.ssl {
        if let Some(ca_path) = &security.ssl_ca_file {
            client_config.set("ssl.ca.location", ca_path);
        }
        if let Some(cert_path) = &security.ssl_cert_file {
            client_config.set("ssl.certificate.location", cert_path);
        }
        if let Some(key_path) = &security.ssl_key_file {
            client_config.set("ssl.key.location", key_path);
        }
        // An empty password means the key is not encrypted, and librdkafka would treat an
        // empty string as a real password.
        if !security.ssl_key_password.is_empty() {
            client_config.set("ssl.key.password", &security.ssl_key_password);
        }
    }

    if !has_sasl {
        return;
    }

    client_config.set("sasl.mechanism", &security.sasl_mechanism);

    match security.sasl_mechanism.as_str() {
        MECHANISM_PLAIN | MECHANISM_SCRAM_SHA_256 | MECHANISM_SCRAM_SHA_512 => {
            client_config.set("sasl.username", &security.username);
            client_config.set("sasl.password", &security.password);
        }
        MECHANISM_OAUTHBEARER => {
            // The oidc method has librdkafka fetch the token itself.
            client_config.set("sasl.oauthbearer.method", "oidc");
            client_config.set("sasl.oauthbearer.token.endpoint.url", &security.oauth_token_url);
            client_config.set("sasl.oauthbearer.client.id", &security.oauth_client_id);
            client_config.set("sasl.oauthbearer.client.secret", &security.oauth_client_secret);

            // An empty scope is not sent.
            if !security.oauth_scope.is_empty() {
                client_config.set("sasl.oauthbearer.scope", &security.oauth_scope);
            }
        }
        other => {
            // Any other mechanism is rejected by librdkafka when the client is created.
            events.log(
                LogLevel::Warning,
                format!("Kafka SASL mechanism `{other}` is not one the engine configures credentials for"),
            );
        }
    }
}

/// Builds the rdkafka client configuration of a channel's consumer.
#[must_use]
pub fn build_consumer_config(config: &ChannelConfig, events: &EventQueue) -> ClientConfig {
    let max_message_size = config.max_message_size.to_string();

    let mut client_config = ClientConfig::new();
    client_config
        .set("bootstrap.servers", &config.address)
        .set("group.id", &config.group_id)
        .set("group.instance.id", &config.group_instance_id)
        .set("auto.offset.reset", &config.auto_offset_reset)
        // Auto-commit stays on, but it only ever commits offsets the worker resolved,
        // because the consume loop stores them on a commit and nowhere else.
        .set("enable.auto.offset.store", "false")
        .set("max.partition.fetch.bytes", &max_message_size)
        .set("fetch.max.bytes", &max_message_size)
        .set("session.timeout.ms", "6000")
        .set("heartbeat.interval.ms", "2000")
        .set("max.poll.interval.ms", "300000")
        .set("fetch.wait.max.ms", "500")
        .set("reconnect.backoff.ms", "100")
        .set("reconnect.backoff.max.ms", "10000")
        .set("enable.partition.eof", "false");

    // librdkafka requires the receive buffer to be larger than the largest fetch.
    let receive_max = config.max_message_size.saturating_add(RECEIVE_OVERHEAD);
    if receive_max > DEFAULT_RECEIVE_MESSAGE_MAX_BYTES {
        client_config.set("receive.message.max.bytes", receive_max.to_string());
    }

    apply_security_config(&mut client_config, &config.security, events);

    client_config
}

/// Builds the rdkafka client configuration of an outgoing connection's producer.
#[must_use]
pub fn build_producer_config(config: &OutgoingConfig, events: &EventQueue) -> ClientConfig {
    let send_timeout_ms = config.send_timeout.saturating_mul(MS_PER_SECOND);

    let mut client_config = ClientConfig::new();
    client_config
        .set("bootstrap.servers", &config.address)
        .set("compression.type", &config.compression)
        .set("enable.idempotence", config.is_idempotent.to_string())
        .set("message.max.bytes", config.max_message_size.to_string())
        .set("linger.ms", config.linger_ms.to_string())
        .set("message.timeout.ms", send_timeout_ms.to_string());

    // librdkafka refuses to create an idempotent producer with anything but acks=all,
    // so exactly-once wins over the configured acks rather than failing the connection.
    if config.is_idempotent && config.acks != ACKS_ALL {
        events.log(
            LogLevel::Info,
            format!(
                "Kafka producer `{}`: exactly once requires acks=all, ignoring acks={}",
                config.name, config.acks
            ),
        );
        client_config.set("acks", ACKS_ALL);
    } else {
        client_config.set("acks", &config.acks);
    }

    apply_security_config(&mut client_config, &config.security, events);

    client_config
}

// ################################################################################################################################

#[cfg(test)]
mod tests {
    use super::*;

    /// Security settings of a plaintext connection without SASL.
    fn plaintext() -> SecurityConfig {
        SecurityConfig {
            ssl: false,
            ssl_ca_file: None,
            ssl_cert_file: None,
            ssl_key_file: None,
            ssl_key_password: String::new(),
            sasl_mechanism: String::new(),
            username: String::new(),
            password: String::new(),
            oauth_token_url: String::new(),
            oauth_client_id: String::new(),
            oauth_client_secret: String::new(),
            oauth_scope: String::new(),
        }
    }

    /// A channel that consumes from one topic with the given largest message size.
    fn channel(max_message_size: u64) -> ChannelConfig {
        ChannelConfig {
            id: 17,
            name: "orders".to_owned(),
            address: "localhost:9092".to_owned(),
            topics: vec!["orders".to_owned(), "invoices".to_owned()],
            group_id: "zato.orders".to_owned(),
            group_instance_id: "zato.server1.17".to_owned(),
            auto_offset_reset: "earliest".to_owned(),
            max_message_size,
            max_in_flight: 100,
            security: plaintext(),
        }
    }

    /// An outgoing connection with the given acks and exactly-once setting.
    fn outgoing(acks: &str, is_idempotent: bool) -> OutgoingConfig {
        OutgoingConfig {
            name: "orders".to_owned(),
            address: "localhost:9092".to_owned(),
            topic: "orders".to_owned(),
            compression: "zstd".to_owned(),
            acks: acks.to_owned(),
            is_idempotent,
            max_message_size: 1_000_000,
            linger_ms: 20,
            send_timeout: 12,
            security: plaintext(),
        }
    }

    #[test]
    fn a_consumer_has_its_static_member_id_and_stores_offsets_only_on_commit() {
        let events = EventQueue::new().expect("the queue is created");
        let client_config = build_consumer_config(&channel(1_000_000), &events);

        assert_eq!(client_config.get("group.instance.id"), Some("zato.server1.17"));
        assert_eq!(client_config.get("enable.auto.offset.store"), Some("false"));
        assert_eq!(client_config.get("security.protocol"), None);

        // A message that fits in the default receive buffer leaves it alone
        assert_eq!(client_config.get("receive.message.max.bytes"), None);
    }

    #[test]
    fn a_consumer_of_large_messages_grows_its_receive_buffer() {
        let events = EventQueue::new().expect("the queue is created");
        let client_config = build_consumer_config(&channel(200_000_000), &events);

        assert_eq!(client_config.get("receive.message.max.bytes"), Some("200000512"));
    }

    #[test]
    fn exactly_once_overrides_the_configured_acks() {
        let events = EventQueue::new().expect("the queue is created");

        let client_config = build_producer_config(&outgoing("1", true), &events);
        assert_eq!(client_config.get("acks"), Some("all"));

        let client_config = build_producer_config(&outgoing("1", false), &events);
        assert_eq!(client_config.get("acks"), Some("1"));
        assert_eq!(client_config.get("message.timeout.ms"), Some("12000"));
    }

    #[test]
    fn tls_and_sasl_together_use_the_sasl_ssl_protocol() {
        let events = EventQueue::new().expect("the queue is created");
        let mut config = channel(1_000_000);
        config.security.ssl = true;
        config.security.sasl_mechanism = MECHANISM_SCRAM_SHA_512.to_owned();
        config.security.username = "john.smith".to_owned();

        let client_config = build_consumer_config(&config, &events);

        assert_eq!(client_config.get("security.protocol"), Some("sasl_ssl"));
        assert_eq!(client_config.get("sasl.username"), Some("john.smith"));

        // An empty key password is not sent, since librdkafka would treat it as a real one
        assert_eq!(client_config.get("ssl.key.password"), None);
    }
}
