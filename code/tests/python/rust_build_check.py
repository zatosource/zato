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

    # The directory of the Rust crates, the directory of the installed executables
    # and the directory of the prebuilt artifacts
    Code_Dir      = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    Rust_Dir      = os.path.join(Code_Dir, 'zato-rust')
    Bin_Dir       = os.path.join(Code_Dir, 'bin')
    Prebuilt_Dir  = os.path.join(Code_Dir, 'support-linux', 'zato-rust')
    Prebuilt_Bin  = os.path.join(Prebuilt_Dir, 'bin')

    Rust_Root_Env_Key      = 'Zato_Rust_Root'
    Rust_Root_Build_Target = 'rust-root-build'
    Rust_Root_Skipped_Dirs = ('target', 'tests', 'fuzz', 'mutants.out', '.git', '.hypothesis')

    # The files of a crate, other than its sources, that change what is built
    Manifest_Files = ('Cargo.toml', 'Cargo.lock')

    # Sources compiled only into the unit tests of a crate
    Test_Source_Suffix = '_tests.rs'
    Test_Source_Name   = 'tests.rs'
    Test_Dir_Name      = 'tests'

    Extension_Pattern = '*.so'
    Rust_Suffix       = '.rs'

# ################################################################################################################################
# ################################################################################################################################

@dataclass(init=False)
class Crate:
    """ A Rust crate, the make target that builds and installs it, and where the installed artifact is found.
    """
    name: 'str'
    build_target: 'str'
    is_extension: 'bool'
    artifact_name: 'str'

# ################################################################################################################################

def _crate(name:'str', build_target:'str', is_extension:'bool', artifact_name:'str') -> 'Crate':
    out = Crate()
    out.name = name
    out.build_target = build_target
    out.is_extension = is_extension
    out.artifact_name = artifact_name
    return out

# ################################################################################################################################

# Each crate that the build target of the Makefile installs, as a Python extension module or as an executable
Crates = [
    _crate('zato_common_core',    'common-core-build',  True,  'zato_common_core'),
    _crate('zato_server_core',    'server-build',       True,  'zato_server_core'),
    _crate('zato_input_output',   'io-build',           True,  'zato_input_output'),
    _crate('zato_queue_bridge',   'queue-bridge-build', False, '_zato_queue_bridge'),
]

# Each prebuilt artifact that the build target of the Makefile installs, by the name of the directory it is in
Prebuilt = [
    _crate('zato_pg_wire',    'pg-wire-build',   True,  'zato_pg_wire'),
    _crate('zato_ipc_core',   'ipc-build',       True,  'zato_ipc_core'),
    _crate('zato_kafka_core', 'kafka-build',     True,  'zato_kafka_core'),
    _crate('scheduler',       'scheduler-build', False, '_zato_scheduler'),
    _crate('ha-node',         'ha-node-build',   False, '_zato_ha_node'),
]

# ################################################################################################################################
# ################################################################################################################################

def _get_artifact_path(crate:'Crate') -> 'str':
    """ Returns the path of the installed artifact of a crate, or an empty string if it is not installed.
    """
    out = ''

    # An executable is copied to the bin directory ..
    if not crate.is_extension:
        executable_path = os.path.join(ModuleCtx.Bin_Dir, crate.artifact_name)
        if os.path.exists(executable_path):
            out = executable_path

    # .. and an extension module is installed into the package of the same name.
    else:
        spec = find_spec(crate.artifact_name)

        # A directory of that name without an __init__.py is a namespace package, which has no origin
        if spec is not None and spec.origin is not None:
            package_dir = os.path.dirname(spec.origin)
            extension_paths = glob(os.path.join(package_dir, ModuleCtx.Extension_Pattern))
            if extension_paths:
                out = extension_paths[0]

    return out

# ################################################################################################################################

def _get_newest_source_time(crate:'Crate') -> 'float':
    """ Returns the newest modification time of the files that the artifact of a crate is built from.
    """
    crate_dir = os.path.join(ModuleCtx.Rust_Dir, crate.name)
    source_dir = os.path.join(crate_dir, 'src')

    out = 0.0

    for file_name in ModuleCtx.Manifest_Files:
        file_path = os.path.join(crate_dir, file_name)
        if os.path.exists(file_path):
            out = max(out, os.path.getmtime(file_path))

    for dir_path, dir_names, file_names in os.walk(source_dir):

        # Directories of unit tests are not descended into ..
        if ModuleCtx.Test_Dir_Name in dir_names:
            dir_names.remove(ModuleCtx.Test_Dir_Name)

        for file_name in file_names:

            # .. and neither are the modules of unit tests read.
            if file_name == ModuleCtx.Test_Source_Name:
                continue

            if file_name.endswith(ModuleCtx.Test_Source_Suffix):
                continue

            file_path = os.path.join(dir_path, file_name)
            out = max(out, os.path.getmtime(file_path))

    return out

# ################################################################################################################################

def _get_prebuilt_paths(crate:'Crate') -> 'strlist':
    """ Returns the path of each prebuilt file of an artifact - one executable, or one extension module per interpreter.
    """
    if crate.is_extension:
        package_dir = os.path.join(ModuleCtx.Prebuilt_Dir, crate.artifact_name)
        out = glob(os.path.join(package_dir, ModuleCtx.Extension_Pattern))
    else:
        out = [os.path.join(ModuleCtx.Prebuilt_Bin, crate.artifact_name)]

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

def _get_stale_prebuilt_targets() -> 'strlist':
    """ Returns the build target of Zato_Rust_Root if any prebuilt artifact is older than its sources,
    followed by the make target of each prebuilt artifact whose installed copy is missing or older than the prebuilt one.
    """
    out:'strlist' = []
    oldest_prebuilt_time = float('inf')

    for crate in Prebuilt:
        prebuilt_paths = _get_prebuilt_paths(crate)
        prebuilt_time = 0.0

        for prebuilt_path in prebuilt_paths:
            path_time = os.path.getmtime(prebuilt_path)
            prebuilt_time = max(prebuilt_time, path_time)
            oldest_prebuilt_time = min(oldest_prebuilt_time, path_time)

        artifact_path = _get_artifact_path(crate)

        # An artifact that is not installed is installed like one that is out of date ..
        if not artifact_path:
            print(f'Rust build check: {crate.artifact_name} is not installed', file=sys.stderr)
            out.append(crate.build_target)
            continue

        # .. and an installed artifact is out of date when the prebuilt one changed after it was installed.
        artifact_time = os.path.getmtime(artifact_path)

        if prebuilt_time > artifact_time:
            print(f'Rust build check: {artifact_path} is older than its prebuilt artifact', file=sys.stderr)
            out.append(crate.build_target)

    if rust_root := os.environ.get(ModuleCtx.Rust_Root_Env_Key):
        source_time = _get_newest_rust_root_source_time(rust_root)

        if source_time > oldest_prebuilt_time:
            print(f'Rust build check: the prebuilt artifacts are older than {rust_root}', file=sys.stderr)
            out.insert(0, ModuleCtx.Rust_Root_Build_Target)

    return out

# ################################################################################################################################

def get_stale_build_targets() -> 'strlist':
    """ Returns the make target of each crate whose installed artifact is missing or older than its sources,
    and of each prebuilt artifact that needs to be rebuilt or installed.
    """
    out = _get_stale_prebuilt_targets()

    for crate in Crates:
        artifact_path = _get_artifact_path(crate)

        # A crate that is not installed is built like one that is out of date ..
        if not artifact_path:
            print(f'Rust build check: {crate.name} is not installed', file=sys.stderr)
            out.append(crate.build_target)
            continue

        # .. and a crate is out of date when any of its sources changed after its artifact was installed.
        artifact_time = os.path.getmtime(artifact_path)
        source_time = _get_newest_source_time(crate)

        if source_time > artifact_time:
            print(f'Rust build check: {artifact_path} is older than the sources of {crate.name}', file=sys.stderr)
            out.append(crate.build_target)

    return out

# ################################################################################################################################
# ################################################################################################################################

def main() -> 'None':
    """ Prints the make targets that rebuild the stale Rust artifacts, separated by spaces, or nothing.
    """
    stale_build_targets = get_stale_build_targets()
    print(' '.join(stale_build_targets))

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
