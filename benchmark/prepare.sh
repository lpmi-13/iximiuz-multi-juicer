#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(cd -- "$here/.." && pwd)
bundle=${LAB_BUNDLE:-"$root/dist/lab"}
probe_archive=${PROBES_ARCHIVE:-"$root/dist/probes.tar"}
remote=/home/laborant/multi-juicer-lab
[[ $# -ge 4 && $# -le 5 ]] || {
    echo "Usage: $0 PLAY_ID SHAPE (single|colocated|split) RESULTS_DIR [TEAM_COUNT]" >&2
    exit 2
}
id=$1
shape=$2
placement=$3
results=$4
teams=${5:-2}
case "$shape:$placement" in
    free-single:single|paid-single:single|free-pair:colocated|free-pair:split|paid-pair:colocated|paid-pair:split|paid-large:colocated|paid-large:split) ;;
    *) echo "Shape and placement do not match." >&2; exit 2 ;;
esac
[[ $teams == 1 || $teams == 2 ]] || exit 2

mkdir -p -- "$results"
python3 "$here/manifest.py" "$shape" >"$results/requested-manifest.json"
labctl playground lifetime "$id" >"$results/lifetime.txt"
nodes=(k3s-01)
team_node=k3s-01
if [[ $placement != single ]]; then
    nodes+=(k3s-02)
fi
if [[ $placement == split ]]; then
    team_node=k3s-02
fi
(cd "$bundle" && sha256sum --check --quiet SHA256SUMS)
test -s "$probe_archive"
for node in "${nodes[@]}"; do
    labctl ssh -m "$node" "$id" -- install -d -m 0700 "$remote"
    labctl cp -m "$node" "$here/node.sh" "$id:$remote/node.sh"
    labctl ssh -m "$node" "$id" -- sudo bash "$remote/node.sh" --report >"$results/$node-guest.txt"
done
labctl ssh -m k3s-01 "$id" -- sudo bash "$remote/node.sh" server | tee "$results/cluster-readiness.txt"
if [[ $placement != single ]]; then
    # Carry the ephemeral agent token over SSH pipes without putting it in argv or a report.
    labctl ssh -m k3s-01 "$id" -- sudo cat /var/lib/rancher/k3s/server/agent-token |
        labctl ssh -m k3s-02 "$id" -- sudo bash "$remote/node.sh" agent
fi
labctl ssh -m k3s-01 "$id" -- sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml \
    wait --for=condition=Ready node "${nodes[@]}" --timeout=180s | tee -a "$results/cluster-readiness.txt"
if [[ ${BENCH_STARTED_AT:-} =~ ^[0-9]+$ ]]; then
    printf 'Start to cluster ready: %s seconds\n' "$(( $(date +%s) - BENCH_STARTED_AT ))" |
        tee -a "$results/cluster-readiness.txt"
fi
for node in "${nodes[@]}"; do
    labctl cp -m "$node" "$bundle/images.tar" "$id:$remote/images.tar"
    labctl cp -m "$node" "$probe_archive" "$id:$remote/probes.tar"
    labctl ssh -m "$node" "$id" -- sudo bash "$remote/node.sh" images | tee "$results/$node-images.txt"
done
for file in values-lab.yaml nodeport.yaml deploy.sh smoke.py build.txt multi-juicer-8.0.0-local-unreleased.tgz SHA256SUMS; do
    labctl cp -m k3s-01 "$bundle/$file" "$id:$remote/$file"
done
labctl ssh -m k3s-01 "$id" -- sudo env "TEAM_COUNT=$teams" COOKIE_SECURE=false \
    "TEAM_NODE=$team_node" bash "$remote/deploy.sh" | tee "$results/deployment.txt"
labctl ssh -m k3s-01 "$id" -- sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml get nodes -o wide \
    >"$results/nodes.txt"
labctl ssh -m k3s-01 "$id" -- sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml get nodes -o json \
    >"$results/kubernetes-nodes.json"

python3 - "$results" "$id" "$shape" "$placement" "$teams" <<'EOF'
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

directory, run, shape, placement, teams = sys.argv[1:]
directory = Path(directory)
tier = shape.split("-", 1)[0]
report = {
    "run_id": run, "shape": shape, "tier": tier, "placement": placement, "teams": int(teams),
    "mode": os.environ.get("BENCH_MODE", "unspecified"),
    "region": os.environ.get("LAB_REGION", "unspecified"),
    "repetition": int(os.environ.get("BENCH_REPETITION", "1")),
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "requested": json.loads((directory / "requested-manifest.json").read_text())["playground"]["machines"],
    "guest_reports": [path.name for path in sorted(directory.glob("k3s-*-guest.txt"))],
    "effective_nodes": [{
        "name": node["metadata"]["name"],
        "capacity": node["status"]["capacity"],
        "allocatable": node["status"]["allocatable"],
        "versions": node["status"]["nodeInfo"],
    } for node in json.loads((directory / "kubernetes-nodes.json").read_text())["items"]],
}
(directory / "run.json").write_text(json.dumps(report, indent=2) + "\n")
EOF
