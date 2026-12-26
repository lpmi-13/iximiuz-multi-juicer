#!/usr/bin/env python3
"""Forward sanitized event batches between two loopback labctl forwards."""
import argparse
import json
import os
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def loopback(value):
    url = urlsplit(value)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port or url.path not in ("", "/"):
        raise argparse.ArgumentTypeError("Use a loopback HTTP labctl port-forward")
    return value.rstrip("/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=loopback)
    parser.add_argument("destination", type=loopback)
    args = parser.parse_args()
    token = os.environ.get("SPECTATOR_RELAY_TOKEN")
    if not token:
        parser.error("Set SPECTATOR_RELAY_TOKEN")
    cursor = 0
    while True:
        try:
            with urlopen(f"{args.source}/api/relay?after={cursor}", timeout=3) as response:
                frame = json.load(response)
            request = Request(args.destination + "/api/ingest", json.dumps(frame).encode(),
                              {"Content-Type": "application/json", "Authorization": "Bearer " + token})
            with urlopen(request, timeout=3) as response:
                if response.status == 200:
                    cursor = frame["cursor"]
            if len(frame["events"]) < 250:
                time.sleep(1)
        except (URLError, OSError, ValueError, KeyError) as error:
            print(f"Relay retrying from cursor {cursor} ({type(error).__name__})", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    main()
