# -*- coding: utf-8 -*-

"""
Copyright (C) 2026, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

# stdlib
import json
import os
import shutil
import subprocess
import time
from functools import cache
from typing import NamedTuple

# requests
import requests

# Zato
from zato.common.test.reservation import hold_run_name, PortInUse, run_container, start_on_reserved_port
from zato.common.test.resources import get_published_port

# ################################################################################################################################
# ################################################################################################################################

if 0:
    from zato.common.test.reservation import PortReservation
    from zato.common.typing_ import intnone, strlist

# ################################################################################################################################
# ################################################################################################################################

# The Ollama instance the LLM tests run against - the container is created once per run.
Ollama_Image            = 'ollama/ollama'
Ollama_Container_Prefix = 'zato-test-ollama'
Ollama_Port_Purpose     = 'Ollama API'

# The directory of the model weights, a bind mount of the cache directory of the files of the user rather than a volume,
# so that the runs on the host and the runs of every test runner share one copy, which no clearing of a runner removes.
# It is given by its real path, because the Docker daemon of a test runner does not see the link that ~/files may be.
Ollama_Models_Dir = os.path.realpath(os.path.join(os.path.expanduser('~'), 'files', 'cache', 'ollama'))

# The address of the LLM connections of enmasse definitions that are imported without a running Ollama instance
Ollama_Default_OpenAI_URL = 'http://localhost:11434/v1'

# The model the tests drive
Model_Name = 'gemma4:e4b'

# The context window the instance serves - the default of 4096 truncates longer agent
# conversations mid-reasoning, which degenerates the model's output.
Context_Length = 16384

# The browser console - Open WebUI connected to the Ollama instance above
Console_Image            = 'ghcr.io/open-webui/open-webui:main'
Console_Container_Prefix = 'zato-test-open-webui'
Console_Volume_Name      = 'zato-test-open-webui-data'
Console_Port_Purpose     = 'Open WebUI console'

# A stable secret so console logins survive container recreations
_console_secret_key = 'zato-test-open-webui-secret'

# The port Open WebUI listens on inside its container
_console_internal_port = 8080

# The name under which the console's container reaches the host, where Ollama's port is published
_console_host_name = 'host.docker.internal'

# The port Ollama listens on inside its container
_ollama_internal_port = 11434

# How long to wait for the container to accept requests, in seconds
_startup_timeout = 180

# How long to wait for the console to accept requests, in seconds - its first boot
# downloads its embedding model before the web server answers
_console_startup_timeout = 600

# Timeout for individual HTTP requests, in seconds
_http_timeout = 30

# How often to poll for container readiness, in seconds
_readiness_poll_interval = 1.0

# Timeout for docker commands, in seconds
_docker_timeout = 120

# Timeout for docker commands that create a container, in seconds - the first creation also downloads the image
_docker_create_timeout = 1800

# Read timeout for the model pull, in seconds
_pull_timeout = 4 * 60 * 60

# How often to report pull progress, in seconds
_pull_report_interval = 5.0

# ################################################################################################################################
# ################################################################################################################################

class OllamaInstance(NamedTuple):
    """ The Ollama container of a run and the addresses its API is reachable under from the host.
    """
    container_name: str
    port: int
    base_url: str

    # The OpenAI-compatible endpoint the agent loop and self.llm speak to
    openai_url: str

# ################################################################################################################################
# ################################################################################################################################

def _run_docker(arguments:'strlist', timeout:'int' = _docker_timeout) -> 'subprocess.CompletedProcess':
    """ Runs a docker command and returns the completed process.
    """
    command = ['docker'] + arguments

    out = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    return out

# ################################################################################################################################

def _run_container(container_name:'str', command:'strlist') -> 'None':
    """ Creates and starts a container that publishes a host port. Docker creates the container before it sets
    its networking up, so a container whose port is taken is removed, which lets the next attempt use the same name.
    """
    try:
        run_container(command)
    except PortInUse:
        _ = _run_docker(['rm', '--force', '--volumes', container_name])
        raise

# ################################################################################################################################

def _remove_container(container_name:'str', description:'str') -> 'None':
    """ Removes a container together with its anonymous volumes.
    """
    result = _run_docker(['rm', '--force', '--volumes', container_name])

    if result.returncode != 0:
        raise Exception(f'Could not remove {description} -> {result.stderr}')

# ################################################################################################################################

@cache
def get_ollama_container_name() -> 'str':
    """ Returns the name of the Ollama container that every process of one run of make shares.
    """
    out = hold_run_name(Ollama_Container_Prefix)
    return out

# ################################################################################################################################

@cache
def _get_console_container_name() -> 'str':
    """ Returns the name of the console container that every process of one run of make shares.
    """
    out = hold_run_name(Console_Container_Prefix)
    return out

# ################################################################################################################################

def _new_ollama_instance(container_name:'str', port:'int') -> 'OllamaInstance':
    """ Builds the details of an Ollama container whose API the host reaches on the port.
    """
    base_url = f'http://localhost:{port}'
    openai_url = f'{base_url}/v1'

    out = OllamaInstance(
        container_name=container_name,
        port=port,
        base_url=base_url,
        openai_url=openai_url,
    )

    return out

# ################################################################################################################################

def get_ollama() -> 'OllamaInstance':
    """ Returns the details of the Ollama container of this run, which ensure_ollama started.
    """
    container_name = get_ollama_container_name()
    port = get_published_port(container_name, _ollama_internal_port)

    out = _new_ollama_instance(container_name, port)
    return out

# ################################################################################################################################

def _has_usable_gpu() -> 'bool':
    """ Whether an NVIDIA GPU is usable from containers - the driver must answer
    and docker must have the nvidia runtime configured.
    """

    if not shutil.which('nvidia-smi'):
        return False

    result = subprocess.run(['nvidia-smi'], capture_output=True, text=True, timeout=_docker_timeout)

    if result.returncode != 0:
        return False

    result = _run_docker(['info', '--format', '{{.Runtimes}}'])

    out = 'nvidia' in result.stdout
    return out

# ################################################################################################################################

def _pull_image(image:'str') -> 'None':
    """ Pulls a docker image only when it is absent locally, streaming the progress.
    """

    result = _run_docker(['image', 'inspect', image])

    if result.returncode == 0:
        return

    command = ['docker', 'pull', image]

    result = subprocess.run(command, timeout=_docker_create_timeout)

    if result.returncode != 0:
        raise Exception(f'Could not pull image `{image}`')

# ################################################################################################################################

def is_docker_available() -> 'bool':
    """ Whether the docker CLI exists and its daemon answers - the suite skips cleanly when it does not.
    """

    if not shutil.which('docker'):
        return False

    result = _run_docker(['info'])

    out = result.returncode == 0
    return out

# ################################################################################################################################

def _has_expected_variable(container_name:'str', variable:'str') -> 'bool':
    """ Whether the existing container was created with an environment variable of the value the tests need,
    with the variable given as `<name>=<value>`.
    """
    result = _run_docker(['inspect', '--format', '{{.Config.Env}}', container_name])

    out = variable in result.stdout
    return out

# ################################################################################################################################

def _is_port_published(container_name:'str', internal_port:'int') -> 'bool':
    """ Whether the running container actually publishes its port on the host - a start that failed
    on a busy port can leave the container running with no network endpoint at all, so its port
    bindings are recorded but not in effect and nothing on the host reaches it.
    """
    result = _run_docker(['port', container_name, f'{internal_port}/tcp'])

    out = result.returncode == 0 and result.stdout.strip() != ''
    return out

# ################################################################################################################################

def _get_running_port(container_name:'str', internal_port:'int', expected_variable:'str', description:'str') -> 'intnone':
    """ Returns the host port of a container that runs, was created with the expected environment variable
    and is reachable from the host. Any other container of the name is removed and None is returned.
    """

    # Our response to produce
    out = None

    # Find out whether the container exists and whether it is running ..
    result = _run_docker(['inspect', '--format', '{{.State.Running}}', container_name])

    if result.returncode == 0:

        is_running = result.stdout.strip() == 'true'

        # .. a container that runs with the expected configuration is kept if the host can reach it ..
        if is_running:
            if _has_expected_variable(container_name, expected_variable):
                if _is_port_published(container_name, internal_port):
                    out = get_published_port(container_name, internal_port)

        # .. and any other one is replaced - the named volume outlives it, so no data is lost.
        if not out:
            _remove_container(container_name, description)

    return out

# ################################################################################################################################

def _create_ollama_container(container_name:'str') -> 'PortReservation':
    """ Creates the Ollama container on a reserved host port, with GPU access when the host has a usable card,
    and returns the reservation of the port. The model weights are in the models directory,
    so recreating the container never repeats the pull.
    """
    _pull_image(Ollama_Image)

    # The directory is created as the current user, otherwise the Docker daemon creates it as root
    os.makedirs(Ollama_Models_Dir, exist_ok=True)
    has_usable_gpu = _has_usable_gpu()

    def start(port:'int') -> 'None':
        """ Creates the container with its API published on the port.
        """
        command = [
            'docker', 'run', '-d',
            '--name', container_name,
            '-p', f'{port}:{_ollama_internal_port}',
            '-v', f'{Ollama_Models_Dir}:/root/.ollama',
            '-e', f'OLLAMA_CONTEXT_LENGTH={Context_Length}',
        ]

        if has_usable_gpu:
            command += ['--gpus', 'all']

        command.append(Ollama_Image)

        _run_container(container_name, command)

    reserved = start_on_reserved_port(Ollama_Port_Purpose, start)

    out = reserved.reservation
    return out

# ################################################################################################################################

def _wait_until_ready(base_url:'str') -> 'None':
    """ Polls the version endpoint until Ollama responds or the timeout expires.
    """
    readiness_url = f'{base_url}/api/version'
    deadline = time.monotonic() + _startup_timeout

    while time.monotonic() < deadline:

        try:
            response = requests.get(readiness_url, timeout=_http_timeout)
        except requests.exceptions.ConnectionError:
            time.sleep(_readiness_poll_interval)
            continue

        if response.ok:
            return

        time.sleep(_readiness_poll_interval)

    raise Exception(f'Ollama did not become ready within {_startup_timeout}s')

# ################################################################################################################################

def _is_model_present(base_url:'str', model:'str') -> 'bool':
    """ Whether the model is already among the tags the running instance serves.
    """
    response = requests.get(f'{base_url}/api/tags', timeout=_http_timeout)
    tags = response.json()

    for item in tags['models']:
        if item['name'] == model:
            out = True
            break
    else:
        out = False

    return out

# ################################################################################################################################

def _pull_model(base_url:'str', model:'str') -> 'None':
    """ Pulls the model through the streaming pull endpoint, reporting progress every few seconds.
    """
    pull_url = f'{base_url}/api/pull'
    body = json.dumps({'model': model})

    last_report = time.monotonic()

    with requests.post(pull_url, data=body, stream=True, timeout=(_http_timeout, _pull_timeout)) as response:

        for line in response.iter_lines():

            if not line:
                continue

            status = json.loads(line)

            # A pull that failed reports its error in the stream rather than through the HTTP status
            if 'error' in status:
                raise Exception(f'Could not pull model `{model}` -> {status["error"]}')

            now = time.monotonic()

            if now - last_report >= _pull_report_interval:
                last_report = now

                # Progress lines contain the layer's completed and total byte counts, other lines only a status
                if 'total' in status:
                    completed = status.get('completed')
                    if completed is None:
                        completed = 0
                    total = status['total']
                    print(f'[OLLAMA] pulling `{model}`: {completed}/{total} bytes ({status["status"]})')
                else:
                    print(f'[OLLAMA] pulling `{model}`: {status["status"]}')

# ################################################################################################################################

def ensure_ollama() -> 'OllamaInstance':
    """ Makes sure the Ollama container of this run is running and answering, and returns its details.
    """
    container_name = get_ollama_container_name()
    expected_variable = f'OLLAMA_CONTEXT_LENGTH={Context_Length}'

    # A container that runs with the context length the tests need is reused ..
    if port := _get_running_port(container_name, _ollama_internal_port, expected_variable, 'Ollama'):
        out = _new_ollama_instance(container_name, port)
        _wait_until_ready(out.base_url)

    # .. otherwise a new one is created, and once it answers, Docker keeps its port,
    # which the container keeps after this process exits.
    else:
        reservation = _create_ollama_container(container_name)
        out = _new_ollama_instance(container_name, reservation.port)
        _wait_until_ready(out.base_url)
        reservation.release()

    return out

# ################################################################################################################################

def ensure_model(model:'str'=Model_Name) -> 'None':
    """ Makes sure the model is available in the running instance, pulling it only when it is absent.
    """
    ollama = get_ollama()

    if _is_model_present(ollama.base_url, model):
        print(f'[OLLAMA] model `{model}` already present')
        return

    print(f'[OLLAMA] model `{model}` absent, pulling now')
    _pull_model(ollama.base_url, model)

    if not _is_model_present(ollama.base_url, model):
        raise Exception(f'Model `{model}` still absent after the pull')

# ################################################################################################################################

def _create_console_container(container_name:'str', ollama_base_url:'str') -> 'PortReservation':
    """ Creates the console container on a reserved host port and returns the reservation of the port.
    The accounts and chats live on a named volume, so recreating the container keeps the logins.
    """
    _pull_image(Console_Image)

    def start(port:'int') -> 'None':
        """ Creates the container with its front page published on the port.
        """
        command = [
            'docker', 'run', '-d',
            '--name', container_name,
            '-p', f'{port}:{_console_internal_port}',
            '--add-host', f'{_console_host_name}:host-gateway',
            '-e', f'OLLAMA_BASE_URL={ollama_base_url}',
            '-e', f'WEBUI_SECRET_KEY={_console_secret_key}',
            '-e', 'RAG_EMBEDDING_ENGINE=ollama',
            '-e', 'OFFLINE_MODE=1',
            '-v', f'{Console_Volume_Name}:/app/backend/data',
            Console_Image,
        ]

        _run_container(container_name, command)

    reserved = start_on_reserved_port(Console_Port_Purpose, start)

    out = reserved.reservation
    return out

# ################################################################################################################################

def _wait_until_console_ready(console_url:'str') -> 'None':
    """ Polls the console's front page until it responds or the timeout expires.
    """
    deadline = time.monotonic() + _console_startup_timeout

    while time.monotonic() < deadline:

        try:
            response = requests.get(console_url, timeout=_http_timeout)
        except requests.exceptions.ConnectionError:
            time.sleep(_readiness_poll_interval)
            continue

        if response.ok:
            return

        time.sleep(_readiness_poll_interval)

    raise Exception(f'The console did not become ready within {_console_startup_timeout}s')

# ################################################################################################################################

def ensure_console(ollama_port:'int') -> 'str':
    """ Makes sure the console container of this run is running, connected to the Ollama instance on the host port
    and answering, and returns the address of its front page.
    """
    container_name = _get_console_container_name()
    ollama_base_url = f'http://{_console_host_name}:{ollama_port}'
    expected_variable = f'OLLAMA_BASE_URL={ollama_base_url}'

    # A container that runs connected to this Ollama instance is reused ..
    if port := _get_running_port(container_name, _console_internal_port, expected_variable, 'the console'):
        out = f'http://localhost:{port}'
        _wait_until_console_ready(out)

    # .. otherwise a new one is created, and once it answers, Docker keeps its port,
    # which the container keeps after this process exits.
    else:
        reservation = _create_console_container(container_name, ollama_base_url)
        out = f'http://localhost:{reservation.port}'
        _wait_until_console_ready(out)
        reservation.release()

    return out

# ################################################################################################################################
# ################################################################################################################################
