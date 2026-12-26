#!/usr/bin/env python3
"""Emit an owner-only iximiuz flexbox manifest for a benchmark shape."""
import argparse
import json

ROOTFS = "oci://ghcr.io/iximiuz/labs/rootfs@sha256:113a84bc79e81bf6ccb08760ad1996fd091834c7f86283a1bae5e4f851fcb2d6"
SHAPES = {
    "free-single": [(2, 4)],
    "free-pair": [(2, 4), (2, 4)],
    "paid-single": [(4, 10)],
    "paid-pair": [(2, 5), (2, 5)],
    "paid-large": [(4, 8), (4, 8)],
}


def manifest(shape):
    machines = [
        {
            "name": f"k3s-{index:02}",
            "users": [{"name": "root"}, {"name": "laborant", "default": True}],
            "drives": [{"source": ROOTFS, "mount": "/", "size": "30GiB"}],
            "network": {"interfaces": [{"network": "local"}]},
            "resources": {"cpuCount": cpu, "ramSize": f"{ram}GiB"},
        }
        for index, (cpu, ram) in enumerate(SHAPES[shape], 1)
    ]
    return {
        "kind": "playground",
        "name": f"multi-juicer-{shape}",
        "base": "flexbox",
        "title": f"Multi Juicer benchmark · {shape}",
        "categories": ["kubernetes"],
        "playground": {
            "machines": machines,
            "networks": [{"name": "local", "subnet": "172.16.0.0/24"}],
            "tabs": [{"kind": "terminal", "name": "K3s server", "machine": "k3s-01"}],
            "accessControl": {verb: ["owner"] for verb in ("canList", "canRead", "canStart")},
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shape", choices=SHAPES)
    args = parser.parse_args()
    print(json.dumps(manifest(args.shape), indent=2))
