# zato_kafka_core

The Kafka engine of the Zato server worker.

The engine runs the consumers of Kafka channels and the producers of outgoing Kafka connections on a Tokio runtime inside the worker process. Received messages, the outcomes of sends and pings, and log entries are handed to the gevent greenlets of the worker through an eventfd.

The worker commits each received message once the service invocation, a DLQ move or a skip resolved it. Every consumer has a static member ID, so a restarted worker takes over the partitions of its channels without a rebalance.

## Build

```
make kafka-build
```
