#!/bin/bash

# Installs the Sysbox runtime that run.sh starts the test runner containers with.
#
# The installation is skipped when the Docker daemon already lists the runtime. The Sysbox package restarts
# the Docker daemon, so the installation requires that the host has no containers.

set -o errexit -o nounset -o pipefail

Runtime=sysbox-runc
Sysbox_Version=0.7.2
Package_Name="sysbox-ce_${Sysbox_Version}.linux_$(dpkg --print-architecture).deb"
Package_URL="https://github.com/nestybox/sysbox/releases/download/v${Sysbox_Version}/${Package_Name}"

# ################################################################################################################################

if docker info --format '{{json .Runtimes}}' | grep -q "\"$Runtime\""; then
    echo "install-sysbox.sh: $Runtime is already installed"
    exit 0
fi

containers=$(docker ps -aq)
if [ -n "$containers" ]; then
    echo "install-sysbox.sh: the Sysbox package restarts the Docker daemon and requires a host without containers," >&2
    echo "install-sysbox.sh: remove them with 'docker rm -f \$(docker ps -aq)' and run this target again" >&2
    exit 1
fi

download_dir=$(mktemp -d)
trap 'rm -rf "$download_dir"' EXIT

# The _apt user of apt-get reads the package, which a private directory of mktemp does not allow
chmod 0755 "$download_dir"

curl -fsSL -o "$download_dir/$Package_Name" "$Package_URL"
sudo apt-get install -y "$download_dir/$Package_Name"

# ################################################################################################################################
