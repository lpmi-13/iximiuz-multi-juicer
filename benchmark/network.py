#!/usr/bin/env python3
"""Measure same-node and cross-node paths in a new disposable namespace."""
import argparse
import json
import subprocess
import time


def kubectl(*args, data=None):
    return subprocess.check_output(["kubectl", *args], input=data, text=True)


def object_(kind, name, **body):
    return {"apiVersion": "v1", "kind": kind, "metadata": {"name": name}, **body}


def probe_pod(name, node, role, command, host_network=False):
    manifest = object_("Pod", name, spec={
        "nodeSelector": {"kubernetes.io/hostname": node},
        "hostNetwork": host_network,
        "containers": [{
            "name": "probe", "image": "lab.invalid/multi-juicer-probes:1",
            "imagePullPolicy": "Never", "command": command,
        }],
    })
    manifest["metadata"]["labels"] = {"probe": role}
    return manifest


PROBE = """
import http.client, json, math, statistics, sys, time
host, count = sys.argv[1], int(sys.argv[2])
samples = []
for _ in range(count):
    started = time.perf_counter()
    con = http.client.HTTPConnection(host, 8080, timeout=1)
    try:
        con.request('GET', '/')
        response = con.getresponse()
        if response.status == 200 and response.read().strip() == b'benchmark':
            samples.append((time.perf_counter() - started) * 1000)
    except OSError:
        pass
    finally:
        con.close()
samples.sort()
print(json.dumps(dict(requests=count, failed=count-len(samples), samples_ms=samples,
    p50_ms=statistics.median(samples) if samples else None,
    p95_ms=samples[math.ceil(.95*len(samples))-1] if samples else None)))
"""
ECHO = ["sh", "-ec", "mkdir -p /tmp/echo; echo benchmark >/tmp/echo/index.html; exec python3 -m http.server 8080 -d /tmp/echo"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", action="store_true")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    ns = f"mj-probes-{int(time.time())}"
    nodes = ["k3s-01", "k3s-02"] if args.pair else ["k3s-01"]
    kubectl("create", "namespace", ns)

    def k(*command, data=None):
        return kubectl("-n", ns, *command, data=data)

    def apply(manifest):
        k("apply", "-f", "-", data=json.dumps(manifest))

    def probe(source, address, count):
        return json.loads(k("exec", source, "--", "python3", "-c", PROBE, address, str(count)))

    def address(pod, field="podIP"):
        return json.loads(k("get", "pod", pod, "-o", "json"))["status"][field]

    output = {"paths": {}, "policy": {}, "vm_network": {}}
    try:
        apply(probe_pod("allowed", nodes[0], "allowed", ["sleep", "3600"]))
        apply(probe_pod("denied", nodes[0], "denied", ["sleep", "3600"]))
        for index, node in enumerate(nodes):
            name = f"echo-{index}"
            apply(probe_pod(name, node, name, ECHO))
            apply(object_("Service", name, spec={
                "selector": {"probe": name}, "ports": [{"port": 8080, "targetPort": 8080}],
            }))
            if args.pair:
                apply(probe_pod(f"host-{index}", node, f"host-{index}",
                                 ["iperf3", "-s", "-p", "35201"], host_network=True))
        k("wait", "--for=condition=Ready", "pod", "--all", "--timeout=120s")
        output["pod_placement"] = k("get", "pods,endpointslices", "-o", "wide")
        output["interfaces"] = {
            f"echo-{i}": k("exec", f"echo-{i}", "--", "cat", "/sys/class/net/eth0/mtu")
            for i in range(len(nodes))
        }
        for i in range(len(nodes)):
            name = f"echo-{i}"
            service = f"{name}.{ns}.svc.cluster.local"
            pod_ip = address(name)
            for _ in range(15):
                if probe("allowed", service, 1)["failed"] == 0:
                    break
                time.sleep(1)
            path = "same_node" if i == 0 else "cross_node"
            output["paths"][path] = {"pod_ip": probe("allowed", pod_ip, 100),
                                     "service": probe("allowed", service, 100)}
        policy = object_("NetworkPolicy", "echo-ingress", spec={
            "podSelector": {"matchExpressions": [{"key": "probe", "operator": "In",
                                                   "values": [f"echo-{i}" for i in range(len(nodes))]}]},
            "policyTypes": ["Ingress"],
            "ingress": [{"from": [{"podSelector": {"matchLabels": {"probe": "allowed"}}}],
                         "ports": [{"protocol": "TCP", "port": 8080}]}],
        })
        policy["apiVersion"] = "networking.k8s.io/v1"
        apply(policy)
        for i in range(len(nodes)):
            destination = f"echo-{i}.{ns}.svc.cluster.local"
            for _ in range(10):
                if probe("denied", destination, 1)["failed"]:
                    break
                time.sleep(1)
            for client in ("allowed", "denied"):
                result = probe(client, destination, 3)
                expected = 0 if client == "allowed" else 3
                output["policy"][f"{client}:echo-{i}"] = {
                    "expected_failed": expected, "actual_failed": result["failed"],
                    "pass": result["failed"] == expected,
                }
        if args.pair:
            for i, j in ((0, 1), (1, 0)):
                target = address(f"host-{j}", "hostIP")
                output["vm_network"][f"{nodes[i]} to {nodes[j]}"] = {
                    "ping": k("exec", f"host-{i}", "--", "sh", "-c",
                              'ping -c 10 -W 1 "$1" || true', "ping", target),
                    "iperf3": json.loads(k("exec", f"host-{i}", "--", "iperf3",
                                          "-c", target, "-p", "35201", "-t", "5", "-J")),
                }
        print(json.dumps(output, indent=2))
        return 0 if all(result["pass"] for result in output["policy"].values()) else 1
    finally:
        if not args.keep:
            kubectl("delete", "namespace", ns, "--wait=false")


if __name__ == "__main__":
    raise SystemExit(main())
