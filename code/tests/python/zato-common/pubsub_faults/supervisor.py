# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# The supervisor of a PostgreSQL container under file system faults. PostgreSQL exits when its crash recovery fails
# under a fault, and the supervisor starts the container again, as the supervisor of a deployment does, until a start
# succeeds once the fault is removed. The supervisor exists only in the test process that starts it, so a container
# that a terminated test run leaves behind is never started again by a later run.

# stdlib
import subprocess
from logging import getLogger

# gevent
import gevent

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from gevent import Greenlet

# ################################################################################################################################
# ################################################################################################################################

logger = getLogger(__name__)

# ################################################################################################################################
# ################################################################################################################################

# How long the supervisor waits after the container exited before it starts the container again, in seconds.
_restart_interval = 1.0

# The exit code of a container that stopped without a failure.
_exit_code_success = 0

# ################################################################################################################################
# ################################################################################################################################

class ContainerSupervisor:
    """ Starts a container again each time that it exits with a failure, until the supervisor is stopped.
    """

    def __init__(self, container_name:'str') -> 'None':
        self.container_name = container_name
        self.is_stopping = False
        self.wait_process:'subprocess.Popen[str] | None' = None
        self.greenlet:'Greenlet | None' = None

    def start(self) -> 'None':
        self.greenlet = gevent.spawn(self._supervise)

    def stop(self) -> 'None':
        """ Stops the supervision, after which the container may be stopped and removed.
        """
        self.is_stopping = True

        if self.wait_process is not None:
            self.wait_process.terminate()

        if self.greenlet is not None:
            _ = self.greenlet.join()

    def _wait_for_exit(self) -> 'int | None':
        """ Returns the exit code of the container once it stops, or None if the supervisor is stopping.
        """
        self.wait_process = subprocess.Popen(['docker', 'wait', self.container_name],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        stdout, stderr = self.wait_process.communicate()
        self.wait_process = None

        if self.is_stopping:
            return None

        if not stdout.strip():
            raise Exception(f'Could not wait for container `{self.container_name}` -> {stderr.strip()}')

        out = int(stdout.strip())
        return out

    def _supervise(self) -> 'None':

        while not self.is_stopping:

            exit_code = self._wait_for_exit()

            # The supervision ends when it is stopped ..
            if exit_code is None:
                return

            # .. or when the container stopped without a failure, which only the test itself does ..
            if exit_code == _exit_code_success:
                logger.info('Container `%s` stopped without a failure, supervision ended', self.container_name)
                return

            # .. while a container that exited with a failure is started again.
            logger.info('Container `%s` exited with code %d, starting it again in %.1f s',
                self.container_name, exit_code, _restart_interval)
            gevent.sleep(_restart_interval)

            if self.is_stopping:
                return

            result = subprocess.run(['docker', 'start', self.container_name], capture_output=True, text=True, check=False)

            if result.returncode == 0:
                logger.info('Container `%s` started again', self.container_name)
            else:
                logger.warning('Container `%s` could not be started again -> %s', self.container_name, result.stderr.strip())

# ################################################################################################################################
# ################################################################################################################################
