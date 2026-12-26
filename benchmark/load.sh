#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ $# -ge 2 ]] || { echo "Usage: $0 SESSIONS_JSON RESULTS_DIR [RATE...]" >&2; exit 2; }
sessions=$(realpath "$1")
out=$2
shift 2
(( $# > 0 )) || set -- 5 15 30
mkdir -p -- "$out"
out=$(realpath "$out")
origin=${ORIGIN:-http://127.0.0.1:30080}
image=grafana/k6:2.4.0

run_sample() {
    local duration=$1 summary=$2
    shift 2
    if command -v k6 >/dev/null && [[ ${K6_DOCKER:-0} != 1 ]]; then
        SESSIONS=$sessions ORIGIN=$origin RATE=$rate DURATION=$duration SUMMARY=$out/$summary \
            k6 run --quiet "$@" "$here/load.js"
    else
        docker run --rm --network host --user "$(id -u):$(id -g)" \
            --mount "type=bind,src=$here/load.js,dst=/bench/load.js,readonly" \
            --mount "type=bind,src=$sessions,dst=/bench/sessions.json,readonly" \
            --mount "type=bind,src=$out,dst=$out" \
            --env SESSIONS=/bench/sessions.json --env "ORIGIN=$origin" --env "RATE=$rate" \
            --env "DURATION=$duration" --env "SUMMARY=$out/$summary" \
            "$image" run --quiet "$@" /bench/load.js
    fi
}
for rate in "$@"; do
    [[ $rate =~ ^[1-9][0-9]*$ ]] || exit 2
    run_sample "${WARMUP_SECONDS:-60}" "warmup-$rate.json"
    run_sample "${SAMPLE_SECONDS:-120}" "rate-$rate.json" --out "json=$out/k6-$rate.json.gz"
done
