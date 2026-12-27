#!/usr/bin/env bash
# Build and publish the public playground's disk image, then update the playground.
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
manifest="${here}/manifest.yaml"
remote_name="${PLAYGROUND_NAME:-multi-juicer-lab-800b1e4a}"
image="${ROOTFS_IMAGE:-ghcr.io/lpmi-13/multi-juicer-lab-rootfs}"

usage() {
  cat <<'USAGE'
Usage: bash playground/iximiuz/publish.sh [new-image-tag]
       bash playground/iximiuz/publish.sh --sync-remote

Without a tag, publish v1 when the manifest still uses the stock k3s-bare disk,
or increment the vN tag in playground/iximiuz/manifest.yaml to v(N+1). Build and
push the image, pin its new digest, and update the existing iximiuz playground.
Set PLAYGROUND_NAME to target a different existing playground, and ROOTFS_IMAGE
to push to a different GHCR package.
--sync-remote updates only the playground. Use it for changes that are only in
the manifest, or to retry after a successful push.
USAGE
}

sync_remote() {
  if ! labctl playground manifest "${remote_name}" >/dev/null; then
    echo "error: cannot read playground '${remote_name}'; check PLAYGROUND_NAME and labctl authentication." >&2
    return 1
  fi
  labctl playground update "${remote_name}" --file "${manifest}"
}

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  usage
  exit 0
fi
if [[ "${1:-}" == "--sync-remote" && $# -eq 1 ]]; then
  sync_remote
  exit 0
fi
if [[ $# -gt 1 || "${1:-}" == -* ]]; then
  usage >&2
  exit 1
fi

# The manifest is the version source of truth for the image tag and for Multi Juicer.
metadata="$(python3 - "${manifest}" "${image}" <<'PY'
import re
import sys

text = open(sys.argv[1], encoding="utf-8").read()
sources = re.findall(r"^ +- source: (\S+)$", text, re.M)
versions = re.findall(r"--version (\d+\.\d+\.\d+)(?= )", text)
if len(sources) != 1 or len(versions) != 1:
    raise SystemExit("error: expected one drive source and one Multi Juicer --version in the manifest")
if sources[0] == "k3s-bare":
    tag = "none"
elif match := re.fullmatch(rf"oci://{re.escape(sys.argv[2])}:(v[1-9][0-9]*)@sha256:[0-9a-f]{{64}}", sources[0]):
    tag = match[1]
else:
    raise SystemExit(f"error: unexpected drive source '{sources[0]}'; expected k3s-bare or "
                     f"oci://{sys.argv[2]}:vN@sha256:...")
print(tag, versions[0])
PY
)"
read -r current_tag multi_juicer_version <<< "${metadata}"

if [[ $# -eq 1 ]]; then
  next_tag="$1"
elif [[ "${current_tag}" == none ]]; then
  next_tag="v1"
else
  next_tag="v$((10#${current_tag#v} + 1))"
fi
if [[ ! "${next_tag}" =~ ^v[1-9][0-9]*$ || "${next_tag}" == "${current_tag}" || ${#next_tag} -gt 128 ]]; then
  echo "error: invalid or current image tag '${next_tag}'; expected v1, v2, ..." >&2
  exit 1
fi

work="$(mktemp -d)"
temp_manifest=""
trap 'rm -rf -- "${work}" ${temp_manifest:+"${temp_manifest}"}' EXIT

echo "Building ${image}:${next_tag} with Multi Juicer ${multi_juicer_version}..."
# The image copies nothing from this repository, so the build context is an empty directory.
mkdir "${work}/context" "${work}/anonymous"
docker build --platform linux/amd64 --build-arg "MULTI_JUICER_VERSION=${multi_juicer_version}" \
  --file "${here}/public-rootfs.Dockerfile" --tag "${image}:${next_tag}" "${work}/context"

# docker's output is shown as it goes, so a failed push shows which layer it reached, and is
# kept in a file to read the digest from.
echo "Pushing ${image}:${next_tag}..."
if ! docker push "${image}:${next_tag}" 2>&1 | tee "${work}/push.log"; then
  echo "error: pushing ${image}:${next_tag} failed; docker's output is above." >&2
  echo "Nothing was pinned, and the playground was not updated." >&2
  echo "Rerun 'bash playground/iximiuz/publish.sh' to retry; layers already on the registry are not uploaded again." >&2
  exit 1
fi
digest="$(sed -nE 's/.*digest: (sha256:[0-9a-f]{64}).*/\1/p' "${work}/push.log" | tail -n 1)"
if [[ -z "${digest}" ]]; then
  echo "error: docker push did not report a digest for ${image}:${next_tag}." >&2
  exit 1
fi

# A private GHCR package cannot boot in iximiuz, even when local Docker can push it.
# An empty Docker configuration has no credentials, so this reads the image anonymously.
if ! DOCKER_CONFIG="${work}/anonymous" docker manifest inspect "${image}@${digest}" >/dev/null; then
  echo "error: ${image}@${digest} was pushed but isn't publicly readable." >&2
  echo "New GHCR packages start out private. Set the package's visibility to Public on GitHub" >&2
  echo "(your profile > Packages > ${image##*/} > Package settings), then rerun this command." >&2
  echo "Nothing was pinned, and the playground was not updated." >&2
  exit 1
fi

temp_manifest="$(mktemp "${manifest}.XXXXXX")"
sed -E "s|^( +- source: ).*|\1oci://${image}:${next_tag}@${digest}|" "${manifest}" > "${temp_manifest}"
chmod --reference="${manifest}" "${temp_manifest}"
mv -- "${temp_manifest}" "${manifest}"

if ! sync_remote; then
  echo "Image pushed and manifest updated; retry: bash playground/iximiuz/publish.sh --sync-remote" >&2
  exit 1
fi
echo "Published ${next_tag} and updated ${remote_name}. Commit the new pin in manifest.yaml."
