# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import argparse
import fnmatch
import logging
import os
import sys
import time
from base64 import b64encode
from json import dumps, loads
from traceback import format_exc

# requests
import requests

# Watchdog
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.polling import PollingObserver
from watchdog.observers.inotify import InotifyObserver

# Zato
from zato.common.file_transfer.project import find_deepest_common_directory, find_matching_items, find_watch_directories
from zato.common.typing_ import cast_

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from watchdog.events import FileSystemEvent
    from watchdog.observers.api import BaseObserver
    from zato.common.typing_ import strlist, strlistnone

# ################################################################################################################################
# ################################################################################################################################

# Logger for this module
logger = logging.getLogger(__name__)

# The event handler classes a directory can be watched with
event_handler_class = type['ZatoFileSystemEventHandler']

# The only files that the TLS material mode watches
TLS_Material_Patterns = ['*.pem']

# ################################################################################################################################
# ################################################################################################################################

class ZatoFileSystemEventHandler(FileSystemEventHandler):
    """ Custom event handler that processes file system events.
    """
    def __init__(
        self,
        matching_dirs:'strlist',
        session:'requests.Session',
        invoke_url:'str',
        event_types:'strlistnone',
        file_patterns:'strlistnone',
        observer_type:'str'='inotify',
        project_root:'str'='',
    ) -> 'None':
        """ Initialize with matching directories and event types to track.
        """
        self.matching_dirs = matching_dirs
        self.session = session
        self.invoke_url = invoke_url

        # The root of the project whose matching directories are found again when a file is outside of them,
        # empty for a directory that is watched as a whole
        self.project_root = project_root

        # The polling observer reports each change once instead of streaming events while a file is written,
        # so file-stability checks have to be performed inline rather than across events.
        self.is_polling = observer_type == 'polling'

        # Include default events if none provided
        self.event_types = event_types or ['created', 'deleted', 'modified', 'closed', 'closed_no_write']

        # File patterns to match (e.g. ['*.py', '*.txt'])
        self.file_patterns = file_patterns or ['*.py', '*.yaml', '*.yml',  '*.ini']

        # Number of checks with stable size required to consider a file complete under the polling observer
        self.stability_threshold = 3

        # How long to wait between the inline stability checks used with the polling observer
        self.stability_check_interval = 0.25

        # Track files that have been modified or created - these are candidates for 'file ready'
        # when a subsequent 'closed' event is received
        self.modified_files = set()

        super().__init__()

# ################################################################################################################################

    def _is_enmasse_path(self, event_path:'str') -> 'bool':
        out = 'enmasse' in event_path and ('.yml' in event_path or '.yaml' in event_path)
        return out

# ################################################################################################################################

    def _is_event_relevant(self, event_path:'str', event_type:'str') -> 'bool':
        """ Check if event should be processed based on path and type.
        """
        # Skip if event type is not in our list of tracked events
        if event_type not in self.event_types:
            return False

        # Ignore all directory events (not just modified ones)
        # But make an exception for enmasse files which we always want to process
        is_enmasse = self._is_enmasse_path(event_path)

        # Skip all directory events (unless it's enmasse-related)
        if os.path.isdir(event_path) and not is_enmasse:
            return False

        # Always process enmasse events
        if is_enmasse:
            return True

        # Check if the file matches any of our file patterns
        matches_pattern = False
        for pattern in self.file_patterns:
            if fnmatch.fnmatch(os.path.basename(event_path), pattern):
                matches_pattern = True
                break

        # If file doesn't match any patterns, skip it
        if not matches_pattern:
            return False

        # For file events, check if the path is in one of our matching directories ..
        if self._is_in_matching_dir(event_path):
            return True

        # .. a pickup directory created in the project after the matching directories were found is found now ..
        if self.project_root:
            self.matching_dirs = find_matching_items(self.project_root)
            out = self._is_in_matching_dir(event_path)

        # .. and a directory watched as a whole has no other matching directories.
        else:
            out = False

        return out

# ################################################################################################################################

    def _is_in_matching_dir(self, event_path:'str') -> 'bool':
        """ Returns whether a path is in one of the matching directories.
        """
        for dir_path in self.matching_dirs:
            if event_path.startswith(dir_path):
                out = True
                break
        else:
            out = False

        return out

# ################################################################################################################################

    def _check_file_stability_polling(self, event_path:'str') -> 'None':
        """ Waits inline until a file's size stops changing, then deploys it. The polling observer reports a change
        once per snapshot diff, with no follow-up or close events, so the repeated checks that inotify gets
        through its event stream have to be performed here instead.
        """
        previous_size = -1
        stable_checks = 0

        # Keep measuring until the size has been stable for the required number of checks ..
        while stable_checks < self.stability_threshold:

            # .. the file may have been deleted or replaced with a directory while we were waiting ..
            if not os.path.exists(event_path) or os.path.isdir(event_path):
                return

            current_size = os.path.getsize(event_path)

            # .. count another stable check if the size did not change ..
            if current_size == previous_size:
                stable_checks += 1

            # .. otherwise start counting anew from this size ..
            else:
                previous_size = current_size
                stable_checks = 1

            time.sleep(self.stability_check_interval)

        # .. the file is complete now, deploy it.
        self.publish_file_ready_event(event_path)

# ################################################################################################################################

    def _deploy_existing_files(self, directory_path:'str') -> 'None':
        """ Deploys each file that a new directory contains, once its size is stable. The subdirectories
        of the new directory are reported with created events of their own.
        """
        # The directory may have been removed again before its event was handled
        if not os.path.isdir(directory_path):
            return

        for entry in os.scandir(directory_path):
            if entry.is_file() and self._is_event_relevant(entry.path, 'created'):
                self._check_file_stability_polling(entry.path)

# ################################################################################################################################

    def on_created(self, event:'FileSystemEvent') -> 'None':
        """ Handle created events. With inotify, the close event of the write deploys the file,
        and with polling, the stability checks do.
        """
        # Get normalized path
        path = cast_('str', event.src_path)
        event_path = path.rstrip(os.path.sep)

        # The files that a new directory contains when it appears were written before it was watched,
        # so with inotify no event follows their created event, and they are checked here instead.
        if event.is_directory:
            if not self.is_polling:
                self._deploy_existing_files(event_path)
            return

        if self._is_event_relevant(event_path, 'created'):
            # Mark this file as modified/created for later reference
            self.modified_files.add(event_path)

            # With polling, this event will not repeat and there is no close event to come,
            # so the stability checks run inline and end with the deployment
            if self.is_polling:
                self._check_file_stability_polling(event_path)

# ################################################################################################################################

    def on_modified(self, event:'FileSystemEvent') -> 'None':
        """ Handle modified events. With inotify, the close event of the write deploys the file,
        and with polling, the stability checks do.
        """
        # Get normalized path
        path = cast_('str', event.src_path)
        event_path = path.rstrip(os.path.sep)

        if self._is_event_relevant(event_path, 'modified'):
            if not os.path.isdir(event_path):
                # Mark this file as modified for later reference
                self.modified_files.add(event_path)

                # With polling, this event will not repeat and there is no close event to come,
                # so the stability checks run inline and end with the deployment
                if self.is_polling:
                    self._check_file_stability_polling(event_path)

# ################################################################################################################################

    def get_request_body(self, event_path:'str') -> 'str':
        """ Returns the request that deploys the file - its contents together with its path.
        """
        with open(event_path, 'rb') as f:
            file_data = f.read()

        out = dumps({
            'payload': b64encode(file_data).decode('ascii'),
            'payload_name': event_path,
        })

        return out

# ################################################################################################################################

    def publish_file_ready_event(self, event_path:'str') -> 'None':
        """ Deploy the file to the server via its REST API.
        """
        try:
            request_body = self.get_request_body(event_path)

            service_name = 'zato.hot-deploy.create'
            url = self.invoke_url.format(service_name)
            response = self.session.post(url, data=request_body)

            if response.ok:
                logger.info('Deployed -> %s', event_path)
            else:
                logger.warning('Deploy failed (%s) -> %s: %s', response.status_code, event_path, response.text)

        except Exception as e:
            logger.warning('Could not deploy file: %s -> %s', e, event_path)

# ################################################################################################################################

    def on_closed(self, event:'FileSystemEvent') -> 'None':
        """ Handle closed events (file was written to and closed).
        """
        event_path = cast_('str', event.src_path)

        if self._is_event_relevant(event_path, 'closed'):
            logger.info('File closed: %s', event_path)

            # Check if this file was previously modified or created
            if event_path in self.modified_files:
                logger.info('File ready: %s', event_path)

                # Publish the file-ready event
                self.publish_file_ready_event(event_path)

                # Remove from modified files
                self.modified_files.remove(event_path)

# ################################################################################################################################

    def on_closed_no_write(self, event:'FileSystemEvent') -> 'None':
        """ Handle closed_no_write events (file was opened but not modified).
        """
        # Get normalized path
        path = cast_('str', event.src_path)
        event_path = path.rstrip(os.path.sep)

        # Filter more strictly for closed_no_write events
        # First check if it's within our directory structure
        is_in_matching_dir = False
        for dir_path in self.matching_dirs:
            if event_path.startswith(dir_path):
                is_in_matching_dir = True
                break

        # Only process if it's in our directories or is an enmasse file
        is_enmasse = 'enmasse' in event_path and ('.yml' in event_path or '.yaml' in event_path)

        # A reader closing the file says nothing about a writer that still has it open,
        # so the file remains pending until the close event of its write
        if is_in_matching_dir or is_enmasse:
            logger.debug('File closed without writing: %s', event_path)

# ################################################################################################################################

    def on_deleted(self, event:'FileSystemEvent') -> 'None':
        """ Handle deleted events and clean up tracking.
        """
        # Get normalized path
        path = cast_('str', event.src_path)
        event_path = path.rstrip(os.path.sep)

        if self._is_event_relevant(event_path, 'deleted'):
            logger.info('File deleted: %s', event_path)

            # A deleted file has no write left to deploy
            if event_path in self.modified_files:
                self.modified_files.remove(event_path)

# ################################################################################################################################

    def on_moved(self, event:'FileSystemEvent') -> 'None':
        """ Handle a file renamed into place, which is how a complete file replaces the previous one in a single step.
        """
        path = cast_('str', event.dest_path)
        event_path = path.rstrip(os.path.sep)

        if self._is_event_relevant(event_path, 'created'):
            self.publish_file_ready_event(event_path)

# ################################################################################################################################
# ################################################################################################################################

class TLSMaterialEventHandler(ZatoFileSystemEventHandler):
    """ Reports changed certificates, keys and CA certificates to the server, which refreshes
    the outgoing connections that read them. Only the path of a file is sent, never its contents.
    """

    def _is_enmasse_path(self, event_path:'str') -> 'bool':
        return False

# ################################################################################################################################

    def get_request_body(self, event_path:'str') -> 'str':
        out = dumps({'payload_name': event_path})
        return out

# ################################################################################################################################
# ################################################################################################################################

def watch_directory(
    directory_path:'str',
    matching_items:'strlist',
    session:'requests.Session',
    invoke_url:'str',
    event_types:'strlistnone',
    file_patterns:'strlistnone',
    observer_type:'str'='inotify',
    handler_class:'event_handler_class'=ZatoFileSystemEventHandler,
    is_project:'bool'=False,
) -> 'BaseObserver':
    """ Sets up a watchdog observer to monitor changes in the directories of a project,
    or in the deepest common directory of what matched.
    """
    # Create the appropriate watchdog observer based on type
    if observer_type == 'polling':
        observer = PollingObserver()
    elif observer_type == 'inotify':
        try:
            observer = InotifyObserver()
        except Exception as e:
            logger.warning('Could not create InotifyObserver, falling back to default: %s', e)
            observer = Observer()
    else:
        observer = Observer()

    # A project is watched in each of its source and configuration directories and nowhere else ..
    if is_project:
        project_root = directory_path
        watch_dirs = find_watch_directories(directory_path, matching_items)

    # .. anything else is watched in the deepest common directory of what matched, and when everything
    # that matched is a single file, the deepest common path is that file, so its directory is watched ..
    else:
        project_root = ''
        watch_dir = find_deepest_common_directory(matching_items)
        if not os.path.isdir(watch_dir):
            watch_dir = os.path.dirname(watch_dir)
        watch_dirs = [watch_dir]

    # .. create the event handler ..
    event_handler = handler_class(matching_items, session, invoke_url, event_types, file_patterns, observer_type, project_root)

    # .. and schedule the observer.
    for watch_dir in watch_dirs:
        _ = observer.schedule(event_handler, watch_dir, recursive=True)

    return observer

# ################################################################################################################################
# ################################################################################################################################

def _build_session() -> 'tuple':
    """ Reads web-admin credentials and returns a requests session with basic auth
    and the invoke URL for the server's REST API.
    """
    # Zato
    from zato.common.crypto.api import WebAdminCryptoManager
    from zato.common.defaults import default_env_base_dir

    repo_dir = os.environ.get('Zato_Web_Admin_Repo_Dir') or os.path.join(default_env_base_dir, 'web-admin', 'config', 'repo')

    # Read the web-admin config ..
    conf_path = os.path.join(repo_dir, 'web-admin.conf')
    with open(conf_path) as f:
        config = loads(f.read())

    # .. set up crypto ..
    cm = WebAdminCryptoManager(repo_dir=repo_dir)

    # .. extract and decrypt credentials ..
    username = config['ADMIN_INVOKE_NAME']
    password = cm.decrypt(config['ADMIN_INVOKE_PASSWORD'])

    if isinstance(password, bytes):
        password = password.decode('utf8')

    # .. build the session ..
    session = requests.Session()
    session.auth = (username, password)

    server_port = os.environ.get('Zato_Config_Bind_Port') or '17010'
    invoke_url = 'http://localhost:' + server_port + '/zato/api/invoke/{}'

    return session, invoke_url

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':

    log_format = '%(asctime)s - %(levelname)s - %(name)s:%(lineno)d - %(message)s'
    logging.basicConfig(level=logging.INFO, format=log_format)

    # Configure argument parser
    parser = argparse.ArgumentParser(description='Zato file event monitoring system')

    _ = parser.add_argument(
        'directories',
        nargs='*',
        default=[os.getcwd()],
        help='Directories to monitor (default: current working directory)'
    )

    _ = parser.add_argument(
        '--observer',
        dest='observer_type',
        default='inotify',
        choices=['inotify', 'polling', 'auto'],
        help='Observer type to use for file monitoring (default: inotify)'
    )

    default_patterns = ['*.py', '*.yaml', '*.yml', '*.ini', '*.zrules']

    _ = parser.add_argument(
        '--patterns',
        nargs='*',
        default=default_patterns,
        help=f'File patterns to monitor (default: {default_patterns})'
    )

    _ = parser.add_argument(
        '--tls-material',
        dest='is_tls_material',
        action='store_true',
        help=f'Report changed TLS material ({TLS_Material_Patterns}) to the outgoing connections that read it'
    )

    # Parse arguments
    args = parser.parse_args()

    try:
        # Each directory with its matching items and whether it is a project
        watched = []

        pickup_suffixes = (
            os.path.join('incoming', 'services'),
            os.path.join('incoming', 'user-conf'),
            os.path.join('incoming', 'events', 'rules'),
        )

        for directory in args.directories:

            # Get absolute path for the directory
            base_dir = os.path.abspath(directory)
            logger.info('Using directory: %s', base_dir)

            is_pickup_directory = base_dir.endswith(pickup_suffixes)

            # TLS material and the pickup directories of a server are watched as a whole,
            # without looking for any source layout in them
            is_project = True
            if args.is_tls_material:
                is_project = False
            if is_pickup_directory:
                is_project = False

            if is_project:
                matching_items = find_matching_items(base_dir)
                watch_dirs = find_watch_directories(base_dir, matching_items)
                if not watch_dirs:
                    logger.info('No "src" or "config" directory found in %s. Nothing to watch.', base_dir)
                    continue

                logger.info('Watching for changes in %s and subdirectories.', ', '.join(watch_dirs))
                logger.info('Found %s matching items to process:', len(matching_items))
                for item in matching_items:
                    logger.info('  %s', item)
            else:
                matching_items = [base_dir]
                logger.info('Watching for changes in %s', base_dir)

            watched.append((base_dir, matching_items, is_project))

        # Start the watchers if we have something to watch
        if watched:

            # Use the parsed arguments
            file_patterns = args.patterns
            observer_type = args.observer_type
            handler_class = ZatoFileSystemEventHandler

            # TLS material is only ever reported by its path, never deployed
            if args.is_tls_material:
                file_patterns = TLS_Material_Patterns
                handler_class = TLSMaterialEventHandler

            logger.info('Using file patterns: %s', file_patterns)
            logger.info('Using observer type: %s', observer_type)

            # Build the authenticated session for the server's REST API
            session, invoke_url = _build_session()

            # Automatically watch for changes, each directory with an observer of its own
            try:
                observers = []

                for base_dir, matching_items, is_project in watched:
                    observer = watch_directory(
                        base_dir,
                        matching_items,
                        session=session,
                        invoke_url=invoke_url,
                        event_types=None,
                        file_patterns=file_patterns,
                        observer_type=observer_type,
                        handler_class=handler_class,
                        is_project=is_project,
                    )
                    observer.start()
                    observers.append(observer)

                logger.info('Watching for changes, press Ctrl+C to stop...')

                try:
                    while True:
                        time.sleep(1)
                except KeyboardInterrupt:
                    for observer in observers:
                        observer.stop()

                for observer in observers:
                    observer.join()
                logger.info('\nWatching stopped.')
            except Exception:
                logger.info(f'\nListener error: While setting up file watching: {format_exc()}')

    except Exception:
        logger.info(f'Listener error: {format_exc()}')
        sys.exit(1)

# ################################################################################################################################
# ################################################################################################################################
