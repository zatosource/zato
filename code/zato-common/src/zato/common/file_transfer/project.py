# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import glob
import os

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.typing_ import strlist

# ################################################################################################################################
# ################################################################################################################################

pickup_order_patterns = [

    'common*/**',
    'util*/**',
    'model*/**',
    'core*/**',
    'channel*/**',
    'adapter*/**',
    'api*/**',
    'services*/**',
    'user-conf/**',
    '**/config.yaml',
    '**/enmasse.yaml',
    '**/config*.y*ml',
    '**/enmasse*.y*ml',
]

# Names to ignore in paths
ignored_names = [
    '__pycache__',
    '.git',
]

# File suffixes to ignore
ignored_suffixes = [
    '.pyc',
    '.pyo',
    '.so',
    '.pyd',
]

# ################################################################################################################################
# ################################################################################################################################

def find_base_directories(directory_path:'str', pattern:'str') -> 'strlist':
    """ Finds all directories matching the given pattern under directory_path.
    """
    out = []
    full_pattern = os.path.join(directory_path, pattern)
    directories = glob.glob(full_pattern, recursive=True)
    for d in directories:
        if os.path.isdir(d):
            out.append(d)
    return out

# ################################################################################################################################
# ################################################################################################################################

def find_matching_items(directory_path:'str') -> 'strlist':
    """ Finds all files and directories matching pickup_order_patterns in the given directory.
    For non-enmasse patterns, returns only the directories containing matches (under "src").
    For enmasse patterns, returns the full paths to matching files (anywhere in the directory).
    Returns a list of unique paths sorted alphabetically.
    """
    # Make sure we have the absolute path
    directory_path = os.path.abspath(directory_path)

    # Check if the directory exists
    if not os.path.isdir(directory_path):
        raise ValueError(f'Directory does not exist: {directory_path}')

    # Determine the base directories for searching by looking for 'src' and 'config'
    base_dirs = []

    src_dirs = find_base_directories(directory_path, '**/src')
    base_dirs.extend(src_dirs)

    config_dirs = find_base_directories(directory_path, '**/config')
    base_dirs.extend(config_dirs)

    # Store enmasse matches (full paths) and non-enmasse matches (will be directories)
    enmasse_matches = set()
    other_dir_matches = set()

    # Process any patterns containing "enmasse" - these can be anywhere in the input directory
    for pattern in pickup_order_patterns:
        if 'enmasse' in pattern:
            # Get the full pattern path
            if pattern.startswith('**/'):
                full_pattern = os.path.join(directory_path, pattern)
            else:
                full_pattern = os.path.join(directory_path, '**/' + pattern)

            # Find matching items
            for match in glob.glob(full_pattern, recursive=True):
                if os.path.isfile(match):
                    enmasse_matches.add(match.rstrip(os.path.sep))

    # Process non-enmasse patterns within each base directory
    for base_dir in base_dirs:
        for pattern in pickup_order_patterns:
            if 'enmasse' not in pattern:
                # Get the full pattern path
                full_pattern = os.path.join(base_dir, '**/' + pattern)

                # Find matching items
                for match in glob.glob(full_pattern, recursive=True):
                    directory = os.path.dirname(match) if os.path.isfile(match) else match
                    other_dir_matches.add(directory.rstrip(os.path.sep))

    # Combine enmasse full paths with unique directories from other matches
    out = list(enmasse_matches.union(other_dir_matches))

    # Sort the combined results
    out = sorted(out)

    # Filter out items based on ignored_names and ignored_suffixes
    filtered_out = []
    for item in out:
        should_ignore = False

        # Check if any ignored name is in the path
        for name in ignored_names:
            if name in item:
                should_ignore = True
                break

        # If not already ignored, check for ignored suffixes
        if not should_ignore:
            for suffix in ignored_suffixes:
                if item.endswith(suffix):
                    should_ignore = True
                    break

        # Add to filtered list if not ignored
        if not should_ignore:
            filtered_out.append(item)

    out = filtered_out

    return out

# ################################################################################################################################
# ################################################################################################################################

def find_watch_directories(directory_path:'str', matching_items:'strlist') -> 'strlist':
    """ Returns the directories of a project to watch - each of its "src" and "config" directories and each directory
    with an enmasse file outside of them, without the directories that another one of them contains.
    """
    candidates = find_base_directories(directory_path, '**/src')
    candidates.extend(find_base_directories(directory_path, '**/config'))

    for item in matching_items:
        if os.path.isfile(item):
            candidates.append(os.path.dirname(item))

    out:'strlist' = []

    # Sorting puts each directory before the directories that it contains ..
    for item in sorted(candidates):
        candidate = item.rstrip(os.path.sep)

        # .. so a directory is skipped if one already chosen contains it or is the same ..
        for directory in out:
            if candidate == directory:
                break
            if candidate.startswith(directory + os.path.sep):
                break

        # .. and chosen otherwise.
        else:
            out.append(candidate)

    return out

# ################################################################################################################################
# ################################################################################################################################

def find_deepest_common_directory(directories:'list[str]') -> 'str':
    """ Returns the deepest directory that is common to all input directories.

    For instance, given directories:
    /home/user/projects/app/src/module1
    /home/user/projects/app/src/module2
    /home/user/projects/app/src/lib/common

    This will return '/home/user/projects/app/src'

    If no common directory is found, returns an empty string.
    """
    if not directories:
        return ''

    # Split each path into components
    paths_components = []
    for path in directories:
        components = path.split(os.path.sep)
        paths_components.append(components)

    # Find the minimum length to avoid index errors
    min_length = min(len(components) for components in paths_components)

    # Find the common prefix
    common_components = []
    for idx in range(min_length):
        component = paths_components[0][idx]
        if all(components[idx] == component for components in paths_components):
            common_components.append(component)
        else:
            break

    # Convert back to path
    if common_components:
        out = os.path.sep.join(common_components)
        # Add leading path separator if it was there originally, but ensure only one
        if directories[0].startswith(os.path.sep):
            out = os.path.sep + out.lstrip(os.path.sep)
        return out
    else:
        return ''

# ################################################################################################################################
# ################################################################################################################################
