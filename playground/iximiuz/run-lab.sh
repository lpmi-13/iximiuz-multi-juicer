#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(cd -- "$here/../.." && pwd)
bundle=${LAB_BUNDLE:-"$root/dist/lab"}
remote=/home/laborant/multi-juicer-lab
command=${1:-}
machine=k3s-01

usage() {
    cat >&2 <<'EOF'
Usage:
  run-lab.sh start [PLAYGROUND] [--as-free-tier-user]
  run-lab.sh deploy PLAY_ID [TEAM_COUNT]
  run-lab.sh expose PLAY_ID
  run-lab.sh smoke PLAY_ID [NEW_TEAM_NAME]
  run-lab.sh diagnostics PLAY_ID
EOF
    exit 2
}

case "$command" in
    start)
        shift
        playground=${1:-k3s-bare}
        (( $# == 0 )) || shift
        [[ $# == 0 || ( $# == 1 && $1 == --as-free-tier-user ) ]] || usage
        (cd "$bundle" && sha256sum --check --quiet SHA256SUMS)
        started=$SECONDS
        id=$(labctl playground start --quiet "$@" "$playground")
        printf 'Playground ID: %s\nTime from start to SSH ready: %s seconds\n' "$id" "$((SECONDS - started))"
        labctl playground lifetime "$id"
        "$here/run-lab.sh" deploy "$id"
        "$here/run-lab.sh" expose "$id"
        ;;
    deploy)
        [[ $# -ge 2 && $# -le 3 ]] || usage
        id=$2
        teams=${3:-1}
        [[ $teams =~ ^[1-9]$ ]] || usage
        (cd "$bundle" && sha256sum --check --quiet SHA256SUMS)
        labctl ssh -m "$machine" "$id" -- install -d -m 0700 "$remote"
        for file in values-lab.yaml nodeport.yaml deploy.sh smoke.py build.txt images.tar multi-juicer-8.0.0-local-unreleased.tgz SHA256SUMS; do
            labctl cp -m "$machine" "$bundle/$file" "$id:$remote/$file"
        done
        labctl ssh -m "$machine" "$id" -- sudo env "TEAM_COUNT=$teams" bash "$remote/deploy.sh"
        ;;
    expose)
        [[ $# == 2 ]] || usage
        labctl expose port "$2" 30080 --machine "$machine"
        printf 'Open /multi-juicer on the private HTTPS origin above.\n'
        ;;
    smoke)
        [[ $# -ge 2 && $# -le 3 ]] || usage
        if [[ $# == 3 ]]; then
            [[ $3 =~ ^[a-z0-9][-a-z0-9]{1,14}[a-z0-9]$ ]] || usage
        fi
        labctl ssh -m "$machine" "$2" -- sudo python3 "$remote/smoke.py" "${@:3}"
        ;;
    diagnostics)
        [[ $# == 2 ]] || usage
        labctl ssh -m "$machine" "$2" -- sudo bash -s <<'EOF'
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
date -u +%FT%TZ
nproc
free -m
vmstat 1 10
df -h /
k3s crictl stats
kubectl describe node
kubectl -n multi-juicer get pods,services,endpointslices -o wide
kubectl -n multi-juicer get events --sort-by=.lastTimestamp
EOF
        ;;
    *) usage ;;
esac
