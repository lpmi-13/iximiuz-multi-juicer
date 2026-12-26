#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(cd -- "$here/../.." && pwd)
source_dir=${MULTI_JUICER_SRC:-"$root/../multi-juicer"}
bundle=${LAB_BUNDLE:-"$root/dist/lab"}
revision=863e78b9d91461f2db9d1e3eb5d789a215dd34dd
chart=multi-juicer-8.0.0-local-unreleased.tgz
app_image=lab.invalid/multi-juicer:863e78b9d914
juice_image=docker.io/bkimminich/juice-shop:v20.5.0

if [[ $# -gt 1 || ${1:-} != "" && ${1:-} != --reuse-app-image ]]; then
    echo "Usage: $0 [--reuse-app-image]" >&2
    exit 2
fi
source_dir=$(cd -- "$source_dir" && pwd)
if [[ $(git -C "$source_dir" rev-parse HEAD) != "$revision" ]] ||
    [[ -n $(git -C "$source_dir" status --porcelain --untracked-files=all) ]]; then
    echo "Use a clean Multi Juicer checkout at $revision: $source_dir" >&2
    exit 1
fi
mkdir -p -- "$bundle"
bundle=$(cd -- "$bundle" && pwd)
work=$(mktemp -d "$bundle/.build.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cp "$here"/{values-lab.yaml,nodeport.yaml,deploy.sh,smoke.py} "$work/"
helm lint "$source_dir/helm/multi-juicer" -f "$work/values-lab.yaml"
helm package "$source_dir/helm/multi-juicer" --destination "$work"
test -f "$work/$chart"
if [[ ${1:-} != --reuse-app-image ]]; then
    docker buildx build --platform linux/amd64 --load --build-arg JUICE_SHOP_VERSION=v20.5.0 \
        --tag "$app_image" "$source_dir"
fi
docker pull --platform linux/amd64 "$juice_image"
for image in "$app_image" "$juice_image"; do
    test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64
done
docker save --output "$work/images.tar" "$app_image" "$juice_image"
{
    printf 'revision=%s\n' "$revision"
    for image in "$app_image" "$juice_image"; do
        docker image inspect --format '{{.Id}} {{index .RepoTags 0}}' "$image"
    done
} > "$work/build.txt"
(cd "$work" && sha256sum images.tar "$chart" values-lab.yaml nodeport.yaml deploy.sh smoke.py build.txt > SHA256SUMS)
for file in images.tar "$chart" values-lab.yaml nodeport.yaml deploy.sh smoke.py build.txt SHA256SUMS; do
    mv -- "$work/$file" "$bundle/$file"
done
printf 'Bundle ready at %s\n' "$bundle"
