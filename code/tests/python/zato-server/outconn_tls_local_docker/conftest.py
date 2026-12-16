# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import shutil
import sys
import tempfile

# pytest
import pytest

# ################################################################################################################################
# ################################################################################################################################

# The local container helpers, the certificate builder with the SOAP endpoint, and the REST endpoint
# are shared with other suites.
_this_directory = os.path.dirname(__file__)
_tests_directory = os.path.abspath(os.path.join(_this_directory, '..', '..'))

sys.path.insert(0, os.path.join(_tests_directory, 'zato-common', 'lib'))
sys.path.insert(0, os.path.join(_tests_directory, 'zato-common', 'soap', 'lib'))
sys.path.insert(0, os.path.join(_tests_directory, 'zato-dashboard', 'playwright_', 'lib'))
sys.path.insert(0, _this_directory)

# Zato
from zato.common.test.reservation import reserve_container_name

# local
from local_docker import deploy_service_file, get_bridge_gateway
from zato_container import build_image, remove_container, start_container, wait_until_started
from _outconn_tls import Container_Material_Root, Container_Prefix, LocalContainer, Service_File_Path, \
    wait_for_tls_material_listener

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import any_

# ################################################################################################################################
# ################################################################################################################################

@pytest.fixture(scope='session')
def local_container() -> 'any_':
    """ Starts a container that runs the repository through the Docker repository's entrypoint,
    with a host directory of its own mapped to the container's directory of outgoing TLS material,
    deploys the service that invokes the connections, and removes the container and the directory at the end.
    """
    host_material_root = tempfile.mkdtemp(prefix='zato-outconn-tls-')

    container = reserve_container_name(Container_Prefix)
    container_name = container.name

    build_image()
    start_container(container_name, {host_material_root: Container_Material_Root})

    try:
        wait_until_started(container_name)

        out = LocalContainer()
        out.name = container_name
        out.gateway = get_bridge_gateway(container_name)
        out.host_material_root = host_material_root

        wait_for_tls_material_listener(out)
        deploy_service_file(Service_File_Path, container_name)

        yield out

    finally:
        remove_container(container_name)
        container.release()
        shutil.rmtree(host_material_root, ignore_errors=True)

# ################################################################################################################################
# ################################################################################################################################
