# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# Zato
from zato.common.util.gevent_patch import patch_process

# The patches are applied before Django, requests, redis or SQLAlchemy are imported.
patch_process()

# stdlib
import logging # noqa: E402
import os # noqa: E402
from importlib import import_module # noqa: E402

# Zato
from zato.common.b2b.portal.config import Server_Name # noqa: E402
from zato.common.webapp.server import serve_wsgi # noqa: E402

# ################################################################################################################################
# ################################################################################################################################

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

# ################################################################################################################################
# ################################################################################################################################

Env_Host = 'Zato_B2B_Portal_Host'
Env_Port = 'Zato_B2B_Portal_Port'

Default_Host = '0.0.0.0'
Default_Port = '8186'

# The name the startup line reports
_app_name = 'the B2B portal'

_wsgi_module = 'zato.common.b2b.portal.wsgi'

# ################################################################################################################################
# ################################################################################################################################

def main() -> 'None':
    """ The entry point - serves the portal.
    """
    wsgi = import_module(_wsgi_module)

    # The address comes from the environment if it is set there ..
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
    serve_wsgi(wsgi.application, app_name=_app_name, host=host, port=port, server_software=Server_Name)

# ################################################################################################################################
# ################################################################################################################################

if __name__ == '__main__':
    main()

# ################################################################################################################################
# ################################################################################################################################
