#!/usr/bin/env python3
"""Summarize fresh benchmark repetitions from per-run result directories."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from statistics import median


def load(path):
    return json.loads(path.read_text())


def summary(values):
    return {"median": median(values), "min": min(values), "max": max(values), "n": len(values)}


def difference(reference, comparison):
    if reference is None or comparison is None:
        return None
    diff = comparison - reference
    return {"absolute": diff, "percent": 100 * diff / reference if reference else None}


def collect(root):
    data = defaultdict(lambda: defaultdict(list))
    runs = []
    for meta_file in sorted(root.glob("*/run.json")):
        directory = meta_file.parent
        metadata = load(meta_file)
        tier, mode, shape, placement = (metadata[key] for key in ("tier", "mode", "shape", "placement"))
        group = data[(tier, mode, metadata["region"], metadata["teams"], shape, placement)]
        measurements = {}
        best = 0
        for path in sorted(directory.glob("rate-*.json")):
            result = load(path)
            if result["duration"] != 120:
                continue
            rate = result["rate"]
            measurements[str(rate)] = result
            for route in ("scoreboard", "shop"):
                for metric, value in result[route].items():
                    if isinstance(value, (int, float)):
                        group[f"{rate}/{route}/{metric}"].append(value)
            if result["passes"]:
                best = max(best, rate)
        if measurements:
            group["highest_passing_rate"].append(best)
        if (directory / "network.json").is_file():
            network = load(directory / "network.json")
            for target in ("pod_ip", "service"):
                paths = network["paths"]
                same = paths["same_node"][target]["p95_ms"]
                cross = paths.get("cross_node", {}).get(target, {}).get("p95_ms")
                if same is not None:
                    group[f"network/{target}/same_p95_ms"].append(same)
                if cross is not None:
                    group[f"network/{target}/cross_p95_ms"].append(cross)
                paired = difference(same, cross)
                if paired is not None:
                    for metric, value in paired.items():
                        if value is not None:
                            group[f"network/{target}/paired_{metric}"].append(value)
            for direction, metrics in network.get("vm_network", {}).items():
                ping = metrics["ping"]
                rtt = re.search(r"=\s*[\d.]+/([\d.]+)/[\d.]+/[\d.]+\s*ms", ping)
                loss = re.search(r"([\d.]+)% packet loss", ping)
                if rtt:
                    group[f"vm/{direction}/mean_rtt_ms"].append(float(rtt[1]))
                if loss:
                    group[f"vm/{direction}/packet_loss_percent"].append(float(loss[1]))
                end = metrics["iperf3"].get("end", {})
                if "sum_received" in end:
                    group[f"vm/{direction}/received_mbit_s"].append(end["sum_received"]["bits_per_second"] / 1e6)
                retransmits = end.get("sum_sent", {}).get("retransmits")
                if retransmits is not None:
                    group[f"vm/{direction}/retransmits"].append(retransmits)
        provisioning = directory / "provisioning.json"
        if provisioning.is_file():
            for team, metrics in load(provisioning).items():
                for name, value in metrics.items():
                    group[f"provisioning/{team}/{name}"].append(value)
        for path in sorted(directory.glob("recovery-*.json")):
            fault = path.stem.removeprefix("recovery-")
            recovery = load(path)
            for endpoint, values in recovery["endpoints"].items():
                group[f"{fault}/{endpoint}/failed_samples"].append(values["failed_samples"])
                if values["recovery_seconds"] is not None:
                    group[f"{fault}/{endpoint}/recovery_seconds"].append(values["recovery_seconds"])
        runs.append({"directory": directory.name, **metadata, "rates": measurements})
    return data, runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    groups, runs = collect(args.results)
    cases = []
    for key, metrics in sorted(groups.items()):
        tier, mode, region, teams, shape, placement = key
        metrics = {name: summary(values) for name, values in sorted(metrics.items())}
        baseline = groups.get((tier, mode, region, teams, f"{tier}-single", "single"), {})
        deltas = {}
        if placement != "single":
            for name in metrics.keys() & baseline.keys():
                if name.endswith(("p95_ms", "successful_per_second", "recovery_seconds")) and not name.startswith("network/"):
                    deltas[name] = difference(median(baseline[name]), metrics[name]["median"])
        cases.append({"tier": tier, "mode": mode, "region": region, "teams": teams, "shape": shape,
                      "placement": placement, "metrics": metrics, "delta_from_single": deltas})
    print(json.dumps({"runs": runs, "cases": cases}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
