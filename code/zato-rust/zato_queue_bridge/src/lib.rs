//! Queue bridge crate for Zato - connects IBM MQ queue managers to the Zato integration platform
//! as a standalone binary communicating via Redis Streams.

pub mod bridge;

#[cfg(feature = "ibm-mq")]
pub mod ibm_mq;

pub mod outage;
pub mod redis_streams;
pub mod rfh2;
pub mod wire;
