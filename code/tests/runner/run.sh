#!/bin/bash

# Runs make goals in a test runner container of the Sysbox runtime, which has its own Docker daemon, Redis server,
# network namespace and /tmp, and a copy-on-write view of the home directory of the user.
#
# Invoked as: run.sh <goal> [<goal> ...] [<variable>=<value> ...]
#
# The run is named after its goals joined with a plus sign. The /tmp of the container is /tmp/zato-runs/<run>
# on the host, which is emptied at the start of each run. The upper directories of the overlays are under
# /var/tmp/zato-runs/<run>, where only the resume state and the pytest caches of the repository are kept from one
# run to the next. The images that the Docker daemon of the runner pulls are kept in the volume
# zato-runner-docker-<run>.

set -o errexit -o nounset -o pipefail

Runner_Dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
Repository_Dir=$(cd "$Runner_Dir/../../.." && pwd)

Logs_Root=/tmp/zato-runs
State_Root=/var/tmp/zato-runs
Image_Name=zato-test-runner
Container_Prefix=zato-runner-
Volume_Prefix=zato-runner-docker-
Runtime=sysbox-runc
Lower_Root=/zato-runner/lower
State_Mount=/zato-runner/state
Kind_Binary=/usr/local/bin/kind

# The paths under code/tests of the repository that the upper directory keeps from one run to the next
Kept_Test_Paths=(.resume-state '.test-*-resume' '.pytest_cache_*' .hl7-live)

# The state files of the standalone HL7 systems, which describe containers that no longer run once a run ends
HL7_State_Files='.hl7-live/*.json'

# The variables of the host environment that are not passed to the runner
Host_Only_Variables='^(_|BASH_.*|COLORTERM|DBUS_.*|DESKTOP_.*|DISPLAY|DOCKER_.*|GDM.*|GNOME_.*|GPG_.*|HOME|HOSTNAME|LANGUAGE|LD_.*|LOGNAME|MAIL|MAKE.*|MFLAGS|OLDPWD|PATH|PWD|SESSION_MANAGER|SHELL|SHLVL|SSH_.*|SYSTEMD_.*|TERM_PROGRAM.*|USER|VIRTUAL_ENV|VTE_.*|WAYLAND_.*|XAUTHORITY|XDG_.*|Zato_Resume_.*|Zato_Runner_.*|Zato_Test_Goal|Zato_Check_Done)$'

# ################################################################################################################################

# The goals and the variable assignments of the command line
goals=()
overrides=()

for argument in "$@"; do
    if [[ "$argument" == *=* ]]; then
        overrides+=("$argument")
    else
        goals+=("$argument")
    fi
done

run_name=$(IFS=+; echo "${goals[*]}")
docker_name="${run_name//+/_}"
container_name="$Container_Prefix$docker_name"
volume_name="$Volume_Prefix$docker_name"
logs_dir="$Logs_Root/$run_name"
state_dir="$State_Root/$run_name"

# ################################################################################################################################

# A run of the same goals that is in progress keeps its directories ..
if docker container inspect "$container_name" > /dev/null 2>&1; then
    echo ">>> The runner $container_name is already running, its logs are in $logs_dir" >&2
    exit 1
fi

# .. the image is built when the Dockerfile or the entrypoint changed since the last build ..
image_hash=$(cat "$Runner_Dir/Dockerfile" "$Runner_Dir/entrypoint.sh" | sha1sum | cut -c1-12)
image="$Image_Name:$image_hash"

if ! docker image inspect "$image" > /dev/null 2>&1; then
    echo ">>> Building the runner image $image"
    docker build --tag "$image" "$Runner_Dir"
fi

# .. the logs of the previous run are removed ..
rm -rf "$logs_dir"
mkdir -p "$logs_dir"

# .. the home directory of the user is mounted with an overlay, and so is the repository when it is elsewhere ..
overlay_dirs=("$HOME")
repository_overlay_dir="$HOME"
repository_relative_dir="${Repository_Dir#"$HOME"}"

if [[ "$Repository_Dir" != "$HOME"/* ]]; then
    overlay_dirs+=("$Repository_Dir")
    repository_overlay_dir="$Repository_Dir"
    repository_relative_dir=''
fi

# .. the upper directories keep only the resume state and the pytest caches of the previous run ..
repository_upper_dir="$state_dir/upper/${repository_overlay_dir//\//_}$repository_relative_dir"
tests_upper_dir="$repository_upper_dir/code/tests"
kept_dir="$state_dir/kept"

rm -rf "$kept_dir"
mkdir -p "$kept_dir"

shopt -s nullglob

for pattern in "${Kept_Test_Paths[@]}"; do
    # shellcheck disable=SC2206
    matches=("$tests_upper_dir"/$pattern)
    for path in "${matches[@]}"; do
        # A pattern without wildcards, such as .resume-state, expands to itself even when nullglob is set
        if [ ! -e "$path" ]; then
            continue
        fi
        mv "$path" "$kept_dir/"
    done
done

rm -rf "$state_dir/upper"

kept_paths=("$kept_dir"/.[!.]*)
if [ ${#kept_paths[@]} -gt 0 ]; then
    mkdir -p "$tests_upper_dir"
fi

for path in "${kept_paths[@]}"; do
    mv "$path" "$tests_upper_dir/"
done

# shellcheck disable=SC2206
hl7_state_files=("$tests_upper_dir"/$HL7_State_Files)
for path in "${hl7_state_files[@]}"; do
    rm -f "$path"
done

rmdir "$kept_dir"
shopt -u nullglob

# .. the environment of the user is passed to the runner, except for what describes the host session ..
env_file="$state_dir/env"
: > "$env_file"
chmod 0600 "$env_file"

while IFS= read -r -d '' variable; do
    name="${variable%%=*}"
    value="${variable#*=}"

    # An env file holds one variable per line.
    if [[ "$name" =~ $Host_Only_Variables ]]; then
        continue
    fi
    if [[ "$value" == *$'\n'* ]]; then
        continue
    fi
    printf '%s\n' "$variable" >> "$env_file"
done < <(env -0)

# .. and the container runs make with the goals and the variables of the command line.
docker_options=(
    --rm
    --runtime="$Runtime"
    --name "$container_name"
    --env-file "$env_file"
    --env Zato_Runner_User_Name="$(id -un)"
    --env Zato_Runner_User_ID="$(id -u)"
    --env Zato_Runner_Group_ID="$(id -g)"
    --env Zato_Runner_Home="$HOME"
    --env Zato_Runner_Repository_Dir="$Repository_Dir"
    --env Zato_Runner_Overlay_Dirs="${overlay_dirs[*]}"
    --volume "$logs_dir:/tmp"
    --volume "$state_dir:$State_Mount"
    --volume "$volume_name:/var/lib/docker"
)

for dir in "${overlay_dirs[@]}"; do
    docker_options+=(--volume "$dir:$Lower_Root$dir:ro")
done

if [ -x "$Kind_Binary" ]; then
    docker_options+=(--volume "$Kind_Binary:$Kind_Binary:ro")
fi

if [ -t 0 ]; then
    docker_options+=(--interactive)
fi

if [ -t 1 ]; then
    docker_options+=(--tty)
fi

echo ">>> Running ${goals[*]} in $container_name, logs in $logs_dir"

exec docker run "${docker_options[@]}" "$image" "${goals[@]}" "${overrides[@]}"
