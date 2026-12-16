# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import os
import re
import sys

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The files of a suite that contain its tests ..
    Test_File_Pattern = re.compile(r'^test_.+\.py$')

    # .. and each test in them, whose number is the weight of a file
    Test_Function_Pattern = re.compile(r'^\s*(?:async\s+)?def test_', re.MULTILINE)

# ################################################################################################################################
# ################################################################################################################################

def count_tests(path:'str') -> 'int':
    """ Returns the number of test functions in a test file.
    """
    with open(path, encoding='utf8') as source:
        return len(ModuleCtx.Test_Function_Pattern.findall(source.read()))

# ################################################################################################################################

def get_units(root:'str', ignored:'set[str]') -> 'list[tuple[str, int]]':
    """ Returns each test file directly under the root, and each subdirectory of the root that contains test files,
    with the number of tests in it. A subdirectory is one unit because its conftest applies to all of its files.
    """
    out:'list[tuple[str, int]]' = []

    for name in sorted(os.listdir(root)):

        path = os.path.join(root, name)

        if path in ignored:
            continue

        if os.path.isdir(path):
            weight = 0
            for dir_path, _, file_names in os.walk(path):
                for file_name in file_names:
                    if ModuleCtx.Test_File_Pattern.match(file_name):
                        weight += count_tests(os.path.join(dir_path, file_name))
            if weight:
                out.append((path, weight))

        elif ModuleCtx.Test_File_Pattern.match(name):
            out.append((path, count_tests(path)))

    return out

# ################################################################################################################################

def assign(units:'list[tuple[str, int]]', shard_count:'int') -> 'list[list[str]]':
    """ Assigns the units to the shards, the heaviest unit first, each to the shard with the fewest tests so far,
    so that every invocation computes the same assignment.
    """
    shards:'list[list[str]]' = [[] for _ in range(shard_count)]
    loads = [0] * shard_count

    for path, weight in sorted(units, key=lambda unit: (-unit[1], unit[0])):
        index = loads.index(min(loads))
        shards[index].append(path)
        loads[index] += weight

    for shard in shards:
        shard.sort()

    return shards

# ################################################################################################################################

def main() -> 'None':
    """ Prints the units of one shard of a suite - the arguments are the number of the shard, starting at 1,
    the number of shards, the directory of the suite and the paths under it that are excluded.
    """
    shard_number = int(sys.argv[1])
    shard_count = int(sys.argv[2])
    root = os.path.normpath(sys.argv[3])
    ignored = {os.path.normpath(path) for path in sys.argv[4:]}

    units = get_units(root, ignored)
    shards = assign(units, shard_count)

    print(' '.join(shards[shard_number - 1]))

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
