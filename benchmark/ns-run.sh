#!/usr/bin/env bash
# SPDX-License-Identifier: CPAL-1.0
set -euo pipefail
if (( EUID == 0 )); then
    echo "Invoke as the benchmark user with passwordless sudo for temporary namespace setup." >&2
    exit 2
fi
caller_net=$(readlink /proc/self/ns/net)
exec sudo -n unshare --net bash -c '
    set -euo pipefail
    if [[ $(readlink /proc/self/ns/net) == "$1" ]]; then exit 2; fi
    ip link set lo up
    export QCS_BENCH_NETNS=$(readlink /proc/self/ns/net)
    exec runuser -u "$2" -- "${@:3}"
' _ "$caller_net" "$(id -un)" "$@"
