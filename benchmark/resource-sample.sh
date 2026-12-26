#!/usr/bin/env bash
set -euo pipefail
printf 'Sample started: %s\n' "$(date -u +%FT%TZ)"
ip -o link show
free -m
df -h /
vmstat 1 "${1:-10}"
k3s crictl stats
for container in $(k3s crictl ps --quiet); do
    info=$(k3s crictl inspect "$container")
    pid=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["info"]["pid"])' <<<"$info")
    cgroup=$(awk -F: '$1 == "0" { print $3 }' "/proc/$pid/cgroup" 2>/dev/null || :)
    if [[ -n $cgroup && -r /sys/fs/cgroup$cgroup/cpu.stat ]]; then
        printf '\ncontainer %s cgroup %s\n' "$container" "$cgroup"
        cat "/sys/fs/cgroup$cgroup/cpu.stat"
    fi
done
