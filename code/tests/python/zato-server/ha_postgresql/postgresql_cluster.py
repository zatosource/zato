# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The PostgreSQL database that both nodes of a pair share as the Zato database - a primary
# with TLS and two standbys streaming from it, each built from a base backup of the primary, with each commit
# waiting for the first standby that streams. The containers are on the network of the pair, and the nodes reach
# the instance accepting writes under a network alias that a failover moves to the promoted standby.

# stdlib
import logging
import os
import shutil
import time

# Zato
from topology import Backend, docker, remove_container
from zato.common.crypto.api import CryptoManager
from zato.common.test.pubsub_certs import generate_certificates
from zato.common.test.pubsub_database import _directory_mode, _shm_size, connect, get_container_settings, \
    ModuleCtx as DatabaseCtx, PubSubDatabase, PubSubDBMode, write_tls_setup_script
from zato.common.test.pubsub_replication import _primary_settings, _write_replication_script
from zato.common.test.reliability.lazyfs import LazyFSMount
from zato.common.test.reservation import reserve_container_name
from zato.common.test.sql_conformance.disk import get_disk_dir

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.test.reservation import NameReservation
    from zato.common.typing_ import any_, strlist

# ################################################################################################################################
# ################################################################################################################################

name_reservation_list = list['NameReservation']

# ################################################################################################################################
# ################################################################################################################################

logger = logging.getLogger('zato.test.ha_postgresql.cluster')

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The instances, by the name under which each streams from the primary, and their addresses on the network
    Instance_IPs = {
        'p1': '10.231.77.12',
        's1': '10.231.77.13',
        's2': '10.231.77.14',
    }

    # The instance that is the primary when the cluster starts, and its standbys in the order of their priority
    First_Primary = 'p1'
    Standby_Names = ['s1', 's2']

    # Each commit waits for the first standby in this list that streams
    Synchronous_Standby_Names = 'FIRST 1 (s1, s2)'

    # The suffix of the name under which the base backup of a standby streams the WAL of the primary. The name differs
    # from the name of the standby, because the primary lists the replication connection of the base backup
    # in pg_stat_replication as streaming.
    Base_Backup_Name_Suffix = '_base_backup'

    # The name under which the nodes reach the instance accepting writes
    Endpoint_Name = 'postgresql'

    # The port of every instance
    Port = 5432

    # The prefix of the reserved name of the container of each instance, followed by the name of the instance
    Container_Prefix = 'zato-ha-test-postgresql'

    # Where each container keeps its data. The images of PostgreSQL 18 and later refuse a mount at this path
    # unless PGDATA names it.
    Container_Data_Dir = '/var/lib/postgresql/data'

    # The name of the directory on a disk of the host in which the instances keep their data
    Host_Data_Dir_Name = 'ha-postgresql'

    # The prefix of the reserved name of the container of LazyFS over the data of an instance, followed by the name
    # of the instance, and the suffix of the directory of its files
    LazyFS_Container_Prefix = 'zato-ha-test-lazyfs-postgresql'
    LazyFS_Dir_Suffix = '-lazyfs'

    # How long an instance may take to accept connections or to stream, and how long a promotion may take, in seconds
    Ready_Timeout = 120
    Promote_Timeout = 60

    # How often an instance is checked while the cluster waits for it, in seconds
    Poll_Interval = 0.5

    # How long an instance may take to shut down, in seconds
    Stop_Timeout = 10

# ################################################################################################################################
# ################################################################################################################################

class Instance:
    """ One PostgreSQL instance of the cluster and its container.
    """

    def __init__(self, name:'str', directory:'str') -> 'None':
        self.name = name
        self.ip = ModuleCtx.Instance_IPs[name]
        self.data_dir = os.path.join(directory, name)

        prefix = f'{ModuleCtx.Container_Prefix}-{name}'
        self.container = reserve_container_name(prefix)
        self.container_name = self.container.name

# ################################################################################################################################
# ################################################################################################################################

class PostgreSQLCluster(Backend):
    """ The primary and the two standbys of the Zato database of a pair.
    """

    def __init__(self, run_dir:'str', network_name:'str') -> 'None':
        self.network_name = network_name
        self.directory = os.path.join(run_dir, 'postgresql')
        self.certs_dir = os.path.join(self.directory, 'certs')
        self.ca_path = os.path.join(self.certs_dir, 'ca.crt')
        self.password = 'pubsub.' + CryptoManager.generate_hex_string()

        self.instances:'dict[str, Instance]' = {}
        self.container_names:'strlist' = []
        self.ips:'strlist' = []

        # LazyFS over the data of each instance that a test cuts the power of, by the name of the instance
        self.lazyfs_names:'strlist' = []
        self.mounts:'dict[str, LazyFSMount]' = {}
        self.lazyfs_containers:'name_reservation_list' = []

        # The instances sync their commits to a disk, as instances of a production system do
        self.host_data_dir = get_disk_dir(ModuleCtx.Host_Data_Dir_Name)

        for name in ModuleCtx.Instance_IPs:
            instance = Instance(name, self.host_data_dir)
            self.instances[name] = instance
            self.container_names.append(instance.container_name)
            self.ips.append(instance.ip)

        self.primary_name = ModuleCtx.First_Primary
        self.ip = self.instances[self.primary_name].ip

        # The test process reads the instance accepting writes at its address, over TLS ..
        self.database = PubSubDatabase(
            mode=PubSubDBMode.PostgreSQL_TLS,
            container_name=self.instances[self.primary_name].container_name,
            host=self.ip,
            port=ModuleCtx.Port,
            password=self.password,
            admin_username=DatabaseCtx.Username,
            admin_password=self.password,
            work_dir=self.directory,
            certs_dir=self.certs_dir,
        )

        self.database.env = {
            'Zato_Database_Host': self.ip,
            'Zato_Database_Port': str(ModuleCtx.Port),
            'Zato_Database_Username': DatabaseCtx.Username,
            'Zato_Database_Password': self.password,
            'Zato_Database_Name': DatabaseCtx.DB_Name,
            'Zato_Database_SSL': 'true',
            'Zato_Database_SSL_CA_File': self.ca_path,
        }

        # .. and the nodes reach it under the name of the endpoint.
        self.node_env = {
            'Zato_Database_Host': ModuleCtx.Endpoint_Name,
            'Zato_Database_Port': str(ModuleCtx.Port),
            'Zato_Database_Username': DatabaseCtx.Username,
            'Zato_Database_Password': self.password,
            'Zato_Database_Name': DatabaseCtx.DB_Name,
            'Zato_Database_SSL': 'true',
            'Zato_Database_SSL_CA_File': self.ca_path,
        }

# ################################################################################################################################

    def _write_files(self) -> 'tuple[str, str]':
        """ Writes the certificates and the init scripts of the primary, returning the paths of both scripts.
        """
        shutil.rmtree(self.directory, ignore_errors=True)
        shutil.rmtree(self.host_data_dir, ignore_errors=True)
        os.makedirs(self.certs_dir)
        os.chmod(self.directory, _directory_mode)
        os.chmod(self.certs_dir, _directory_mode)

        # The certificate is valid for the endpoint and for each instance, which a failover makes the endpoint ..
        host_names = [ModuleCtx.Endpoint_Name, 'localhost', '127.0.0.1']

        for instance in self.instances.values():
            host_names.append(instance.name)
            host_names.append(instance.ip)

        generate_certificates(self.certs_dir, host_names, DatabaseCtx.Username)

        # .. and the primary accepts connections and replication over TLS only.
        tls_script = os.path.join(self.certs_dir, 'tls-setup.sh')
        write_tls_setup_script(tls_script, False)

        replication_script = os.path.join(self.certs_dir, 'replication-setup.sh')
        _write_replication_script(replication_script, PubSubDBMode.PostgreSQL_TLS)

        out = (tls_script, replication_script)
        return out

# ################################################################################################################################

    def _network_args(self, instance:'Instance') -> 'strlist':
        out = [
            '--name', instance.container_name,
            '--hostname', instance.name,
            '--network', self.network_name,
            '--ip', instance.ip,
            '--user', f'{os.getuid()}:{os.getgid()}',
            '--shm-size', _shm_size,
            '-v', f'{instance.data_dir}:{ModuleCtx.Container_Data_Dir}',
            '-e', f'PGDATA={ModuleCtx.Container_Data_Dir}',
        ]

        return out

# ################################################################################################################################

    def _settings(self, extra_settings:'strlist') -> 'strlist':
        out = get_container_settings(self.database, extra_settings)
        return out

# ################################################################################################################################

    def _prepare_data_dir(self, instance:'Instance') -> 'None':
        """ Creates the empty data directory of an instance.
        """
        os.makedirs(instance.data_dir)
        os.chmod(instance.data_dir, 0o700)

# ################################################################################################################################

    def _move_to_lazyfs(self, instance:'Instance') -> 'None':
        """ Stops an instance, makes the data that it created the content of LazyFS, and starts it again on LazyFS.
        """
        _ = docker('stop', instance.container_name)

        prefix = f'{ModuleCtx.LazyFS_Container_Prefix}-{instance.name}'
        container = reserve_container_name(prefix)
        self.lazyfs_containers.append(container)

        work_dir = instance.data_dir + ModuleCtx.LazyFS_Dir_Suffix

        mount = LazyFSMount(container.name, self.host_data_dir, work_dir, instance.data_dir)
        mount.mount()

        self.mounts[instance.name] = mount

        _ = docker('start', instance.container_name)
        self._wait_until_ready(instance)

# ################################################################################################################################

    def _start_primary(self, tls_script:'str', replication_script:'str') -> 'None':
        instance = self.instances[self.primary_name]
        self._prepare_data_dir(instance)

        command = ['run', '-d']
        command.extend(self._network_args(instance))
        command.extend(['--network-alias', ModuleCtx.Endpoint_Name])
        command.extend(['-e', 'POSTGRES_USER=' + DatabaseCtx.Username])
        command.extend(['-e', 'POSTGRES_PASSWORD=' + self.password])
        command.extend(['-e', 'POSTGRES_DB=' + DatabaseCtx.DB_Name])
        command.extend(['-v', f'{self.certs_dir}:/certs-in:ro'])
        command.extend(['-v', f'{tls_script}:/docker-entrypoint-initdb.d/tls-setup.sh:ro'])
        command.extend(['-v', f'{replication_script}:/docker-entrypoint-initdb.d/replication-setup.sh:ro'])
        command.extend([DatabaseCtx.PostgreSQL_Image, 'postgres'])

        for setting in self._settings(_primary_settings()):
            command.extend(['-c', setting])

        _ = docker(*command)
        self._wait_until_ready(instance)

# ################################################################################################################################

    def _get_conninfo(self, application_name:'str') -> 'str':
        """ Returns how a standby, or its base backup, connects under the given name to the instance accepting writes,
        under the name of the endpoint.
        """
        out = f'host={ModuleCtx.Endpoint_Name} port={ModuleCtx.Port} user={DatabaseCtx.Username} ' + \
              f'password={self.password} application_name={application_name} sslmode=require'

        return out

# ################################################################################################################################

    def _start_standby(self, instance:'Instance') -> 'None':
        """ Builds a standby from a base backup of the primary and starts it streaming from the primary.
        """
        self._prepare_data_dir(instance)

        conninfo = self._get_conninfo(instance.name)
        base_backup_conninfo = self._get_conninfo(instance.name + ModuleCtx.Base_Backup_Name_Suffix)
        data_dir = ModuleCtx.Container_Data_Dir

        replication_settings = [
            'hot_standby=on',
            f'primary_conninfo={conninfo}',
            f'primary_slot_name={instance.name}',
        ]

        postgres_command = ['postgres', '-D', data_dir]

        for setting in self._settings(replication_settings):
            postgres_command.append(f'-c "{setting}"')

        # The base backup is taken at the first start only, and each later start of the container keeps the data it has.
        script = ' && '.join([
            f'{{ [ -f {data_dir}/PG_VERSION ] || ' +
            f'pg_basebackup -d "{base_backup_conninfo}" -D {data_dir} -X stream -c fast -C -S {instance.name} -R; }}',
            'exec ' + ' '.join(postgres_command),
        ])

        command = ['run', '-d']
        command.extend(self._network_args(instance))
        command.extend(['--entrypoint', 'bash', DatabaseCtx.PostgreSQL_Image, '-c', script])

        _ = docker(*command)

# ################################################################################################################################

    def start(self, is_synchronous:'bool', lazyfs_names:'strlist') -> 'None':
        """ Starts the primary and both standbys streaming from it, the instances of the given names on LazyFS,
        and if requested makes each commit wait for the first of the standbys.
        """
        self.lazyfs_names = lazyfs_names

        tls_script, replication_script = self._write_files()
        self._start_primary(tls_script, replication_script)

        for name in ModuleCtx.Standby_Names:
            self._start_standby(self.instances[name])

        self._wait_until_streaming(ModuleCtx.Standby_Names[0], 'async')
        self._wait_until_streaming(ModuleCtx.Standby_Names[1], 'async')

        # The initialization of the primary committed before any standby existed, so commits wait from here on.
        if is_synchronous:
            self.set_synchronous_standby_names(ModuleCtx.Synchronous_Standby_Names)
            self._wait_until_streaming(ModuleCtx.Standby_Names[0], 'sync')

        # The data that each instance on LazyFS created during the initialization becomes the content of LazyFS ..
        for name in lazyfs_names:
            self._move_to_lazyfs(self.instances[name])

        # .. and the standbys stream again in the state that they had before.
        if lazyfs_names:
            if is_synchronous:
                first_state = 'sync'
                second_state = 'potential'
            else:
                first_state = 'async'
                second_state = 'async'

            self._wait_until_streaming(ModuleCtx.Standby_Names[0], first_state)
            self._wait_until_streaming(ModuleCtx.Standby_Names[1], second_state)

        logger.info('PostgreSQL ready with primary %s at %s, synchronous: %s', self.primary_name, self.ip, is_synchronous)

# ################################################################################################################################

    def set_synchronous_standby_names(self, standby_names:'str') -> 'None':
        """ Sets the standbys that each commit on the primary waits for, an empty value making every standby asynchronous.
        """
        self._run_on_primary([
            f"alter system set synchronous_standby_names = '{standby_names}'",
            'select pg_reload_conf()',
        ])

        logger.info('PostgreSQL synchronous_standby_names set to `%s`', standby_names)

# ################################################################################################################################

    def _connect(self, instance:'Instance') -> 'any_':
        out = connect(self.database, host=instance.ip, port=ModuleCtx.Port, is_admin=True)
        return out

# ################################################################################################################################

    def _wait_until_ready(self, instance:'Instance') -> 'None':
        """ Waits until an instance accepts connections over TLS.
        """
        deadline = time.monotonic() + ModuleCtx.Ready_Timeout

        while True:
            try:
                connection = self._connect(instance)
                connection.close()
                return
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(ModuleCtx.Poll_Interval)

# ################################################################################################################################

    def _wait_until_streaming(self, standby_name:'str', expected_state:'str') -> 'None':
        """ Waits until the primary reports a standby as streaming in the expected synchronization state.
        """
        deadline = time.monotonic() + ModuleCtx.Ready_Timeout
        query = 'select state, sync_state from pg_stat_replication where application_name = %s'

        while True:
            connection = self._connect(self.instances[self.primary_name])
            cursor = connection.cursor()
            cursor.execute(query, (standby_name,))
            rows = cursor.fetchall()
            connection.close()

            for state, sync_state in rows:
                if state == 'streaming':
                    if sync_state == expected_state:
                        return

            if time.monotonic() > deadline:
                raise Exception(f'Standby {standby_name} is not streaming as {expected_state}, rows `{rows}`')

            time.sleep(ModuleCtx.Poll_Interval)

# ################################################################################################################################

    def _run_on_primary(self, statements:'strlist') -> 'None':
        """ Runs statements outside of a transaction on the instance accepting writes.
        """
        connection = self._connect(self.instances[self.primary_name])
        connection.autocommit = True
        cursor = connection.cursor()

        for statement in statements:
            cursor.execute(statement)

        connection.close()

# ################################################################################################################################

    def stop(self) -> 'None':
        """ Shuts the primary down, which makes the database unavailable to both nodes.
        """
        instance = self.instances[self.primary_name]
        _ = docker('stop', '-t', str(ModuleCtx.Stop_Timeout), instance.container_name)

# ################################################################################################################################

    def resume(self) -> 'None':
        """ Starts the stopped primary again, with its data and under the name of the endpoint.
        """
        instance = self.instances[self.primary_name]
        _ = docker('start', instance.container_name)
        self._wait_until_ready(instance)

# ################################################################################################################################

    def kill(self, name:'str') -> 'None':
        """ Ends an instance at once, the way a crash of its host would.
        """
        _ = docker('kill', self.instances[name].container_name)

# ################################################################################################################################

    def cut_power(self, names:'strlist') -> 'None':
        """ Ends the instances of the given names in one command and discards every write to their data
        that was not synced, the way a loss of power to their hosts would.
        """
        container_names:'strlist' = []

        for name in names:
            container_names.append(self.instances[name].container_name)

        _ = docker('kill', '--signal', 'KILL', *container_names)

        for name in names:
            self.mounts[name].discard_unsynced()

# ################################################################################################################################

    def restart(self, name:'str') -> 'None':
        """ Starts an ended instance again with the data it has on disk.
        """
        instance = self.instances[name]
        _ = docker('start', instance.container_name)
        self._wait_until_ready(instance)

# ################################################################################################################################

    def disconnect(self, name:'str') -> 'None':
        """ Removes an instance from the network, after which it reaches neither the primary nor the nodes.
        """
        _ = docker('network', 'disconnect', '--force', self.network_name, self.instances[name].container_name)

# ################################################################################################################################

    def _connect_to_network(self, instance:'Instance', options:'strlist') -> 'None':
        """ Connects an instance to the network again at its own address, with the given options of the connection,
        replacing the connection it has, if any.
        """
        _ = docker('network', 'disconnect', '--force', self.network_name, instance.container_name, check=False)
        network = self.network_name
        _ = docker('network', 'connect', '--ip', instance.ip, *options, network, instance.container_name)

# ################################################################################################################################

    def promote(self, name:'str') -> 'float':
        """ Promotes a standby whose primary is no longer reachable, moves the name of the endpoint to it
        and returns how long the promotion took, in seconds.
        """
        instance = self.instances[name]
        former = self.instances[self.primary_name]
        start = time.monotonic()

        # The former primary leaves the network, so that it never accepts a write after the promotion ..
        self.disconnect(former.name)

        # .. the standby is on the network under its own address only, including one that left it to fall behind ..
        self._connect_to_network(instance, [])

        # .. it is promoted ..
        connection = self._connect(instance)
        connection.autocommit = True
        cursor = connection.cursor()
        cursor.execute('select pg_promote(true, %s)', (ModuleCtx.Promote_Timeout,))
        row:'any_' = cursor.fetchone()
        connection.close()

        is_promoted = row[0]

        if not is_promoted:
            raise Exception(f'Standby {name} was not promoted')

        # .. and the nodes reach it under the name of the endpoint only once it accepts writes.
        self._connect_to_network(instance, ['--alias', ModuleCtx.Endpoint_Name])

        # The test process reads the promoted instance from now on, through each of the settings that name the primary.
        self.primary_name = name
        self.ip = instance.ip
        self.database.host = instance.ip
        self.database.container_name = instance.container_name
        self.database.env['Zato_Database_Host'] = instance.ip

        out = time.monotonic() - start
        logger.info('PostgreSQL standby %s promoted in %.2fs', name, out)

        return out

# ################################################################################################################################

    def remove(self) -> 'None':
        for instance in self.instances.values():
            remove_container(instance.container_name)
            instance.container.release()

        for mount in self.mounts.values():
            mount.unmount()

        self.mounts.clear()

        for container in self.lazyfs_containers:
            container.release()

        self.lazyfs_containers.clear()

        shutil.rmtree(self.host_data_dir, ignore_errors=True)

# ################################################################################################################################
# ################################################################################################################################
