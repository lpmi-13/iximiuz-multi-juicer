#!/usr/bin/env python3
"""Render the owner-only manifest for an explicitly approved baked rootfs."""
import argparse
from pathlib import Path
import re

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("image", help="Publicly readable digest-pinned GHCR rootfs")
args = parser.parse_args()
if not re.fullmatch(r"ghcr\.io/[a-z0-9_./-]+@sha256:[0-9a-f]{64}", args.image):
    parser.error("Use a GHCR image with its immutable sha256 digest")
manifest = Path(__file__).with_name("manifest.yaml").read_text()
manifest = manifest.replace("source: k3s-bare", "source: oci://" + args.image, 1)
print(manifest.replace("  accessControl:", """  initTasks:
    deploy:
      init: true
      machine: k3s-01
      user: root
      timeout_seconds: 900
      run: |
        bash /opt/multi-juicer-lab/deploy.sh --install-only
  accessControl:""", 1), end="")
