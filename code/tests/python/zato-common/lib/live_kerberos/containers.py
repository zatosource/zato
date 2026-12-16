# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import shutil
import subprocess
from functools import partial

# Zato
from live_containers.ready import ContainerExited, wait_until

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import strlist
    strlist = strlist

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # Docker details of the KDC the live tests run against
    KDC_Image            = 'debian:12-slim'
    KDC_Container_Prefix = 'zato-test-kdc'

    # The port of the KDC inside the container
    KDC_Container_Port = 88

    # The test realm and its principals
    Realm             = 'ZATO.TEST'
    Client_Principal  = 'zato-client@ZATO.TEST'
    Service_Principal = 'HTTP/localhost@ZATO.TEST'

    # The service principal in the host-based form that GSSAPI names use
    Service_SPN = 'HTTP@localhost'

    # A principal that exists nowhere, for negative tests
    Wrong_Principal = 'zato-wrong@ZATO.TEST'

    # The directory shared between the container and the host - the container writes
    # the keytabs and the readiness marker into it. The path is fixed so that server
    # processes can point KRB5_CONFIG at it before the KDC even runs.
    Shared_Dir = '/tmp/zato-test-kerberos'

    # Where the host-side krb5.conf is written - this is the file KRB5_CONFIG points to
    Krb5_Config_Path = os.path.join(Shared_Dir, 'krb5.conf')

    # Keytabs the container exports for the host to use
    Client_Keytab_Path  = os.path.join(Shared_Dir, 'client.keytab')
    Service_Keytab_Path = os.path.join(Shared_Dir, 'service.keytab')

    # The marker file the container touches once provisioning is complete
    Ready_Marker_Path = os.path.join(Shared_Dir, 'ready')

# ################################################################################################################################
# ################################################################################################################################

# The krb5.conf the host uses - the KDC port is the one that Docker published and UDP is disabled
# because Docker forwards the TCP port reliably. The credential cache lives in the shared
# directory so that recreating the KDC also discards tickets from its previous incarnation.
# The published port is known only once the container runs, which is why the file is a template.
_krb5_conf_host_template = f"""
[libdefaults]
    default_realm = {ModuleCtx.Realm}
    dns_lookup_kdc = false
    dns_lookup_realm = false
    udp_preference_limit = 1
    default_ccache_name = FILE:{ModuleCtx.Shared_Dir}/ccache

[realms]
    {ModuleCtx.Realm} = {{{{
        kdc = localhost:{{kdc_port}}
    }}}}
"""

# The krb5.conf the container itself uses - inside, the KDC listens on the standard port
_krb5_conf_container = f"""
[libdefaults]
    default_realm = {ModuleCtx.Realm}
    dns_lookup_kdc = false
    dns_lookup_realm = false

[realms]
    {ModuleCtx.Realm} = {{
        kdc = localhost:{ModuleCtx.KDC_Container_Port}
    }}
"""

# The KDC profile the container uses
_kdc_conf = f"""
[kdcdefaults]
    kdc_ports = 88
    kdc_tcp_ports = 88

[realms]
    {ModuleCtx.Realm} = {{
        database_name = /var/lib/krb5kdc/principal
        key_stash_file = /var/lib/krb5kdc/stash
        max_life = 12h 0m 0s
        max_renewable_life = 7d 0h 0m 0s
    }}
"""

# The script the container runs - it installs the KDC, provisions the realm,
# exports the keytabs, reports readiness and serves in the foreground.
_provision_script = f"""#!/bin/bash
set -e

export DEBIAN_FRONTEND=noninteractive

apt-get update -qq
apt-get install -y -qq krb5-kdc krb5-admin-server > /dev/null

export KRB5_CONFIG=/shared/krb5.container.conf
export KRB5_KDC_PROFILE=/shared/kdc.conf

kdb5_util create -s -r {ModuleCtx.Realm} -P zato.test.master

kadmin.local -r {ModuleCtx.Realm} -q 'addprinc -randkey {ModuleCtx.Client_Principal}'
kadmin.local -r {ModuleCtx.Realm} -q 'addprinc -randkey {ModuleCtx.Service_Principal}'

kadmin.local -r {ModuleCtx.Realm} -q 'ktadd -k /shared/client.keytab {ModuleCtx.Client_Principal}'
kadmin.local -r {ModuleCtx.Realm} -q 'ktadd -k /shared/service.keytab {ModuleCtx.Service_Principal}'

chmod 644 /shared/client.keytab /shared/service.keytab

touch /shared/ready

exec krb5kdc -n
"""

# ################################################################################################################################
# ################################################################################################################################

def _remove_stale_container(container_name:'str') -> 'None':
    """ Removes a container left over from a previous, possibly interrupted, run.
    """
    _ = subprocess.run(['docker', 'rm', '-f', '-v', container_name], capture_output=True, check=False)

# ################################################################################################################################

def stop_kdc(container_name:'str') -> 'None':
    """ Stops the KDC container - it removes itself because it was started with --rm.
    """
    _ = subprocess.run(['docker', 'stop', container_name], capture_output=True, check=False)

# ################################################################################################################################

def _write_shared_files() -> 'None':
    """ Prepares the shared directory with the configuration the container and the host need.
    """
    # Start from a clean slate so stale keytabs or markers from previous runs do not linger
    shutil.rmtree(ModuleCtx.Shared_Dir, ignore_errors=True)
    os.makedirs(ModuleCtx.Shared_Dir, exist_ok=True)

    file_map = {
        os.path.join(ModuleCtx.Shared_Dir, 'krb5.container.conf'): _krb5_conf_container,
        os.path.join(ModuleCtx.Shared_Dir, 'kdc.conf'): _kdc_conf,
    }

    for path, contents in file_map.items():
        with open(path, 'w') as file_:
            _ = file_.write(contents)

    script_path = os.path.join(ModuleCtx.Shared_Dir, 'provision.sh')

    with open(script_path, 'w') as file_:
        _ = file_.write(_provision_script)

    os.chmod(script_path, 0o755)

# ################################################################################################################################

def _write_host_krb5_config(container_name:'str') -> 'None':
    """ Writes the krb5.conf the host uses, with the port that Docker assigned to the KDC.
    """
    result = subprocess.run(
        ['docker', 'port', container_name, f'{ModuleCtx.KDC_Container_Port}/tcp'],
        capture_output=True, text=True, check=True)

    # The first line is the IPv4 binding, in the form 127.0.0.1:49153
    first_binding = result.stdout.splitlines()[0]
    kdc_port = first_binding.rsplit(':', 1)[1]

    contents = _krb5_conf_host_template.format(kdc_port=kdc_port)

    with open(ModuleCtx.Krb5_Config_Path, 'w') as file_:
        _ = file_.write(contents)

# ################################################################################################################################

def _is_provisioned(container_name:'str') -> 'bool':
    """ True once the container has touched its marker file. A container that exited first is a failure
    rather than something to keep waiting for, so that ends the wait with the container's own logs.
    """
    if os.path.exists(ModuleCtx.Ready_Marker_Path):
        return True

    result = subprocess.run(
        ['docker', 'inspect', '--format', '{{.State.Running}}', container_name],
        capture_output=True, text=True, check=False)

    if result.returncode == 0 and result.stdout.strip() != 'true':
        logs = subprocess.run(
            ['docker', 'logs', container_name], capture_output=True, text=True, check=False)
        raise ContainerExited(f'The KDC container exited during provisioning -> {logs.stdout}\n{logs.stderr}')

    return False

# ################################################################################################################################

def _wait_until_ready(container_name:'str') -> 'None':
    """ Waits until the container reports that the realm and the keytabs are in place -
    the first run includes an apt-get install, which is the slow part.
    """
    is_provisioned = partial(_is_provisioned, container_name)
    wait_until(is_provisioned, 'the KDC')

# ################################################################################################################################

def start_kdc(container_name:'str') -> 'None':
    """ Starts an MIT KDC container that provisions the test realm, a client principal
    with an exported keytab and a service principal with its own keytab, both written
    to the fixed shared directory along with the krb5.conf the host uses.
    """
    print(f'Starting the KDC container {container_name}', flush=True)

    _remove_stale_container(container_name)
    _write_shared_files()

    command:'strlist' = [
        'docker', 'run', '-d', '--rm',
        '--name', container_name,
        '-v', f'{ModuleCtx.Shared_Dir}:/shared',
        '-p', f'127.0.0.1::{ModuleCtx.KDC_Container_Port}',
        ModuleCtx.KDC_Image,
        '/shared/provision.sh',
    ]

    _ = subprocess.run(command, check=True, capture_output=True)

    # .. the host port is assigned by Docker, so that no other process can hold it already ..
    _write_host_krb5_config(container_name)

    print('Waiting for the KDC container to provision the realm', flush=True)
    _wait_until_ready(container_name)
    print('The KDC container is ready', flush=True)

# ################################################################################################################################
# ################################################################################################################################
