#!/usr/bin/env bash
set -euo pipefail
bundle=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
[[ $EUID == 0 ]] || { echo "Run this script with sudo on the target K3s server." >&2; exit 2; }
teams=${TEAM_COUNT:-1}
[[ $teams =~ ^[1-9]$ ]] || { echo "TEAM_COUNT must be between 1 and 9." >&2; exit 2; }
cookie_secure=${COOKIE_SECURE:-true}
[[ $cookie_secure == true || $cookie_secure == false ]] || exit 2
target=${TEAM_NODE:-}
[[ -z $target || $target == k3s-01 || $target == k3s-02 ]] || exit 2
mode=${1:-}
[[ $# -le 1 && ( -z $mode || $mode == --install-only ) ]] || exit 2

cd -- "$bundle"
sha256sum --check --quiet SHA256SUMS
wait_started=$SECONDS
kubectl wait --for=condition=Ready node --all --timeout=180s
printf 'Node readiness wait: %s seconds\n' "$((SECONDS - wait_started))"
nproc
free -h
df -h /
import_started=$SECONDS
expected_images=(lab.invalid/multi-juicer:863e78b9d914 docker.io/bkimminich/juice-shop:v20.5.0)
images=$(k3s ctr -n k8s.io images ls -q)
if ! grep -Fxq "${expected_images[0]}" <<<"$images" || ! grep -Fxq "${expected_images[1]}" <<<"$images"; then
    timeout 300 k3s ctr -n k8s.io images import images.tar
    images=$(k3s ctr -n k8s.io images ls -q)
fi
for image in "${expected_images[@]}"; do
    grep -Fx -- "$image" <<<"$images"
done
printf 'Image import check: %s seconds\n' "$((SECONDS - import_started))"

state=/var/lib/multi-juicer-lab
install -d -m 0700 "$state"
exec 9>"$state/deploy.lock"
flock -w 30 9
credentials=$state/credentials.yaml
umask 077
if [[ ! -s $credentials ]]; then
    temporary=$(mktemp "$state/.credentials.XXXXXX")
    trap 'rm -f -- "$temporary"' EXIT
    secret=$(kubectl -n multi-juicer get secret multi-juicer-secret --ignore-not-found -o name)
    if [[ -n $secret ]]; then
        admin=$(kubectl -n multi-juicer get "$secret" -o 'jsonpath={.data.adminPassword}' | base64 --decode)
        signing=$(kubectl -n multi-juicer get "$secret" -o 'jsonpath={.data.cookieParserSecret}' | base64 --decode)
        [[ -n $admin && -n $signing ]]
    else
        admin=$(openssl rand -hex 18)
        signing=$(openssl rand -hex 32)
    fi
    # JSON strings are valid YAML and preserve punctuation from an existing release.
    printf '%s\n%s\n' "$admin" "$signing" | python3 -c '
import json, sys
admin, signing = sys.stdin.read().splitlines()
json.dump({"adminPassword": admin, "cookie": {"cookieParserSecret": signing}}, sys.stdout)
' > "$temporary"
    mv -- "$temporary" "$credentials"
    trap - EXIT
fi

settings=(--set "config.maxInstances=$((teams + 1))" --set "cookie.secure=$cookie_secure")
if [[ -n $target ]]; then
    settings+=(--set-string 'nodeSelector.kubernetes\.io/hostname=k3s-01')
    settings+=(--set-json "config.juiceShop.affinity={\"nodeAffinity\":{\"requiredDuringSchedulingIgnoredDuringExecution\":{\"nodeSelectorTerms\":[{\"matchExpressions\":[{\"key\":\"kubernetes.io/hostname\",\"operator\":\"In\",\"values\":[\"$target\"]}]}]}}}")
fi
release=$(helm list -n multi-juicer --deployed --filter '^multi-juicer$' -q)
helm_started=$SECONDS
if [[ $mode != --install-only || $release != multi-juicer ]]; then
    helm upgrade --install multi-juicer ./multi-juicer-8.0.0-local-unreleased.tgz \
        -n multi-juicer --create-namespace -f values-lab.yaml -f "$credentials" \
        "${settings[@]}" --wait --timeout 5m
fi
kubectl apply -f nodeport.yaml
kubectl -n multi-juicer rollout status deployment/multi-juicer --timeout=180s
curl -fsS --max-time 5 --retry 15 --retry-delay 2 --retry-all-errors \
    "http://$(hostname):30080/multi-juicer/api/readiness"
printf '\nBalancer and NodePort readiness: %s seconds\n' "$((SECONDS - helm_started))"
kubectl -n multi-juicer get deployments,pods,services
