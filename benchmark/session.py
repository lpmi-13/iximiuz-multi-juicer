#!/usr/bin/env python3
"""Create comparable disposable team sessions and measure recovery through a local tunnel."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit

API = "/multi-juicer/api"
TEAMS = ("bench-one", "bench-two")


def origin(value):
    url = urlsplit(value)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port or url.path not in ("", "/"):
        raise ValueError("Use an HTTP URL on a loopback labctl port-forward")
    return url


def call(url, path, cookie=None, payload=None):
    connection = http.client.HTTPConnection(url.hostname, url.port, timeout=2)
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    try:
        connection.request("POST" if payload is not None else "GET", path,
                           json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def team_page(url, cookie):
    status, _, content = call(url, "/", cookie=cookie)
    return status == 200 and b"<app-root" in content.lower()


def create(args):
    url = origin(args.origin)
    path = Path(args.sessions)
    if path.exists() or not path.parent.is_dir():
        raise SystemExit("Choose a new session file in an existing directory")
    print("Creating disposable teams through the local tunnel", file=sys.stderr, flush=True)
    sessions = {}
    timings = {}
    for team in TEAMS[:args.teams]:
        started = time.monotonic()
        status, headers, _ = call(url, f"{API}/teams/{team}/join", payload={})
        accepted = time.monotonic()
        cookie = headers.get("Set-Cookie", "").split(";", 1)[0]
        if status != 200 or not cookie or "; Secure" in headers.get("Set-Cookie", ""):
            raise SystemExit(f"Join failed for {team}. Use a fresh release and the private benchmark cookie profile.")
        for _ in range(120):
            if team_page(url, cookie):
                break
            time.sleep(2)
        else:
            raise SystemExit(f"{team} did not serve Juice Shop")
        sessions[team] = cookie
        timings[team] = {"join_seconds": accepted - started, "accept_to_page_seconds": time.monotonic() - accepted}
    path = Path(args.sessions)
    fd = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w")
    with fd:
        json.dump(sessions, fd)
    print(json.dumps(timings, indent=2))


def recover(args):
    url = origin(args.origin)
    sessions = json.loads(Path(args.sessions).read_text())
    names = ["scoreboard", *sessions]
    stats = {name: {"failed_samples": 0, "recovery_seconds": None, "consecutive": 0} for name in names}

    def score_snapshot():
        status, _, body = call(url, f"{API}/score-board/top")
        if status != 200:
            raise ValueError("Scoreboard did not return 200")
        return {row["name"]: row["score"] for row in json.loads(body)["teams"] if row["name"] in sessions}

    before = score_snapshot()

    def probe(name):
        try:
            return len(score_snapshot()) == len(sessions) if name == "scoreboard" else team_page(url, sessions[name])
        except (OSError, http.client.HTTPException, ValueError):
            return False

    with ThreadPoolExecutor() as workers:
        if not all(workers.map(probe, names)):
            raise SystemExit("Every endpoint must pass the pre-fault check")
        started = time.monotonic()
        fault = subprocess.Popen(args.command, stdout=subprocess.DEVNULL)
        samples = []
        try:
            while (elapsed := time.monotonic() - started) < args.timeout:
                sample = dict(zip(names, workers.map(probe, names)))
                samples.append({"seconds": round(elapsed, 3), **sample})
                fault_finished = fault.poll() is not None
                for name, passed in sample.items():
                    entry = stats[name]
                    if not passed:
                        entry["failed_samples"] += 1
                        entry["consecutive"] = 0
                        entry["recovery_seconds"] = None
                    elif fault_finished:
                        entry["consecutive"] += 1
                        if entry["consecutive"] == 3:
                            entry["recovery_seconds"] = time.monotonic() - started
                if fault_finished and elapsed >= args.observation and all(
                        entry["consecutive"] >= 3 for entry in stats.values()):
                    break
                time.sleep(max(0, 1 - (time.monotonic() - started - elapsed)))
        finally:
            if fault.poll() is None:
                fault.terminate()
                fault.wait(timeout=5)
    try:
        after = score_snapshot()
    except (OSError, http.client.HTTPException, ValueError):
        after = None
    print(json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "fault_exit_code": fault.returncode, "teams_before": before,
        "teams_after": after, "fixture_score_restored": before == after,
        "endpoints": stats, "samples": samples,
    }, indent=2))
    return 0 if fault.returncode == 0 and before == after and all(
        entry["recovery_seconds"] is not None for entry in stats.values()) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:30080")
    parser.add_argument("--sessions", required=True)
    commands = parser.add_subparsers(dest="mode", required=True)
    create_parser = commands.add_parser("create")
    create_parser.add_argument("--teams", type=int, choices=(1, 2), default=2)
    recover_parser = commands.add_parser("recover")
    recover_parser.add_argument("--observation", type=int, default=90)
    recover_parser.add_argument("--timeout", type=int, default=300)
    recover_parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.mode == "create":
        return create(args)
    if args.command[:1] == ["--"]:
        args.command.pop(0)
    if not args.command:
        parser.error("recover requires a fault command after --")
    return recover(args)


if __name__ == "__main__":
    raise SystemExit(main())
