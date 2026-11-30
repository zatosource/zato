# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# A record of the host resources that the tests use - the ports, and the names of containers, networks and clusters.
# Each resource is printed and appended to one file in /tmp, which is the directory of the run in a test runner.

# stdlib
import os
import subprocess
import sys
from datetime import datetime, timezone

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The file that every resource is appended to
    Resources_Path = '/tmp/zato-test-resources.txt'

    # The test goals of the run of make and the identifier of that run, which the Makefile exports
    Env_Goal   = 'Zato_Test_Goal'
    Env_Run_Id = 'Zato_Resume_Run_Id'

    # What a record names in place of the goal and of the run when pytest runs outside of make
    Default_Goal   = 'pytest'
    Default_Run_Id = 'local'

    # The kinds of the resources
    Kind_Name = 'name'
    Kind_Port = 'port'

    # The beginning of each printed line
    Line_Prefix = '>>> Test resource'

    # The separator between the prefix and the run identifier of a name of a run
    Name_Separator = '-'

# ################################################################################################################################
# ################################################################################################################################

def record_resource(kind:'str', purpose:'str', value:'str | int') -> 'None':
    """ Prints a resource to stderr, which leaves stdout to a process that reports its results on it,
    and appends it, with the time and the test goal, to the file of the resources.
    """
    if not (goal := os.environ.get(ModuleCtx.Env_Goal)):
        goal = ModuleCtx.Default_Goal

    now = datetime.now(timezone.utc)
    now = now.isoformat()

    line = f'{ModuleCtx.Line_Prefix} {kind} {purpose} {value}'
    print(line, file=sys.stderr, flush=True)

    with open(ModuleCtx.Resources_Path, 'a', encoding='utf8') as resources_file:
        _ = resources_file.write(f'{now} {goal} {line}\n')

# ################################################################################################################################

def get_published_port(container_name:'str', container_port:'int') -> 'int':
    """ Returns the host port that a running container publishes its port on.
    """
    port_spec = f'{container_port}/tcp'
    output = subprocess.check_output(['docker', 'port', container_name, port_spec], text=True)

    # Each line is an address and a port, e.g. 0.0.0.0:52345, and every address has the same port.
    lines = output.splitlines()
    first_line = lines[0]
    _, _, port = first_line.rpartition(':')
    port = int(port)

    record_resource(ModuleCtx.Kind_Port, f'{container_name}:{container_port}', port)

    out = port
    return out

# ################################################################################################################################

def get_run_name(prefix:'str') -> 'str':
    """ Returns the name of a resource that every pytest process of one run of make shares, e.g. a container
    that a function of the ensure_* kind starts once and reuses afterwards.
    """
    if not (run_id := os.environ.get(ModuleCtx.Env_Run_Id)):
        run_id = ModuleCtx.Default_Run_Id

    out = f'{prefix}{ModuleCtx.Name_Separator}{run_id}'

    record_resource(ModuleCtx.Kind_Name, prefix, out)

    return out

# ################################################################################################################################
# ################################################################################################################################
