# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The node image of the kind clusters of the tests. util-linux of the image of kind changes the propagation of mounts
# and creates bind mounts through the new mount API, which a Sysbox container refuses in the containers nested
# in it, and the image of the tests makes util-linux use the mount system call instead - in the entrypoint
# of the node and in the hook that containerd runs for each container of the node. The mount system call
# behaves the same outside of Sysbox.

# stdlib
import hashlib
import subprocess

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The image that the node image of the tests is built from, which is the default node image of kind
    Base_Image = 'kindest/node:v1.36.1'

    # The repository of the node image of the tests, whose tag is derived from its build instructions
    Repository = 'zato-test-kind-node'

    # The variable that makes util-linux use the mount system call, and the createContainer hook of the image of kind,
    # which sets its own environment
    Force_Mount_Variable = 'LIBMOUNT_FORCE_MOUNT2=always'
    Hook_Path = '/kind/bin/mount-product-files.sh'

    # How long building the node image may take, in seconds
    Build_Timeout = 600

    # How many characters of the digest of the build instructions the tag has
    Tag_Length = 12

# ################################################################################################################################
# ################################################################################################################################

def _get_dockerfile() -> 'str':
    lines = [
        f'FROM {ModuleCtx.Base_Image}',
        f'ENV {ModuleCtx.Force_Mount_Variable}',
        f'RUN sed -i "s|^export PATH=.*|&\\nexport {ModuleCtx.Force_Mount_Variable}|" {ModuleCtx.Hook_Path}',
    ]

    out = '\n'.join(lines) + '\n'
    return out

# ################################################################################################################################

def ensure_node_image() -> 'str':
    """ Returns the name of the node image of the tests, building it unless it exists already.
    """
    dockerfile = _get_dockerfile()

    digest = hashlib.sha256(dockerfile.encode('utf8')).hexdigest()
    image = f'{ModuleCtx.Repository}:{digest[:ModuleCtx.Tag_Length]}'

    inspect = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True, check=False)

    if inspect.returncode != 0:
        build = subprocess.run(['docker', 'build', '--quiet', '--tag', image, '-'], input=dockerfile, text=True,
            capture_output=True, timeout=ModuleCtx.Build_Timeout, check=False)

        if build.returncode != 0:
            raise Exception(f'Node image {image} not built, code {build.returncode}: {build.stderr.strip()}')

    return image

# ################################################################################################################################
# ################################################################################################################################
