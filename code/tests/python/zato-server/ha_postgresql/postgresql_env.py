# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The environment of the PostgreSQL suites. The session holds the lease of the referee,
# and every test receives a new PostgreSQL cluster, which both nodes share as the Zato database, the quickstart
# environment of the first node in that database, a copy of it for the other node, both nodes started from those
# environments and HAProxy in front of them.

# stdlib
from contextlib import contextmanager

# Zato
from ha_env import clear_receivers, new_nodes, start_pair, until_removed
from postgresql_cluster import PostgreSQLCluster
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from ha_env import HAEnvironment, HASession
    from nodes import Node, NodeHook, Timers
    from topology import Lease
    from zato.common.typing_ import any_, strlist

    Lease = Lease

# ################################################################################################################################
# ################################################################################################################################

class ModuleCtx:

    # The file in which the server of a node records its pub/sub generation and its owner
    Server_Generation_File = 'database-generation'

# ################################################################################################################################
# ################################################################################################################################

def get_cluster(env:'HAEnvironment') -> 'PostgreSQLCluster':
    out = cast_('PostgreSQLCluster', env.backends[0])
    return out

# ################################################################################################################################

def prepare_node(node:'Node', lease:'Lease', cluster:'PostgreSQLCluster', timers:'Timers') -> 'None':
    """ Fills in the environment of a node with the lease as its referee and the database of the cluster
    as its Zato database.
    """
    node.prepare(lease, timers)
    node.env.update(cluster.node_env)

# ################################################################################################################################

def build_environment(
    session:'HASession',
    test_name:'str',
    timers:'Timers',
    hooks:'list[NodeHook]',
    is_synchronous:'bool',
    lazyfs_names:'strlist',
) -> 'HAEnvironment':
    """ Starts a new PostgreSQL cluster, synchronous or not and with the instances of the given names on LazyFS,
    both nodes from a new quickstart environment in its database and HAProxy, under a referee without leases,
    without waiting for the pair.
    """
    # Each test begins with no lease of the pair ..
    lease = session.lease
    lease.clear()

    # .. and with a database without data.
    cluster = PostgreSQLCluster(session.run_dir, session.network.name)

    # A cluster that does not start, or in which the environments of the nodes are not created, is removed at once,
    # because no environment owns it yet.
    try:
        cluster.start(is_synchronous, lazyfs_names)
        node_list = new_nodes(session, cluster.database.env)
    except BaseException:
        cluster.remove()
        raise

    for node in node_list:
        prepare_node(node, lease, cluster, timers)

    out = start_pair(session, test_name, timers, hooks, lease, cluster.database, node_list, [cluster])
    return out

# ################################################################################################################################

@contextmanager
def ready_pair(session:'HASession', test_name:'str', timers:'Timers', hooks:'list[NodeHook]') -> 'any_':
    """ A pair on PostgreSQL with the given timers and node hooks that is ready, removed when the test completes.
    """
    clear_receivers(session)
    env = build_environment(session, test_name, timers, hooks, True, [])

    with until_removed(env) as out:
        yield out

# ################################################################################################################################

@contextmanager
def ready_pair_on_lazyfs(session:'HASession', test_name:'str', timers:'Timers', lazyfs_names:'strlist') -> 'any_':
    """ A pair on PostgreSQL whose instances of the given names keep their data on LazyFS, ready,
    removed when the test completes.
    """
    clear_receivers(session)
    env = build_environment(session, test_name, timers, [], True, lazyfs_names)

    with until_removed(env) as out:
        yield out

# ################################################################################################################################

def read_server_generation(node:'Node') -> 'tuple[int, str]':
    """ Returns the pub/sub generation and the owner that the server of a node recorded when it started.
    """
    path = node.db_path(ModuleCtx.Server_Generation_File)

    with open(path) as generation_file:
        value = generation_file.read()

    generation, owner = value.split('\n', 1)

    out = (int(generation), owner)
    return out

# ################################################################################################################################
# ################################################################################################################################
