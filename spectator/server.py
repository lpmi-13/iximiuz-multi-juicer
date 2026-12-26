#!/usr/bin/env python3
"""Serve fixture replay, collect live Multi Juicer scores, or receive a private relay."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import Thread
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
VERSION = 1
MAX_BYTES = 512 * 1024
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
TEAM = re.compile(r"[a-z0-9][a-z0-9-]{1,14}[a-z0-9]")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def time_string(value):
    if not isinstance(value, str):
        raise ValueError("Expected an ISO timestamp")
    value = re.sub(r"\.(\d+)(?=Z|[+-]\d\d:\d\d$)",
                   lambda match: "." + match[1][:6].ljust(6, "0"), value)
    parsed = datetime.fromisoformat(value.removesuffix("Z") + "+00:00" if value.endswith("Z") else value)
    if parsed.tzinfo is None:
        raise ValueError("Missing timestamp offset")
    return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def stable_id(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode()).hexdigest()


def event(competition, run, kind, timestamp, team=None, key=None, **data):
    timestamp = time_string(timestamp)
    identity_time = timestamp[:19] if kind == "challenge_solved" else timestamp
    return {
        "version": VERSION, "id": stable_id(competition, run, kind, identity_time, team, key),
        "competition": competition, "run": run, "kind": kind,
        "event_time": timestamp, "collected_at": now(), "team": team, "key": key, **data,
    }


def text(value, limit=120):
    if not isinstance(value, str):
        raise ValueError("Expected text")
    return value.strip()[:limit]


def team_name(value):
    if not isinstance(value, str) or not TEAM.fullmatch(value):
        raise ValueError("Invalid team display ID")
    return value


def integer(value, maximum=1_000_000):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Integer out of range")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError("Expected a boolean")
    return value


def sanitize_event(row, competition, run):
    if row["version"] != VERSION or (row["competition"], row["run"]) != (competition, run):
        raise ValueError("Event belongs to a different schema or run")
    kind = row["kind"]
    team = team_name(row["team"]) if kind in {
        "team_created", "team_status", "team_removed", "challenge_solved"
    } else None
    key = None
    data = {}
    if kind == "challenge_solved":
        key = text(row["key"], 80)
        data = {"name": text(row["name"]), "category": text(row["category"]),
                "difficulty": integer(row["difficulty"], 10), "points": integer(row["points"], 100),
                "first": boolean(row["first"])}
    elif kind == "team_status":
        data = {"ready": boolean(row["ready"])}
    elif kind == "highlight":
        key = text(row["key"], 64)
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValueError("Invalid highlight ID")
        data = {"caption": text(row["caption"], 240)}
    elif kind not in {"team_created", "team_removed"}:
        raise ValueError("Unknown event type")
    result = event(competition, run, kind, row["event_time"], team, key, **data)
    if result["id"] != row["id"]:
        raise ValueError("Event ID does not match payload")
    result["collected_at"] = time_string(row["collected_at"])
    return result


def sanitize_snapshot(snapshot):
    return {
        "total": integer(snapshot["total"]),
        "gap": boolean(snapshot["gap"]),
        "updated": time_string(snapshot["updated"]),
        "teams": [{
            "team": team_name(row["team"]), "score": integer(row["score"]),
            "rank": integer(row["rank"]), "solved": integer(row["solved"]),
            "ready": boolean(row["ready"]),
        } for row in snapshot["teams"][:24]],
    }


class Store:
    def __init__(self, path, competition, run):
        self.path = path
        self.competition = competition
        self.run = run
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                  seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, body TEXT NOT NULL);
            """)
            row = db.execute("SELECT body FROM state WHERE name = 'identity'").fetchone()
            identity = json.dumps([competition, run])
            if row and row[0] != identity:
                raise SystemExit("Choose a fresh database path for a different competition or run")
            db.execute("INSERT OR IGNORE INTO state VALUES ('identity', ?)", (identity,))

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def append(self, events, snapshot=None):
        rows = [sanitize_event(row, self.competition, self.run) for row in events]
        snapshot = sanitize_snapshot(snapshot) if snapshot is not None else None
        with closing(self.connect()) as db, db:
            db.executemany("INSERT OR IGNORE INTO events (id, body) VALUES (?, ?)",
                           [(row["id"], json.dumps(row)) for row in rows])
            if snapshot is not None:
                body = json.dumps(snapshot)
                db.execute("INSERT INTO state VALUES ('snapshot', ?) ON CONFLICT(name) DO UPDATE "
                           "SET body=excluded.body WHERE json_extract(excluded.body, '$.updated') "
                           ">= json_extract(state.body, '$.updated')", (body,))

    def read(self, after=0, limit=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            result = db.execute("SELECT body FROM state WHERE name = 'snapshot'").fetchone()
            query = "SELECT seq, body FROM events WHERE seq > ? ORDER BY seq"
            rows = db.execute(query if limit is None else query + " LIMIT ?", (after,) if limit is None else
                              (after, limit)).fetchall()
        return {"snapshot": json.loads(result[0]) if result else None,
                "events": [json.loads(body) for _, body in rows], "cursor": rows[-1][0] if rows else after}

    def raw_snapshot(self):
        return self.read(limit=0)["snapshot"]


def fetch(base, path):
    with urlopen(base + "/multi-juicer/api" + path, timeout=2) as response:
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("Upstream response exceeded limit")
        return json.loads(body)


def collect(store, upstream):
    competition, run = store.competition, store.run
    archive = store.read()
    prior_solves = {(row["team"], row["key"]) for row in archive["events"] if row["kind"] == "challenge_solved"}
    known = {row["team"] for row in (archive["snapshot"] or {}).get("teams", [])}
    last_feed = set()
    challenges = None
    archive_ids = {row["id"] for row in archive["events"]}
    known_joins = {row["team"]: row["event_time"] for row in archive["events"] if row["kind"] == "team_created"}
    readiness = {row["team"]: row["ready"] for row in archive["events"] if row["kind"] == "team_status"}
    for row in archive["events"]:
        if row["kind"] == "team_removed":
            known_joins.pop(row["team"], None)
            readiness.pop(row["team"], None)
    with ThreadPoolExecutor(max_workers=28) as workers:
        while True:
            start = time.monotonic()
            try:
                board_request = workers.submit(fetch, upstream, "/score-board/top")
                feed_request = workers.submit(fetch, upstream, "/activity-feed")
                if challenges is None:
                    challenges = {
                        row["key"]: {"name": row["name"], "category": row["category"],
                                     "difficulty": row["difficulty"], "first": row["firstSolver"]}
                        for row in fetch(upstream, "/challenges")["challenges"]
                    }
                board, feed = board_request.result(), feed_request.result() or []
                seen = {team_name(row["name"]) for row in board["teams"] or []}
                seen.update(team_name(row["team"]) for row in feed or [])
                names = seen | known
                status_requests = {name: workers.submit(fetch, upstream, f"/teams/{quote(name)}/status")
                                   for name in names}
                rows = []
                feed_ids = set()
                updated = now()
                joins = dict(known_joins)
                next_readiness = dict(readiness)
                for item in reversed(feed):
                    if item["eventType"] != "team_created":
                        continue
                    team, timestamp = item["team"], time_string(item["timestamp"])
                    joins[team] = timestamp
                    row = event(competition, run, "team_created", timestamp, team)
                    rows.append(row)
                    feed_ids.add(row["id"])
                for item in reversed(feed):
                    if item["eventType"] != "challenge_solved" or item["challengeKey"] not in challenges:
                        continue
                    team, key = item["team"], item["challengeKey"]
                    metadata = challenges[key]
                    row = event(competition, run, "challenge_solved", item["timestamp"], team, key,
                                name=metadata["name"], category=metadata["category"],
                                difficulty=metadata["difficulty"], points=item["points"],
                                first=item.get("isFirstSolve", False))
                    rows.append(row)
                    feed_ids.add(row["id"])
                # Upstream feed and status use different timestamp precision. Match by team,
                # challenge and current team lifetime before adding reconciled solves.
                solves = {(row["team"], row["key"]) for row in rows if row["kind"] == "challenge_solved"}
                solves.update(pair for pair in prior_solves if joins.get(pair[0]) == known_joins.get(pair[0]))
                statuses = {}
                for team, result in status_requests.items():
                    try:
                        status = result.result()
                    except HTTPError as error:
                        if error.code != 404:
                            raise
                        if team in known:
                            rows.append(event(competition, run, "team_removed", updated, team))
                        joins.pop(team, None)
                        next_readiness.pop(team, None)
                        continue
                    statuses[team] = status
                    if team not in joins:
                        solved_times = [time_string(item["solvedAt"]) for item in status["solvedChallenges"] or []]
                        joined = min(solved_times, default=updated)
                        joins[team] = joined
                        rows.append(event(competition, run, "team_created", joined, team))
                    if team not in readiness or readiness[team] != status["readiness"]:
                        rows.append(event(competition, run, "team_status", updated, team, ready=status["readiness"]))
                        next_readiness[team] = status["readiness"]
                    for solved in status["solvedChallenges"] or []:
                        key = solved["key"]
                        metadata = challenges.get(key)
                        if not metadata or (team, key) in solves:
                            continue
                        rows.append(event(competition, run, "challenge_solved", solved["solvedAt"], team, key,
                                          name=metadata["name"], category=metadata["category"],
                                          difficulty=metadata["difficulty"], points=metadata["difficulty"] * 10,
                                          first=metadata["first"] == team))
                        solves.add((team, key))
                previous = store.raw_snapshot() or {}
                gap = previous.get("gap", False) or (
                    len(feed) == 30 and not feed_ids.intersection(last_feed or archive_ids)
                ) or board["totalTeams"] > 24
                teams = [{
                    "team": row["name"], "score": row["score"], "rank": row["position"],
                    "solved": row["solvedChallengeCount"], "ready": statuses[row["name"]]["readiness"],
                } for row in board["teams"] or [] if row["name"] in statuses]
                store.append(rows, {"total": board["totalTeams"], "teams": teams, "gap": gap, "updated": updated})
                last_feed, prior_solves = feed_ids, {pair for pair in solves if pair[0] in statuses}
                known, known_joins, readiness = set(statuses), joins, next_readiness
            except (URLError, TimeoutError, ValueError, KeyError, TypeError, OSError) as error:
                print(f"Waiting for Multi Juicer data ({type(error).__name__})", flush=True)
            time.sleep(max(0.25, 2 - (time.monotonic() - start)))


def handler(store, token, fixture_mode, collector_mode, relay_token):
    class Handler(BaseHTTPRequestHandler):
        def send(self, status, body, content_type="application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status, value):
            self.send(status, json.dumps(value).encode())

        def do_GET(self):
            request = urlsplit(self.path)
            if request.path == "/api/board":
                self.send_json(200, {"fixture": fixture_mode, **store.read()})
            elif request.path == "/api/relay" and collector_mode:
                try:
                    cursor = max(0, int(parse_qs(request.query).get("after", ["0"])[0]))
                    self.send_json(200, store.read(cursor, limit=250))
                except (ValueError, OverflowError):
                    self.send_json(400, {"error": "Invalid cursor"})
            elif request.path == "/api/replay.jsonl":
                rows = store.read()["events"]
                self.send(200, "".join(json.dumps(row) + "\n" for row in rows).encode(),
                          "application/x-ndjson; charset=utf-8")
            elif request.path in ("/", "/app.js", "/style.css"):
                name, content_type = {
                    "/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                    "/style.css": ("style.css", "text/css"),
                }[request.path]
                self.send(200, (HERE / name).read_bytes(), content_type + "; charset=utf-8")
            else:
                self.send_json(404, {"error": "Unknown page"})

        def do_POST(self):
            if self.path not in ("/api/highlight", "/api/ingest"):
                self.send_json(404, {"error": "Unknown endpoint"})
                return
            secret = token if self.path == "/api/highlight" else relay_token
            if not secret or not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                                    ("Bearer " + secret).encode()):
                self.send_json(403, {"error": "This action requires an authorized token"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BYTES:
                    raise ValueError("Invalid request size")
                payload = json.loads(self.rfile.read(length))
                if self.path == "/api/ingest":
                    store.append(payload["events"], payload.get("snapshot"))
                else:
                    key, caption = text(payload["id"], 64), text(payload["caption"], 240)
                    events = store.read()["events"]
                    if not any(row["id"] == key and row["kind"] in {"team_created", "challenge_solved"}
                               for row in events):
                        raise ValueError("Select a join or solve to highlight")
                    timestamp = max(row["event_time"] for row in events) if fixture_mode else now()
                    store.append([event(store.competition, store.run, "highlight", timestamp, key=key, caption=caption)])
                self.send_json(200, {"saved": True})
            except (TypeError, ValueError, KeyError):
                self.send_json(400, {"error": "Invalid event or caption"})

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--database", default="results/spectator.sqlite3")
    parser.add_argument("--competition", default="multi-juicer")
    parser.add_argument("--run", default="fixture")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--upstream", help="Multi Juicer HTTP origin on the private lab or loopback tunnel")
    mode.add_argument("--receive", action="store_true", help="Accept authenticated frames from a relay")
    args = parser.parse_args()
    if not SLUG.fullmatch(args.competition) or not SLUG.fullmatch(args.run):
        parser.error("Competition and run must be lowercase slugs")
    os.umask(0o077)
    path = Path(args.database)
    path.parent.mkdir(parents=True, exist_ok=True)
    store = Store(path, args.competition, args.run)
    token = os.environ.get("SPECTATOR_HOST_TOKEN", "")
    relay_token = os.environ.get("SPECTATOR_RELAY_TOKEN", "") if args.receive else ""
    fixture_mode = not (args.upstream or args.receive)
    if args.receive and not relay_token:
        parser.error("Set SPECTATOR_RELAY_TOKEN for the receiving process")
    if args.upstream:
        upstream = urlsplit(args.upstream)
        if upstream.scheme not in {"http", "https"} or not upstream.hostname or upstream.username or upstream.path not in {"", "/"} or upstream.query or upstream.fragment:
            parser.error("Provide a private HTTP(S) origin")
        Thread(target=collect, args=(store, args.upstream.rstrip("/")), daemon=True).start()
    elif fixture_mode:
        fixture = json.loads((HERE / "fixture.json").read_text())
        rows = [
            event(args.competition, args.run, row["kind"], row["event_time"],
                  row.get("team"), row.get("key"), **row.get("data", {}))
            for row in fixture["events"]
        ]
        store.append(rows, fixture["snapshot"])
    server = ThreadingHTTPServer((args.host, args.port), handler(
        store, token, fixture_mode, bool(args.upstream), relay_token,
    ))
    print(f"Spectator view listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
