# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# A replicated pub/sub database of a test session - a PostgreSQL primary, a streaming standby built from a base backup
# of the primary, and a TCP proxy that the processes of the test connect through. A failover promotes the standby
# and repoints the proxy, the way a managed database service moves its endpoint to the promoted server.
#
# In the managed modes, the processes resolve the endpoint host name through the DNS server of the session, which
# points it at the proxy, and a failover points it at the standby instead, the way the DNS of Amazon RDS and of Azure
# moves the endpoint of a Multi-AZ or zone-redundant instance. The standby listens on the port of the proxy, so that
# the port of the endpoint stays the same.

# stdlib
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from urllib.request import urlopen

# Zato
from zato.common.test.pubsub_database import _directory_mode, _shm_size, connect, get_container_address, \
     get_container_settings, get_runtime_dir, get_standby_container_name, get_standby_host, ModuleCtx, PubSubDBMode, \
     PubSubDatabase, start_pubsub_database, stop_database_threads, stop_pubsub_database
from zato.common.test.progress import report, WaitProgress
from zato.common.test.reservation import find_free_port
from zato.common.test.pubsub_profile import session_dns

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_, strlist, strstrdict

# ################################################################################################################################
# ################################################################################################################################

# The name under which the standby connects to the primary, which synchronous replication waits for.
_standby_name = 'standby1'

# The name under which the base backup streams the WAL of the primary. It differs from the name of the standby, because
# the primary lists the replication connection of the base backup in pg_stat_replication as streaming.
_base_backup_name = 'standby1_base_backup'

# How long the standby may take to be built and to stream from the primary, in seconds, and how often it is checked.
_ready_timeout = 300
_ready_poll_interval = 0.5

# How long a promotion may take, in seconds.
_promote_timeout = 60

# How long the proxy may take to listen, in seconds.
_proxy_ready_timeout = 30

# How long a command of the proxy may take, in seconds.
_proxy_command_timeout = 10

# The address that the proxy listens on.
_proxy_host = '127.0.0.1'

# ################################################################################################################################
# ################################################################################################################################

@dataclass
class ReplicatedDatabase:
    mode: 'str'
    is_sync: 'bool'
    primary: 'PubSubDatabase'
    standby_container: 'str' = ''
    standby_host: 'str' = 'localhost'
    standby_port: 'int' = 0
    standby_dir: 'str' = ''
    proxy_port: 'int' = 0
    control_port: 'int' = 0
    proxy_process: 'any_' = None
    proxy_log: 'str' = ''
    is_promoted: 'bool' = False
    env: 'strstrdict' = field(default_factory=dict)

# ################################################################################################################################
# ################################################################################################################################

def _write_replication_script(path:'str', mode:'str') -> 'None':
    """ Writes the init script that admits replication connections, over TLS only in the TLS modes.
    """
    if mode == PubSubDBMode.PostgreSQL:
        line = 'host replication all all scram-sha-256'
    else:
        line = 'hostssl replication all all scram-sha-256'

    script = '\n'.join([
        '#!/bin/bash',
        'set -e',
        f'echo "{line}" >> "$PGDATA"/pg_hba.conf',
        '',
    ])

    with open(path, 'w') as script_file:
        _ = script_file.write(script)

    os.chmod(path, _directory_mode)

# ################################################################################################################################

def _primary_settings() -> 'strlist':
    """ Returns the replication settings of the primary. Synchronous replication is turned on only once the standby
    streams, because the initialization of the container commits before any standby exists.
    """
    out = [
        'wal_level=replica',
        'max_wal_senders=10',
        'max_replication_slots=10',
        'hot_standby=on',
    ]

    return out

# ################################################################################################################################

def _connect_active_admin(database:'ReplicatedDatabase') -> 'any_':
    """ Opens a connection as the superuser to whichever server is the primary now, bypassing the proxy.
    """
    primary = database.primary

    if database.is_promoted:
        out = connect(primary, host=database.standby_host, port=database.standby_port, is_admin=True)
    else:
        out = connect(primary, is_admin=True)

    return out

# ################################################################################################################################

def _run_on_primary(database:'ReplicatedDatabase', statements:'strlist') -> 'None':
    """ Runs statements outside of a transaction on whichever server is the primary now, as its superuser.
    """
    connection = _connect_active_admin(database)
    connection.autocommit = True
    cursor = connection.cursor()

    for statement in statements:
        cursor.execute(statement)

    connection.close()

# ################################################################################################################################

def _get_conninfo(database:'ReplicatedDatabase', host:'str', port:'int', application_name:'str') -> 'str':
    """ Returns how a standby, or its base backup, connects under the given name to the server it streams from
    at the given address.
    """
    primary = database.primary

    if database.mode == PubSubDBMode.PostgreSQL:
        ssl_mode = 'disable'
    else:
        ssl_mode = 'require'

    out = f'host={host} port={port} user={primary.admin_username} password={primary.admin_password} ' + \
          f'application_name={application_name} sslmode={ssl_mode}'

    return out

# ################################################################################################################################

def _standby_conninfo(database:'ReplicatedDatabase', application_name:'str') -> 'str':
    """ Returns how the standby connects to the primary - through the port the primary publishes on the host,
    or to the address of the primary on the network of the containers in the managed modes.
    """
    primary = database.primary

    if primary.profile_name:
        host = get_container_address(primary.container_name)
    else:
        host = '127.0.0.1'

    out = _get_conninfo(database, host, primary.port, application_name)
    return out

# ################################################################################################################################

def _start_standby(database:'ReplicatedDatabase') -> 'None':
    """ Builds the standby from a base backup of the primary and starts it streaming from the primary.
    """
    primary = database.primary

    database.standby_container = get_standby_container_name(primary)
    database.standby_dir = os.path.join(primary.work_dir, 'standby')

    os.makedirs(database.standby_dir)
    os.chmod(database.standby_dir, 0o700)

    conninfo = _standby_conninfo(database, _standby_name)
    base_backup_conninfo = _standby_conninfo(database, _base_backup_name)
    data_dir = '/var/lib/postgresql/data'

    replication_settings = [
        f'port={database.standby_port}',
        'hot_standby=on',
        f'primary_conninfo={conninfo}',
        f'primary_slot_name={_standby_name}',
    ]

    settings = get_container_settings(primary, replication_settings)

    postgres_command = ['postgres', '-D', data_dir]
    for setting in settings:
        postgres_command.append(f'-c "{setting}"')

    script = ' && '.join([
        f'pg_basebackup -d "{base_backup_conninfo}" -D {data_dir} -X stream -c fast -C -S {_standby_name} -R',
        'exec ' + ' '.join(postgres_command),
    ])

    command:'strlist' = [
        'docker', 'run', '-d',
        '--name', database.standby_container,
        '--user', f'{os.getuid()}:{os.getgid()}',
        '--shm-size', _shm_size,
        '-v', f'{database.standby_dir}:{data_dir}',
        '--entrypoint', 'bash',
    ]

    # The standby of the managed modes is an instance of its own on the network of the containers ..
    if primary.profile_name:
        database.standby_host = get_standby_host(primary)

    # .. whereas the standby of the other modes listens on the host.
    else:
        command.extend(['--network', 'host'])

    command.append(ModuleCtx.PostgreSQL_Image)
    command.extend(['-c', script])

    report(f'Starting standby container {database.standby_container} from a base backup of the primary')
    _ = subprocess.run(command, check=True, capture_output=True)

    if primary.profile_name:
        runtime_dir = get_runtime_dir()
        address = get_container_address(database.standby_container)
        session_dns.register(runtime_dir, database.standby_host, address)

# ################################################################################################################################

def _wait_until_streaming(database:'ReplicatedDatabase', expected_state:'str') -> 'None':
    """ Waits until the primary reports the standby as streaming in the expected synchronization state.
    """
    deadline = time.monotonic() + _ready_timeout
    progress = WaitProgress(f'standby {database.standby_container} to stream in the {expected_state} state')

    while True:
        connection = _connect_active_admin(database)
        cursor = connection.cursor()
        cursor.execute('select state, sync_state from pg_stat_replication where application_name = %s', (_standby_name,))
        rows = cursor.fetchall()
        connection.close()

        for state, sync_state in rows:
            if state == 'streaming':
                if sync_state == expected_state:
                    progress.finish(f'Standby {database.standby_container} streams in the {expected_state} state')
                    return

        if time.monotonic() > deadline:
            raise Exception(f'Standby {database.standby_container} is not streaming, rows `{rows}`')

        progress.update()
        time.sleep(_ready_poll_interval)

# ################################################################################################################################
# ################################################################################################################################

def _get_primary_address(database:'ReplicatedDatabase') -> 'str':
    """ Returns the address of the primary that the proxy forwards to.
    """
    primary = database.primary

    if primary.profile_name:
        out = get_container_address(primary.container_name)
    else:
        out = _proxy_host

    return out

# ################################################################################################################################

def _start_proxy(database:'ReplicatedDatabase') -> 'None':
    """ Starts the TCP proxy in a process of its own, pointed at the primary.
    """
    database.control_port = find_free_port()
    database.proxy_log = os.path.join(database.primary.work_dir, 'proxy.log')

    upstream_host = _get_primary_address(database)

    command = [
        sys.executable, '-m', 'zato.common.test.tcp_proxy',
        '--listen-port', f'{database.proxy_port}',
        '--control-port', f'{database.control_port}',
        '--upstream-host', upstream_host,
        '--upstream-port', f'{database.primary.port}',
    ]

    report(f'Starting the TCP proxy on port {database.proxy_port}, pointed at {upstream_host}:{database.primary.port}')

    with open(database.proxy_log, 'wb') as log_file:
        database.proxy_process = subprocess.Popen(command, stdout=log_file, stderr=subprocess.STDOUT)

    deadline = time.monotonic() + _proxy_ready_timeout
    progress = WaitProgress(f'the TCP proxy to accept commands on port {database.control_port}')

    while True:
        try:
            _ = proxy_command(database, 'release')
            progress.finish(f'The TCP proxy accepts commands on port {database.control_port}')
            return
        except OSError:
            if time.monotonic() > deadline:
                raise
            progress.update()
            time.sleep(_ready_poll_interval)

# ################################################################################################################################

def proxy_command(database:'ReplicatedDatabase', command:'str') -> 'int':
    """ Sends one command to the control endpoint of the proxy and returns its numeric result.
    """
    with urlopen(f'http://127.0.0.1:{database.control_port}/{command}', timeout=_proxy_command_timeout) as response:
        out = int(response.read())

    return out

# ################################################################################################################################
# ################################################################################################################################

def _require_synchronous_standby(database:'ReplicatedDatabase') -> 'None':
    """ Makes each commit on the primary wait until the standby has the WAL of its transaction,
    including the commits issued before the standby streams, which wait until it does.
    """
    _run_on_primary(database, [
        f"alter system set synchronous_standby_names = '{_standby_name}'",
        'select pg_reload_conf()',
    ])

# ################################################################################################################################

def _make_synchronous(database:'ReplicatedDatabase') -> 'None':
    """ Makes each commit on the primary wait until the standby has the WAL of its transaction
    and waits until the standby confirms commits synchronously.
    """
    _require_synchronous_standby(database)
    _wait_until_streaming(database, 'sync')

# ################################################################################################################################

def start_replicated_database(label:'str', mode:'str', is_sync:'bool') -> 'ReplicatedDatabase':
    """ Starts a primary, a standby streaming from it and the proxy that the processes of the test connect through.
    """
    primary_label = f'{label}-primary'
    primary_settings = _primary_settings()
    primary = start_pubsub_database(primary_label, mode, extra_settings=primary_settings)

    out = ReplicatedDatabase(mode=mode, is_sync=is_sync, primary=primary)

    # The standby of the managed modes listens on the port of the proxy, which the endpoint keeps after a failover ..
    out.proxy_port = find_free_port()

    if primary.profile_name:
        out.standby_port = out.proxy_port
    else:
        out.standby_port = find_free_port()

    # .. the init scripts ran when the primary was created, so replication connections are admitted from here on ..
    script_path = os.path.join(primary.work_dir, 'replication-setup.sh')
    _write_replication_script(script_path, mode)

    report(f'Admitting replication connections on the primary {primary.container_name}')
    _ = subprocess.run(['docker', 'cp', script_path, f'{primary.container_name}:/tmp/replication-setup.sh'],
        check=True, capture_output=True)
    _ = subprocess.run(['docker', 'exec', '-e', 'PGDATA=/var/lib/postgresql/data', primary.container_name,
        'bash', '/tmp/replication-setup.sh'], check=True, capture_output=True)

    _run_on_primary(out, ['select pg_reload_conf()'])

    # .. the standby is built from a base backup of the primary ..
    _start_standby(out)
    _wait_until_streaming(out, 'async')

    # .. in synchronous mode, a commit returns only once the standby has the WAL of the transaction ..
    if is_sync:
        _make_synchronous(out)

    # .. and the processes of the test connect through the proxy, under the endpoint name in the managed modes.
    _start_proxy(out)

    out.env = dict(primary.env)
    out.env['Zato_Database_Port'] = f'{out.proxy_port}'

    if primary.profile_name:
        runtime_dir = get_runtime_dir()
        session_dns.register(runtime_dir, primary.endpoint, _proxy_host)

    return out

# ################################################################################################################################

def kill_primary(database:'ReplicatedDatabase') -> 'None':
    """ Ends the primary at once, the way a crash of its host would.
    """
    report(f'Killing the primary {database.primary.container_name}')
    _ = subprocess.run(['docker', 'kill', database.primary.container_name], check=True, capture_output=True)

# ################################################################################################################################

def stop_primary(database:'ReplicatedDatabase') -> 'None':
    """ Shuts the primary down, the way a restart or a maintenance event of the database service does.
    """
    report(f'Stopping the primary {database.primary.container_name}')
    _ = subprocess.run(['docker', 'stop', database.primary.container_name], check=True, capture_output=True)

# ################################################################################################################################

def start_primary(database:'ReplicatedDatabase') -> 'None':
    """ Starts the primary again and waits until it accepts connections. A primary of a managed mode may receive
    another address, which its host name and the proxy follow.
    """
    primary = database.primary

    report(f'Starting the primary {primary.container_name} again')
    _ = subprocess.run(['docker', 'start', primary.container_name], check=True, capture_output=True)

    if primary.profile_name:
        runtime_dir = get_runtime_dir()
        address = get_container_address(primary.container_name)
        session_dns.register(runtime_dir, primary.host, address)
        _ = proxy_command(database, f'upstream/{address}/{primary.port}')

    deadline = time.monotonic() + _ready_timeout
    progress = WaitProgress(f'the primary {primary.container_name} to accept connections')

    while True:
        try:
            connection = connect(primary)
            connection.close()
            progress.finish(f'The primary {primary.container_name} accepts connections')
            return
        except Exception:
            if time.monotonic() > deadline:
                raise
            progress.update()
            time.sleep(_ready_poll_interval)

# ################################################################################################################################

def promote_standby(database:'ReplicatedDatabase') -> 'float':
    """ Promotes the standby, repoints the endpoint at it and returns how long the promotion took, in seconds.
    """
    primary = database.primary
    start = time.monotonic()

    report(f'Promoting the standby {database.standby_container}')

    connection = connect(primary, host=database.standby_host, port=database.standby_port, is_admin=True)
    connection.autocommit = True
    cursor = connection.cursor()
    cursor.execute('select pg_promote(true, %s)', (_promote_timeout,))
    row:'any_' = cursor.fetchone()
    is_promoted = row[0]
    connection.close()

    if not is_promoted:
        raise Exception(f'Standby {database.standby_container} was not promoted')

    database.is_promoted = True

    # The endpoint name of a managed mode resolves to the standby from now on ..
    if primary.profile_name:
        runtime_dir = get_runtime_dir()
        address = get_container_address(database.standby_container)
        session_dns.register(runtime_dir, primary.endpoint, address)

    # .. whereas in the other modes, the proxy forwards to it.
    else:
        _ = proxy_command(database, f'upstream/{_proxy_host}/{database.standby_port}')

    out = time.monotonic() - start
    report(f'The standby {database.standby_container} was promoted in {out:.1f} s')

    return out

# ################################################################################################################################

def connect_active(database:'ReplicatedDatabase') -> 'any_':
    """ Opens a pg8000 connection to whichever server is the primary now, bypassing the proxy.
    """
    primary = database.primary

    if database.is_promoted:
        host = database.standby_host
        port = database.standby_port
    else:
        host = primary.host
        port = primary.port

    out = connect(primary, host=host, port=port)
    return out

# ################################################################################################################################

def stop_replicated_database(database:'ReplicatedDatabase') -> 'None':
    """ Stops the proxy and removes the standby, the primary and their data directories.
    """
    stop_database_threads()

    database.proxy_process.kill()
    _ = database.proxy_process.wait()

    report(f'Removing the standby {database.standby_container}')
    _ = subprocess.run(['docker', 'rm', '-f', '-v', database.standby_container], capture_output=True, check=False)
    stop_pubsub_database(database.primary)

# ################################################################################################################################
# ################################################################################################################################
