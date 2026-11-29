# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import subprocess
from functools import partial
from tempfile import mkdtemp
from typing import NamedTuple

# Zato
from live_containers.ready import wait_until
from live_kafka.tls import generate_kafka_tls
from zato.common.test.reservation import PortInUse, reserve_container_name, reserve_port, run_container, \
    start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from live_kafka.tls import KafkaTLS
    from zato.common.test.reservation import NameReservation, PortReservation
    from zato.common.typing_ import strdict, strlist

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # Docker image the broker runs from
    Kafka_Image = 'apache/kafka:latest'

    # Purpose of the host port the broker listens on - the same port is used inside the container
    # so the advertised listener works for both host clients and in-container tools
    Kafka_Port_Purpose = 'Kafka plaintext listener'

    # In-container port of the KRaft controller listener
    Controller_Port = 29093

    # Purpose of the host port of the TLS listener, used inside the container too
    SSL_Port_Purpose = 'Kafka TLS listener'

    # Prefix of the name of the container
    Kafka_Container_Prefix = 'zato-kafka-test'

    # Where the Kafka CLI tools live inside the container
    Kafka_Bin_Dir = '/opt/kafka/bin'

    # The image reads a complete server.properties from this directory, so the certificates
    # are written next to it and the same mount serves both.
    Config_Dir = '/mnt/shared/config'

    # The directory the certificates of a run are written to on the host, so a stale run's can be told apart
    Config_Prefix = 'zato-kafka-'

    # How many partitions a topic has unless a test says otherwise
    Default_Partitions = 1

    # The topic of the message that has a new broker allocate its first block of producer IDs
    Warm_Up_Topic   = 'zato-test-warm-up'
    Warm_Up_Message = b'warm-up\n'

# ################################################################################################################################
# ################################################################################################################################

class KafkaServer(NamedTuple):
    container_name: str
    address: str
    ssl_address: str
    port: int
    ssl_port: int
    tls: 'KafkaTLS'
    name_reservation: 'NameReservation'
    port_reservation: 'PortReservation'
    ssl_port_reservation: 'PortReservation'

# ################################################################################################################################
# ################################################################################################################################

def _remove_stale_container(name:'str') -> 'None':
    """ Removes a container left over from a previous, possibly interrupted, run.
    """
    _ = subprocess.run(['docker', 'rm', '-f', '-v', name], capture_output=True, check=False)

# ################################################################################################################################

def stop_container(name:'str') -> 'None':
    """ Stops a container - it removes itself because it was started with --rm.
    """
    _ = subprocess.run(['docker', 'stop', name], capture_output=True, check=False)

# ################################################################################################################################

def _list_topics(container_name:'str', port:'int') -> 'bool':
    """ One attempt at listing topics inside the container - the broker's output is the error when it fails.
    """
    command = [
        'docker', 'exec', container_name,
        f'{ModuleCtx.Kafka_Bin_Dir}/kafka-topics.sh',
        '--bootstrap-server', f'localhost:{port}',
        '--list',
    ]

    result = subprocess.run(command, capture_output=True, check=False)

    if result.returncode != 0:
        output = result.stdout.decode('utf-8') + result.stderr.decode('utf-8')
        raise Exception(output.strip())

    return True

# ################################################################################################################################

def wait_until_ready(container_name:'str', port:'int') -> 'None':
    """ Retries listing topics inside the container until the broker responds.
    """
    check = partial(_list_topics, container_name, port)
    wait_until(check, f'the Kafka broker in `{container_name}`')

# ################################################################################################################################

def warm_up_producer_ids(container_name:'str', port:'int') -> 'None':
    """ Sends one message with an idempotent producer inside the container. A new broker allocates its first block
    of producer IDs only when the first idempotent producer requests one, and until the block arrives it refuses
    each such producer with a retriable error that librdkafka reports as a warning.
    """
    create_topic(container_name, port, ModuleCtx.Warm_Up_Topic)

    command = [
        'docker', 'exec', '-i', container_name,
        f'{ModuleCtx.Kafka_Bin_Dir}/kafka-console-producer.sh',
        '--bootstrap-server', f'localhost:{port}',
        '--topic', ModuleCtx.Warm_Up_Topic,
        '--command-property', 'enable.idempotence=true',
        '--command-property', 'acks=all',
    ]

    result = subprocess.run(command, input=ModuleCtx.Warm_Up_Message, capture_output=True, check=False)

    if result.returncode != 0:
        output = result.stdout.decode('utf-8') + result.stderr.decode('utf-8')
        raise Exception(f'Could not warm up the producer IDs of `{container_name}`: `{output.strip()}`')

# ################################################################################################################################

def run_kafka_tool(container_name:'str', tool:'str', arguments:'strlist', port:'int') -> 'str':
    """ Runs one of the Kafka CLI tools inside a container and returns what it printed.
    """
    command = [
        'docker', 'exec', container_name,
        f'{ModuleCtx.Kafka_Bin_Dir}/{tool}',
        '--bootstrap-server', f'localhost:{port}',
    ]
    command.extend(arguments)

    result = subprocess.run(command, capture_output=True, check=False)

    stdout = result.stdout.decode('utf-8')
    stderr = result.stderr.decode('utf-8')

    if result.returncode != 0:
        raise Exception(f'Could not run `{tool} {arguments}` in `{container_name}`, stdout: `{stdout}`, stderr: `{stderr}`')

    out = stdout
    return out

# ################################################################################################################################

def create_topic(
    container_name:'str',
    port:'int',
    topic:'str',
    partitions:'int'=ModuleCtx.Default_Partitions,
    replication_factor:'int'=1,
    config:'strdict | None'=None,
    ) -> 'None':
    """ Creates a topic inside the container - consumers subscribed to a topic that does not exist yet
    would only discover it on their next metadata refresh, which is minutes away by default.
    """
    arguments = [
        '--create',
        '--topic', topic,
        '--partitions', str(partitions),
        '--replication-factor', str(replication_factor),
    ]

    for key, value in (config or {}).items():
        arguments.extend(['--config', f'{key}={value}'])

    _ = run_kafka_tool(container_name, 'kafka-topics.sh', arguments, port)

# ################################################################################################################################

def tls_properties(tls:'KafkaTLS') -> 'strdict':
    """ The broker properties that make a TLS listener read its PEM certificates and require a client certificate.
    """
    config_dir = ModuleCtx.Config_Dir
    broker_pem_name = os.path.basename(tls.broker_pem)
    ca_cert_name = os.path.basename(tls.ca_cert)

    out = {
        'ssl.keystore.type': 'PEM',
        'ssl.keystore.location': f'{config_dir}/{broker_pem_name}',
        'ssl.truststore.type': 'PEM',
        'ssl.truststore.location': f'{config_dir}/{ca_cert_name}',
        'ssl.client.auth': 'required',
    }

    return out

# ################################################################################################################################

def write_server_properties(directory:'str', properties:'strdict') -> 'None':
    """ Writes the broker's configuration file where the container's mount will find it.
    """
    lines = [f'{key}={value}' for key, value in properties.items()]
    path = os.path.join(directory, 'server.properties')

    with open(path, 'w') as f:
        _ = f.write('\n'.join(lines) + '\n')

    os.chmod(path, 0o644)

# ################################################################################################################################

def _run_container(container_name:'str', command:'strlist') -> 'None':
    """ Starts a container. When a host port it publishes is taken, the container that docker run created
    but could not start is removed, so that another attempt can use the same name.
    """
    try:
        run_container(command)
    except PortInUse:
        _remove_stale_container(container_name)
        raise

# ################################################################################################################################

def new_config_directory() -> 'str':
    """ A directory the container's user can read - the certificates and server.properties of one broker go there.
    """
    out = mkdtemp(prefix=ModuleCtx.Config_Prefix)
    os.chmod(out, 0o755)
    return out

# ################################################################################################################################

def start_kafka() -> 'KafkaServer':
    """ Starts a single-node KRaft Kafka container that clients on the host reach through localhost,
    over a plaintext listener and over a TLS one.
    """
    name_reservation = reserve_container_name(ModuleCtx.Kafka_Container_Prefix)
    container_name = name_reservation.name
    controller_port = ModuleCtx.Controller_Port

    config_dir = new_config_directory()
    tls = generate_kafka_tls(config_dir)
    tls_config = tls_properties(tls)

    def start(port:'int') -> 'PortReservation':
        """ Starts the container with the plaintext listener on the port and the TLS listener on a port
        reserved here, and returns the reservation of the TLS port.
        """
        ssl_port_reservation = reserve_port(ModuleCtx.SSL_Port_Purpose)
        ssl_port = ssl_port_reservation.port

        # Starting a container is silent and can take a while, e.g. when the image needs to be pulled first,
        # which is why each phase reports itself.
        print(f'Starting Kafka container {container_name} on ports {port} and {ssl_port}', flush=True)

        # The broker listens on the same ports inside and outside the container,
        # which keeps the advertised listeners valid for host clients and in-container tools alike.
        properties = {
            'node.id': '1',
            'process.roles': 'broker,controller',
            'listeners': f'PLAINTEXT://0.0.0.0:{port},SSL://0.0.0.0:{ssl_port},CONTROLLER://0.0.0.0:{controller_port}',
            'advertised.listeners': f'PLAINTEXT://localhost:{port},SSL://localhost:{ssl_port}',
            'controller.listener.names': 'CONTROLLER',
            'inter.broker.listener.name': 'PLAINTEXT',
            'controller.quorum.voters': f'1@localhost:{controller_port}',
            'listener.security.protocol.map': 'PLAINTEXT:PLAINTEXT,SSL:SSL,CONTROLLER:PLAINTEXT',
            'offsets.topic.replication.factor': '1',
            'transaction.state.log.replication.factor': '1',
            'transaction.state.log.min.isr': '1',
            'share.coordinator.state.topic.replication.factor': '1',
            'share.coordinator.state.topic.min.isr': '1',
            'group.initial.rebalance.delay.ms': '0',
            'auto.create.topics.enable': 'true',
            'log.dirs': '/tmp/kraft-combined-logs',
        }
        properties.update(tls_config)
        write_server_properties(config_dir, properties)

        command:'strlist' = [
            'docker', 'run', '-d', '--rm',
            '--name', container_name,
            '-v', f'{config_dir}:{ModuleCtx.Config_Dir}:ro',
            '-p', f'{port}:{port}',
            '-p', f'{ssl_port}:{ssl_port}',
            ModuleCtx.Kafka_Image,
        ]

        # A taken port has both ports reserved anew in the next attempt.
        try:
            _run_container(container_name, command)
        except PortInUse:
            ssl_port_reservation.release()
            raise

        out = ssl_port_reservation
        return out

    reserved = start_on_reserved_port(ModuleCtx.Kafka_Port_Purpose, start)

    port_reservation = reserved.reservation
    ssl_port_reservation:'PortReservation' = reserved.result

    port = port_reservation.port
    ssl_port = ssl_port_reservation.port

    # Wait until the broker responds to a metadata request
    print(f'Waiting for Kafka container {container_name} to accept connections', flush=True)
    wait_until_ready(container_name, port)
    warm_up_producer_ids(container_name, port)
    print(f'Kafka container {container_name} is ready', flush=True)

    out = KafkaServer(
        container_name=container_name,
        address=f'localhost:{port}',
        ssl_address=f'localhost:{ssl_port}',
        port=port,
        ssl_port=ssl_port,
        tls=tls,
        name_reservation=name_reservation,
        port_reservation=port_reservation,
        ssl_port_reservation=ssl_port_reservation,
    )

    return out

# ################################################################################################################################

def stop_kafka(server:'KafkaServer') -> 'None':
    """ Stops the container of a broker and releases its name and its ports once it no longer listens.
    """
    stop_container(server.container_name)

    server.ssl_port_reservation.release()
    server.port_reservation.release()
    server.name_reservation.release()

# ################################################################################################################################
# ################################################################################################################################
