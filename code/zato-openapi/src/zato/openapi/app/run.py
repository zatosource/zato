# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

This file is a proprietary product, not an open-source one.
"""

# Zato
from zato.common.util.gevent_patch import patch_process

# The patches are applied before Django, requests, redis or SQLAlchemy are imported.
patch_process()

# stdlib
import logging # noqa: E402
import os # noqa: E402
from argparse import ArgumentParser # noqa: E402
from importlib import import_module # noqa: E402

# Zato
from zato.common.util.env import populate_environment_from_file # noqa: E402
from zato.common.webapp.server import serve_wsgi # noqa: E402

# ################################################################################################################################
# ################################################################################################################################

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

# ################################################################################################################################
# ################################################################################################################################

# The portal binds on this address unless the environment overrides it
Env_Host = 'Zato_API_Portal_Host'
Env_Port = 'Zato_API_Portal_Port'

Default_Host = '0.0.0.0'
Default_Port = '8088'

# The name the startup line reports
_app_name = 'the API portal'

# The value of the Server header of responses that do not set one, the same as the default of the Zato server
_server_software = 'Apache'

# The module that configures Django and builds the WSGI application
_wsgi_module = 'zato.openapi.app.wsgi'

# ################################################################################################################################
# ################################################################################################################################

def main() -> 'None':
    """ The entry point - serves the portal.
    """
    parser = ArgumentParser(description='Zato API portal')
    _ = parser.add_argument('--env-file', default='', help='Path to a file with environment variables to use')
    args = parser.parse_args()

    # The portal's modules read their environment variables when they are imported,
    # so the variables from the file are in place before the WSGI module is loaded ..
    _ = populate_environment_from_file(args.env_file)

    # .. the WSGI module configures Django and generates the keys of the process, which serves all requests with them ..
    wsgi = import_module(_wsgi_module)

    # .. the address comes from the environment if it is set there ..
    if host := os.environ.get(Env_Host):
        pass
    else:
        host = Default_Host

    if port := os.environ.get(Env_Port):
        pass
    else:
        port = Default_Port

    port = int(port)

    # .. and the server takes over from here.
    serve_wsgi(wsgi.application, app_name=_app_name, host=host, port=port, server_software=_server_software)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
