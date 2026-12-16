# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import subprocess
from typing import NamedTuple
from uuid import uuid4

# Zato
from live_containers.ready import wait_until
from live_kafka.containers import _run_container, create_topic, ModuleCtx, new_config_directory, tls_properties, \
    write_server_properties
from live_kafka.tls import generate_kafka_tls
from zato.common.test.reservation import PortInUse, reserve_container_name, reserve_network_name, reserve_port, \
    start_on_reserved_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from live_kafka.tls import KafkaTLS
    from zato.common.test.reservation import Reservation
    from zato.common.typing_ import any_, strdict, strlist

    # What the confluent-kafka clients take their configuration as
    kafka_config = dict[str, str | int | float | bool]

    # The reservations of the names and ports of a cluster
    reservation_list = list[Reservation]

# ################################################################################################################################
# ################################################################################################################################

class ClusterCtx:

    # Prefix of the Docker network the instances find each other on - each is reachable by its container name
    Network_Prefix = 'zato-kafka-cluster-network'

    # Prefix of the container name of each instance
    Container_Prefix = 'zato-kafka-cluster'

    # Purposes of the host ports of each instance, one for plaintext and one for TLS
    Plaintext_Port_Purpose = 'Kafka cluster plaintext listener'
    SSL_Port_Purpose       = 'Kafka cluster TLS listener'

    # In-container ports of the listeners that only other instances use
    Internal_Port = 29090
    Controller_Port = 29093

    # Where the shared certificates are mounted in every instance
    Certificates_Dir = '/mnt/shared/certs'

    # The cluster id every instance must agree on
    Cluster_Id = 'ZatoKafkaClusterTest0001'

    # How long one metadata request from the host may take
    Metadata_Timeout = 5.0

    # How long a follower may lag before the leader drops it from the in-sync set
    Replica_Lag_Max_Ms = 120_000

# ################################################################################################################################
# ################################################################################################################################

class KafkaInstance(NamedTuple):
    index: int
    node_id: int
    container_name: str
    address: str
    ssl_address: str

# ################################################################################################################################
# ################################################################################################################################

class KafkaCluster:
    """ N Kafka containers on one Docker network, each a combined broker and controller. Instances can be stopped,
    started, paused and resumed one at a time, each call returning once the cluster's own metadata agrees.
    """

    def __init__(
        self,
        instances:'list[KafkaInstance]',
        tls:'KafkaTLS',
        network_name:'str',
        reservations:'reservation_list',
        ) -> 'None':
        self.instances = instances
        self.tls = tls
        self.network_name = network_name

        # The names and ports held for as long as the containers and the network exist
        self.reservations = reservations
        self.bootstrap = ','.join(instance.address for instance in instances)
        self.ssl_bootstrap = ','.join(instance.ssl_address for instance in instances)

        # What each instance is doing right now, so a teardown knows which ones to unpause first
        self._is_paused:'dict[int, bool]' = {instance.index: False for instance in instances}
        self._is_running:'dict[int, bool]' = {instance.index: True for instance in instances}

# ################################################################################################################################

    def __getitem__(self, index:'int') -> 'KafkaInstance':
        return self.instances[index]

# ################################################################################################################################

    def running_instances(self) -> 'list[KafkaInstance]':
        """ The instances that are up and not paused - the ones a request from the host can reach.
        """
        out = [elem for elem in self.instances if self._is_running[elem.index] and not self._is_paused[elem.index]]
        return out

# ################################################################################################################################

    def _running_bootstrap(self) -> 'str':
        """ A bootstrap string of the reachable instances only, so a metadata request never waits on a paused one.
        """
        running = self.running_instances()

        if not running:
            raise Exception('No Kafka instance is running')

        out = ','.join(elem.address for elem in running)
        return out

# ################################################################################################################################

    def metadata(self, topic:'str | None'=None) -> 'any_':
        """ The cluster's view of itself as the reachable instances report it.
        """
        from confluent_kafka.admin import AdminClient

        config:'kafka_config' = {
            'bootstrap.servers': self._running_bootstrap(),
            'socket.timeout.ms': int(ClusterCtx.Metadata_Timeout * 1000),
        }
        admin = AdminClient(config)
        out = admin.list_topics(topic=topic, timeout=ClusterCtx.Metadata_Timeout)

        return out

# ################################################################################################################################

    def live_node_ids(self) -> 'set[int]':
        """ The node ids the cluster currently lists as its members - a fenced or stopped instance is not among them.
        """
        out = set(self.metadata().brokers)
        return out

# ################################################################################################################################

    def leader_of(self, topic:'str', partition:'int') -> 'int':
        """ The index of the instance leading a partition, -1 when the partition has no leader right now.
        """
        metadata = self.metadata(topic)
        leader_node_id = metadata.topics[topic].partitions[partition].leader

        for instance in self.instances:
            if instance.node_id == leader_node_id:
                return instance.index

        return -1

# ################################################################################################################################

    def coordinator_of(self, group_id:'str') -> 'int':
        """ The index of the instance coordinating a consumer group - the one whose going away makes the group rebalance.
        """
        from confluent_kafka.admin import AdminClient

        config:'kafka_config' = {
            'bootstrap.servers': self._running_bootstrap(),
            'socket.timeout.ms': int(ClusterCtx.Metadata_Timeout * 1000),
        }
        admin = AdminClient(config)
        futures = admin.describe_consumer_groups([group_id], request_timeout=ClusterCtx.Metadata_Timeout)
        description = futures[group_id].result()
        node_id = description.coordinator.id

        for instance in self.instances:
            if instance.node_id == node_id:
                return instance.index

        raise Exception(f'No instance has node id {node_id}, the coordinator of `{group_id}`')

# ################################################################################################################################

    def end_offset(self, topic:'str', partition:'int'=0) -> 'int':
        """ The offset the next message appended to a partition will take, as the reachable instances report it.
        """
        from confluent_kafka import Consumer, TopicPartition

        config = {
            'bootstrap.servers': self._running_bootstrap(),
            'group.id': f'zato-test-offsets-{uuid4().hex}',
            'socket.timeout.ms': int(ClusterCtx.Metadata_Timeout * 1000),
        }
        consumer = Consumer(config)

        try:
            _, out = consumer.get_watermark_offsets(TopicPartition(topic, partition), timeout=ClusterCtx.Metadata_Timeout)
        finally:
            consumer.close()

        return out

# ################################################################################################################################

    def wait_until_leader_moves(self, topic:'str', partition:'int', away_from:'int') -> 'int':
        """ Waits until a partition has a leader other than the given instance and returns the new leader's index.
        """
        def _check() -> 'bool':
            leader = self.leader_of(topic, partition)
            return leader not in (-1, away_from)

        wait_until(_check, f'a new leader of {topic}/{partition}')
        out = self.leader_of(topic, partition)

        return out

# ################################################################################################################################

    def _wait_until_member(self, index:'int', is_member:'bool') -> 'None':
        """ Waits until the cluster's metadata does or does not list an instance.
        """
        node_id = self.instances[index].node_id
        what = 'join' if is_member else 'leave'

        # With nothing left running there is nobody to ask, and a cluster that is down lists no one
        if not self.running_instances():
            return

        def _check() -> 'bool':
            return (node_id in self.live_node_ids()) is is_member

        wait_until(_check, f'Kafka instance {index} to {what} the cluster')

# ################################################################################################################################

    def wait_until_all_in_sync(self, topic:'str') -> 'None':
        """ Waits until every partition of a topic has all its replicas in sync, so a stopped and restarted instance
        has caught up before a test goes on.
        """
        def _check() -> 'bool':
            metadata = self.metadata(topic)
            for partition in metadata.topics[topic].partitions.values():
                if set(partition.isrs) != set(partition.replicas):
                    return False
            return True

        wait_until(_check, f'all replicas of {topic} to be in sync')

# ################################################################################################################################

    def stop_instance(self, index:'int') -> 'None':
        """ Stops an instance - the container keeps its data so start_instance brings the same instance back.
        """
        instance = self.instances[index]
        print(f'Stopping Kafka instance {index} ({instance.container_name})', flush=True)

        if self._is_paused[index]:
            _ = subprocess.run(['docker', 'unpause', instance.container_name], capture_output=True, check=False)
            self._is_paused[index] = False

        _ = subprocess.run(['docker', 'stop', instance.container_name], capture_output=True, check=False)
        self._is_running[index] = False

        self._wait_until_member(index, False)

# ################################################################################################################################

    def kill_instance(self, index:'int', *, needs_wait:'bool'=True) -> 'None':
        """ Kills an instance outright, paused or not - what it had in its socket buffers but had not read yet is gone
        with it, which a graceful stop would let it finish first. The data on disk stays, so start_instance brings
        the same instance back. A test that has every other instance paused asks not to wait, since nothing can
        answer about the membership until it resumes them.
        """
        instance = self.instances[index]
        print(f'Killing Kafka instance {index} ({instance.container_name})', flush=True)

        _ = subprocess.run(['docker', 'kill', '--signal', 'KILL', instance.container_name], capture_output=True, check=False)
        self._is_paused[index] = False
        self._is_running[index] = False

        if needs_wait:
            self._wait_until_member(index, False)

# ################################################################################################################################

    def start_instance(self, index:'int', *, needs_wait:'bool'=True) -> 'None':
        """ Starts a stopped instance again and waits until the cluster lists it - unless told not to, which is for
        starting several at once when the ones that are up are too few to answer about anything.
        """
        instance = self.instances[index]
        print(f'Starting Kafka instance {index} ({instance.container_name})', flush=True)

        result = subprocess.run(['docker', 'start', instance.container_name], capture_output=True, check=False)

        if result.returncode != 0:
            stderr = result.stderr.decode('utf-8')
            raise Exception(f'Could not start `{instance.container_name}`, stderr: `{stderr}`')

        self._is_running[index] = True

        if needs_wait:
            self._wait_until_member(index, True)

# ################################################################################################################################

    def pause_instance(self, index:'int') -> 'None':
        """ Freezes an instance - its ports stay open but nothing answers, which is what a hung instance looks like.
        Returns once the rest of the cluster has fenced it.
        """
        instance = self.instances[index]
        print(f'Pausing Kafka instance {index} ({instance.container_name})', flush=True)

        _ = subprocess.run(['docker', 'pause', instance.container_name], capture_output=True, check=False)
        self._is_paused[index] = True

        self._wait_until_member(index, False)

# ################################################################################################################################

    def pause_instance_now(self, index:'int') -> 'None':
        """ Freezes an instance without waiting for the cluster to notice - for tests that need the pause
        to land between a confirmation and the replication that would have followed it.
        """
        instance = self.instances[index]
        _ = subprocess.run(['docker', 'pause', instance.container_name], capture_output=True, check=False)
        self._is_paused[index] = True

# ################################################################################################################################

    def resume_instance(self, index:'int', *, needs_wait:'bool'=True) -> 'None':
        """ Thaws a paused instance and waits until the cluster lists it again.
        """
        instance = self.instances[index]
        print(f'Resuming Kafka instance {index} ({instance.container_name})', flush=True)

        _ = subprocess.run(['docker', 'unpause', instance.container_name], capture_output=True, check=False)
        self._is_paused[index] = False

        if needs_wait:
            self._wait_until_member(index, True)

# ################################################################################################################################

    def restore_all(self) -> 'None':
        """ Brings every instance back to running and unpaused, whatever state a test left it in.
        """
        # Every paused or stopped one is brought back before any is waited for - the first one back cannot answer on its own
        paused = [instance.index for instance in self.instances if self._is_paused[instance.index]]
        stopped = [instance.index for instance in self.instances if not self._is_running[instance.index]]

        for index in paused:
            self.resume_instance(index, needs_wait=False)

        for index in stopped:
            self.start_instance(index, needs_wait=False)

        for index in paused + stopped:
            self._wait_until_member(index, True)

# ################################################################################################################################

    def create_topic(
        self,
        topic:'str',
        partitions:'int'=ModuleCtx.Default_Partitions,
        replication_factor:'int | None'=None,
        config:'strdict | None'=None,
        ) -> 'None':
        """ Creates a topic through a reachable instance, replicated to every instance unless told otherwise.
        """
        instance = self.running_instances()[0]
        port = int(instance.address.rsplit(':', 1)[1])
        replication_factor = replication_factor or len(self.instances)

        create_topic(instance.container_name, port, topic, partitions, replication_factor, config)

# ################################################################################################################################

    def stop(self) -> 'None':
        """ Removes every container and the network, and releases their names and ports - the containers
        were not started with --rm because a stopped one has to be startable again.
        """
        for instance in self.instances:
            _ = subprocess.run(['docker', 'rm', '-f', '-v', instance.container_name], capture_output=True, check=False)

        _ = subprocess.run(['docker', 'network', 'rm', self.network_name], capture_output=True, check=False)

        for reservation in self.reservations:
            reservation.release()

# ################################################################################################################################
# ################################################################################################################################

def _cluster_instance(index:'int', container_name:'str', plaintext_port:'int', ssl_port:'int') -> 'KafkaInstance':
    """ The names and host addresses of one instance - node ids start from 1 as Kafka's own examples do.
    """
    node_id = index + 1

    out = KafkaInstance(
        index=index,
        node_id=node_id,
        container_name=container_name,
        address=f'localhost:{plaintext_port}',
        ssl_address=f'localhost:{ssl_port}',
    )

    return out

# ################################################################################################################################

def _cluster_voters(container_names:'strlist') -> 'str':
    """ The controller quorum of all the instances, each reachable by its container name - node ids start from 1.
    """
    controller_port = ClusterCtx.Controller_Port
    voters:'strlist' = []

    for index, container_name in enumerate(container_names):
        node_id = index + 1
        voter = f'{node_id}@{container_name}:{controller_port}'
        voters.append(voter)

    out = ','.join(voters)
    return out

# ################################################################################################################################

def _cluster_properties(instance:'KafkaInstance', instance_count:'int', voters:'str', tls:'KafkaTLS') -> 'strdict':
    """ The configuration of one cluster instance - clients from the host use the per-instance localhost ports,
    the instances talk to each other by container name on the internal and controller listeners.
    """
    plaintext_port = instance.address.rsplit(':', 1)[1]
    ssl_port = instance.ssl_address.rsplit(':', 1)[1]
    internal_port = ClusterCtx.Internal_Port
    controller_port = ClusterCtx.Controller_Port

    out = {
        'node.id': str(instance.node_id),
        'process.roles': 'broker,controller',
        'listeners': (
            f'PLAINTEXT://0.0.0.0:{plaintext_port},SSL://0.0.0.0:{ssl_port},'
            f'INTERNAL://0.0.0.0:{internal_port},CONTROLLER://0.0.0.0:{controller_port}'
        ),
        'advertised.listeners': (
            f'PLAINTEXT://localhost:{plaintext_port},SSL://localhost:{ssl_port},'
            f'INTERNAL://{instance.container_name}:{internal_port}'
        ),
        'controller.listener.names': 'CONTROLLER',
        'inter.broker.listener.name': 'INTERNAL',
        'controller.quorum.voters': voters,
        'listener.security.protocol.map': 'PLAINTEXT:PLAINTEXT,SSL:SSL,INTERNAL:PLAINTEXT,CONTROLLER:PLAINTEXT',
        'default.replication.factor': str(instance_count),
        'offsets.topic.replication.factor': str(instance_count),
        'transaction.state.log.replication.factor': str(instance_count),
        'transaction.state.log.min.isr': str(instance_count - 1),
        'share.coordinator.state.topic.replication.factor': str(instance_count),
        'share.coordinator.state.topic.min.isr': str(instance_count - 1),
        'min.insync.replicas': str(instance_count - 1),
        # A paused follower stays in sync for this long, so a test that pauses one for a while sees the leader
        # wait for it rather than shrink the in-sync set under it - a stopped instance leaves the set at once regardless
        'replica.lag.time.max.ms': str(ClusterCtx.Replica_Lag_Max_Ms),
        'group.initial.rebalance.delay.ms': '0',
        'auto.create.topics.enable': 'true',
        'log.dirs': '/tmp/kraft-combined-logs',
    }

    # The certificates are shared by all the instances and mounted apart from each one's own configuration
    for key, value in tls_properties(tls).items():
        out[key] = value.replace(ModuleCtx.Config_Dir, ClusterCtx.Certificates_Dir)

    return out

# ################################################################################################################################

def _wait_until_cluster_ready(cluster:'KafkaCluster') -> 'None':
    """ Waits until every instance is a member - a quorum that has not formed yet answers nothing at all.
    """
    expected = {instance.node_id for instance in cluster.instances}

    def _check() -> 'bool':
        return cluster.live_node_ids() == expected

    wait_until(_check, f'all {len(expected)} Kafka instances to join the cluster')

# ################################################################################################################################

def _start_cluster_instance(
    index:'int',
    container_name:'str',
    instance_count:'int',
    voters:'str',
    network_name:'str',
    certificates_dir:'str',
    tls:'KafkaTLS',
    reservations:'reservation_list',
    ) -> 'KafkaInstance':
    """ Starts the container of one instance with its plaintext and TLS listeners on reserved host ports,
    and adds the reservations of both ports to the ones given on input.
    """
    config_dir = new_config_directory()

    def start(port:'int') -> 'KafkaInstance':
        """ Starts the container with the plaintext listener on the port and the TLS listener on a port reserved here.
        """
        ssl_port_reservation = reserve_port(ClusterCtx.SSL_Port_Purpose)
        ssl_port = ssl_port_reservation.port

        instance = _cluster_instance(index, container_name, port, ssl_port)
        properties = _cluster_properties(instance, instance_count, voters, tls)
        write_server_properties(config_dir, properties)

        command:'strlist' = [
            'docker', 'run', '-d',
            '--name', container_name,
            '--network', network_name,
            '-e', f'CLUSTER_ID={ClusterCtx.Cluster_Id}',
            '-v', f'{config_dir}:{ModuleCtx.Config_Dir}:ro',
            '-v', f'{certificates_dir}:{ClusterCtx.Certificates_Dir}:ro',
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

        reservations.append(ssl_port_reservation)

        out = instance
        return out

    reserved = start_on_reserved_port(ClusterCtx.Plaintext_Port_Purpose, start)
    reservations.append(reserved.reservation)

    out:'KafkaInstance' = reserved.result
    return out

# ################################################################################################################################

def start_kafka_cluster(instance_count:'int'=3) -> 'KafkaCluster':
    """ Starts N KRaft Kafka containers on one Docker network with a quorum of all N controllers.
    Topics are replicated to every instance and need N minus 1 of them in sync for a write with all confirmations.
    """
    print(f'Starting a Kafka cluster of {instance_count} instances', flush=True)

    reservations:'reservation_list' = []

    # The network and each container get a name of their own ..
    network_reservation = reserve_network_name(ClusterCtx.Network_Prefix)
    network_name = network_reservation.name
    reservations.append(network_reservation)

    container_names:'strlist' = []

    for _ in range(instance_count):
        name_reservation = reserve_container_name(ClusterCtx.Container_Prefix)
        container_names.append(name_reservation.name)
        reservations.append(name_reservation)

    # .. which is how the controllers find each other.
    voters = _cluster_voters(container_names)

    result = subprocess.run(['docker', 'network', 'create', network_name], capture_output=True, check=False)

    if result.returncode != 0:
        stderr = result.stderr.decode('utf-8')
        raise Exception(f'Could not create network `{network_name}`, stderr: `{stderr}`')

    # One set of certificates for all of them - the server certificate is for localhost, which every instance is to the host
    certificates_dir = new_config_directory()
    tls = generate_kafka_tls(certificates_dir)

    instances:'list[KafkaInstance]' = []

    for index, container_name in enumerate(container_names):
        instance = _start_cluster_instance(
            index,
            container_name,
            instance_count,
            voters,
            network_name,
            certificates_dir,
            tls,
            reservations,
        )
        instances.append(instance)

    cluster = KafkaCluster(instances, tls, network_name, reservations)

    print('Waiting for the Kafka cluster to form', flush=True)
    _wait_until_cluster_ready(cluster)
    print(f'Kafka cluster is ready at {cluster.bootstrap}', flush=True)

    return cluster

# ################################################################################################################################
# ################################################################################################################################
