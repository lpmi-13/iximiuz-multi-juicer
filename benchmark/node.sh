#!/usr/bin/env bash
set -euo pipefail
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
bundle=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ready() {
    for attempt in {1..90}; do
        if kubectl --request-timeout=3s get --raw=/readyz >/dev/null 2>&1; then
            kubectl wait --for=condition=Ready node k3s-01 --timeout=120s
            return
        fi
        sleep 2
    done
    echo "K3s server did not start within the readiness deadline" >&2
    return 1
}
case "${1:-}" in
    --report)
        date -u +%FT%TZ
        hostname
        nproc
        free -m
        df -h /
        k3s --version
        uname -r
        ip -brief address
        ip -o link show
        ;;
    server)
        started=$SECONDS
        ready
        kubectl label node k3s-01 benchmark.multi-juicer/role=server --overwrite
        printf 'Server readiness check: %s seconds\n' "$((SECONDS - started))"
        ;;
    agent)
        [[ $(hostname) == k3s-02 ]] || exit 2
        token=$(cat)
        [[ -n $token ]] || exit 2
        systemctl disable --now k3s.service
        umask 077
        server_ip=$(getent ahostsv4 k3s-01 | awk 'NR == 1 { print $1 }')
        [[ $server_ip =~ ^172\.16\.0\.[0-9]+$ ]] || {
            echo "k3s-01 did not resolve on the private playground network" >&2
            exit 1
        }
        printf '%s' "$token" >/etc/rancher/k3s/benchmark-agent-token
        cat >/etc/rancher/k3s/benchmark-agent.yaml <<EOF
server: https://$server_ip:6443
token-file: /etc/rancher/k3s/benchmark-agent-token
node-label:
  - benchmark.multi-juicer/role=agent
EOF
        cat >/etc/systemd/system/k3s-agent.service <<'EOF'
[Unit]
Description=K3s benchmark agent
Wants=network-online.target
After=network-online.target
[Service]
Type=notify
Delegate=yes
KillMode=process
Restart=always
RestartSec=5s
TimeoutStartSec=180s
ExecStart=/usr/local/bin/k3s agent --config /etc/rancher/k3s/benchmark-agent.yaml
[Install]
WantedBy=multi-user.target
EOF
        systemctl daemon-reload
        systemctl enable k3s-agent.service
        systemctl restart k3s-agent.service
        ;;
    images)
        started=$SECONDS
        timeout 300 k3s ctr -n k8s.io images import "$bundle/images.tar"
        timeout 120 k3s ctr -n k8s.io images import "$bundle/probes.tar"
        k3s ctr -n k8s.io images ls -q
        printf 'Image import: %s seconds\n' "$((SECONDS - started))"
        ;;
    *) exit 2 ;;
esac
