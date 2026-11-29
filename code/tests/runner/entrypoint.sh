#!/bin/bash

# The entrypoint of a test runner container. It mounts the copy-on-write views of the host directories, starts the
# Docker daemon and the Redis server of the runner, runs make with its arguments as the host user and exits with
# the status of make.
#
# The environment of the container provides:
#
#   Zato_Runner_User_Name      - the name of the host user
#   Zato_Runner_User_ID        - the user identifier of the host user
#   Zato_Runner_Group_ID       - the group identifier of the host user
#   Zato_Runner_Home           - the home directory of the host user
#   Zato_Runner_Repository_Dir - the directory of the repository that make runs in
#   Zato_Runner_Overlay_Dirs   - the host directories mounted read-only under /zato-runner/lower, separated by spaces
#
# The upper and work directories of each overlay are under /zato-runner/state, named after the host directory
# with each slash replaced by an underscore.

set -o pipefail

Lower_Root=/zato-runner/lower
State_Root=/zato-runner/state
Upper_Root=$State_Root/upper
Work_Root=$State_Root/work
Docker_Log=/tmp/zato-runner-dockerd.log
Redis_Log=/tmp/zato-runner-redis.log
Docker_Start_Attempts=120
Docker_Start_Interval=0.5

mounted_dirs=()

# ################################################################################################################################

cleanup() {

    # Unmount every overlay, the most recently mounted first ..
    local idx
    for (( idx=${#mounted_dirs[@]}-1; idx>=0; idx-- )); do
        umount --lazy "${mounted_dirs[$idx]}"
    done

    # .. remove the work directories, which the kernel creates with the identifiers of root ..
    rm -rf "$Work_Root"

    # .. and give every file that the run wrote under the host directories to the host user.
    chown -R "$Zato_Runner_User_ID:$Zato_Runner_Group_ID" /tmp "$State_Root"
}

# ################################################################################################################################

mount_overlays() {

    local dir key lower upper work
    for dir in $Zato_Runner_Overlay_Dirs; do

        key="${dir//\//_}"
        lower="$Lower_Root$dir"
        upper="$Upper_Root/$key"
        work="$Work_Root/$key"

        mkdir -p "$upper" "$work" "$dir"
        mount -t overlay overlay -o "lowerdir=$lower,upperdir=$upper,workdir=$work" "$dir"
        mounted_dirs+=("$dir")
    done
}

# ################################################################################################################################

start_docker() {

    dockerd > "$Docker_Log" 2>&1 &

    local attempt
    for (( attempt=0; attempt<Docker_Start_Attempts; attempt++ )); do
        if docker info > /dev/null 2>&1; then
            return 0
        fi
        sleep "$Docker_Start_Interval"
    done

    echo ">>> The Docker daemon of the runner did not start, see $Docker_Log" >&2
    return 1
}

# ################################################################################################################################

remove_previous_containers() {

    # The containers and networks that an interrupted run left in the image cache volume of the runner
    local container_ids
    container_ids=$(docker ps --all --quiet)

    if [ -n "$container_ids" ]; then
        # shellcheck disable=SC2086
        docker rm --force $container_ids > /dev/null
    fi

    docker network prune --force > /dev/null
}

# ################################################################################################################################

create_user() {

    groupadd --gid "$Zato_Runner_Group_ID" "$Zato_Runner_User_Name"
    useradd --uid "$Zato_Runner_User_ID" --gid "$Zato_Runner_Group_ID" --groups docker \
        --home-dir "$Zato_Runner_Home" --no-create-home --shell /bin/bash "$Zato_Runner_User_Name"
}

# ################################################################################################################################

run_make() {

    local user_path="$Zato_Runner_Home/.cargo/bin:$Zato_Runner_Home/.local/bin:$PATH"

    # The signals that the shell ignores for a background command are restored for make, which the trap
    # below passes the signals of the container to.
    setpriv --reuid="$Zato_Runner_User_ID" --regid="$Zato_Runner_Group_ID" --init-groups \
        env --default-signal=INT,QUIT HOME="$Zato_Runner_Home" USER="$Zato_Runner_User_Name" PATH="$user_path" \
        Zato_Runner_Inside=1 make -C "$Zato_Runner_Repository_Dir" "$@" <&0 &

    local make_pid=$!
    trap 'kill -INT "$make_pid" 2> /dev/null' INT TERM

    # A trap interrupts the wait, which continues until make exits.
    local status
    wait "$make_pid"
    status=$?

    while kill -0 "$make_pid" 2> /dev/null; do
        wait "$make_pid"
        status=$?
    done

    return "$status"
}

# ################################################################################################################################

trap cleanup EXIT

chmod 1777 /tmp

mount_overlays || exit 1
start_docker || exit 1

redis-server --bind 127.0.0.1 --port 6379 --daemonize yes --logfile "$Redis_Log" --dir /var/lib/redis || exit 1

remove_previous_containers || exit 1
create_user || exit 1

run_make "$@"
exit $?
