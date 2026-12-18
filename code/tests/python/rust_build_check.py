# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import sys
from dataclasses import dataclass
from glob import glob
from importlib.util import find_spec

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import strlist

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The directory of the installed executables and the directory of the prebuilt artifacts
    Code_Dir     = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    Bin_Dir      = os.path.join(Code_Dir, 'bin')
    Prebuilt_Dir = os.path.join(Code_Dir, 'support-linux', 'zato-rust')
    Prebuilt_Bin = os.path.join(Prebuilt_Dir, 'bin')

    Rust_Root_Env_Key      = 'Zato_Rust_Root'
    Rust_Root_Build_Target = 'rust-root-build'
    Rust_Root_Skipped_Dirs = ('target', 'tests', 'fuzz', 'mutants.out', '.git', '.hypothesis')

    # The files of a crate, other than its sources, that change what is built
    Manifest_Files = ('Cargo.toml', 'Cargo.lock')

    # Sources compiled only into the unit tests of a crate
    Test_Source_Suffix = '_tests.rs'
    Test_Source_Name   = 'tests.rs'

    Extension_Pattern = '*.so'
    Rust_Suffix       = '.rs'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class Artifact:
    """ A prebuilt artifact, the make target that installs it, and whether it is a Python extension module or an executable.
    """
    name: 'str'
    build_target: 'str'
    is_extension: 'bool'

# ################################################################################################################################

def _artifact(name:'str', build_target:'str', is_extension:'bool') -> 'Artifact':
    out = Artifact()
    out.name = name
    out.build_target = build_target
    out.is_extension = is_extension
    return out

# ################################################################################################################################

# Each prebuilt artifact that the build target of the Makefile installs
Artifacts = [
    _artifact('zato_common_core',   'common-core-build',  True),
    _artifact('zato_pg_wire',       'pg-wire-build',      True),
    _artifact('zato_server_core',   'server-build',       True),
    _artifact('zato_ipc_core',      'ipc-build',          True),
    _artifact('zato_kafka_core',    'kafka-build',        True),
    _artifact('zato_input_output',  'io-build',           True),
    _artifact('_zato_scheduler',    'scheduler-build',    False),
    _artifact('_zato_ha_node',      'ha-node-build',      False),
    _artifact('_zato_queue_bridge', 'queue-bridge-build', False),
]

# ################################################################################################################################
# ################################################################################################################################

def _get_installed_path(artifact:'Artifact') -> 'str':
    """ Returns the path of the installed copy of an artifact, or an empty string if it is not installed.
    """
    out = ''

    # An executable is copied to the bin directory ..
    if not artifact.is_extension:
        executable_path = os.path.join(ModuleCtx.Bin_Dir, artifact.name)
        if os.path.exists(executable_path):
            out = executable_path

    # .. and an extension module is installed into the package of the same name.
    else:
        spec = find_spec(artifact.name)

        # A directory of that name without an __init__.py is a namespace package, which has no origin
        if spec is not None and spec.origin is not None:
            package_dir = os.path.dirname(spec.origin)
            extension_paths = glob(os.path.join(package_dir, ModuleCtx.Extension_Pattern))
            if extension_paths:
                out = extension_paths[0]

    return out

# ################################################################################################################################

def _get_prebuilt_paths(artifact:'Artifact') -> 'strlist':
    """ Returns the path of each prebuilt file of an artifact - one executable, or one extension module per interpreter.
    """
    if artifact.is_extension:
        package_dir = os.path.join(ModuleCtx.Prebuilt_Dir, artifact.name)
        out = glob(os.path.join(package_dir, ModuleCtx.Extension_Pattern))
    else:
        out = [os.path.join(ModuleCtx.Prebuilt_Bin, artifact.name)]

    return out

# ################################################################################################################################

def _get_newest_rust_root_source_time(rust_root:'str') -> 'float':
    """ Returns the newest modification time of the Rust sources and manifests in Zato_Rust_Root.
    """
    out = 0.0

    for dir_path, dir_names, file_names in os.walk(rust_root):

        # Directories of build output, of tests and of fuzzing are not descended into ..
        for dir_name in ModuleCtx.Rust_Root_Skipped_Dirs:
            if dir_name in dir_names:
                dir_names.remove(dir_name)

        for file_name in file_names:

            # .. and neither are the modules of unit tests read ..
            if file_name == ModuleCtx.Test_Source_Name:
                continue

            if file_name.endswith(ModuleCtx.Test_Source_Suffix):
                continue

            # .. while the sources and the manifests of the crates are.
            if file_name.endswith(ModuleCtx.Rust_Suffix):
                is_build_input = True
            else:
                is_build_input = file_name in ModuleCtx.Manifest_Files

            if is_build_input:
                file_path = os.path.join(dir_path, file_name)
                out = max(out, os.path.getmtime(file_path))

    return out

# ################################################################################################################################

def get_stale_build_targets() -> 'strlist':
    """ Returns the build target of Zato_Rust_Root if any prebuilt artifact is older than its sources,
    followed by the make target of each prebuilt artifact whose installed copy is missing or older than the prebuilt one.
    """
    out:'strlist' = []
    oldest_prebuilt_time = float('inf')

    for artifact in Artifacts:
        prebuilt_paths = _get_prebuilt_paths(artifact)
        prebuilt_time = 0.0

        for prebuilt_path in prebuilt_paths:
            path_time = os.path.getmtime(prebuilt_path)
            prebuilt_time = max(prebuilt_time, path_time)
            oldest_prebuilt_time = min(oldest_prebuilt_time, path_time)

        installed_path = _get_installed_path(artifact)

        # An artifact that is not installed is installed like one that is out of date ..
        if not installed_path:
            print(f'Rust build check: {artifact.name} is not installed', file=sys.stderr)
            out.append(artifact.build_target)
            continue

        # .. and an installed artifact is out of date when the prebuilt one changed after it was installed.
        installed_time = os.path.getmtime(installed_path)

        if prebuilt_time > installed_time:
            print(f'Rust build check: {installed_path} is older than its prebuilt artifact', file=sys.stderr)
            out.append(artifact.build_target)

    if rust_root := os.environ.get(ModuleCtx.Rust_Root_Env_Key):
        source_time = _get_newest_rust_root_source_time(rust_root)

        if source_time > oldest_prebuilt_time:
            print(f'Rust build check: the prebuilt artifacts are older than {rust_root}', file=sys.stderr)
            out.insert(0, ModuleCtx.Rust_Root_Build_Target)

    return out

# ################################################################################################################################
# ################################################################################################################################

def main() -> 'None':
    """ Prints the make targets that rebuild or install the stale Rust artifacts, separated by spaces, or nothing.
    """
    stale_build_targets = get_stale_build_targets()
    print(' '.join(stale_build_targets))

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
