"""Check admin authorization and optionally provision one new disposable team."""
import argparse
import base64
import http.client
import json
import socket
import subprocess
import time


def request(method, path, body=None, cookie=None):
    connection = http.client.HTTPConnection(socket.gethostname(), 30080, timeout=5)
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    try:
        connection.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("team", nargs="?", help="Name of an unused disposable team")
    args = parser.parse_args()
    api = "/multi-juicer/api"
    admin = base64.b64decode(subprocess.check_output([
        "kubectl", "--kubeconfig=/etc/rancher/k3s/k3s.yaml", "-n", "multi-juicer",
        "get", "secret", "multi-juicer-secret", "-o", "jsonpath={.data.adminPassword}",
    ])).decode()
    require(request("GET", f"{api}/readiness")[0] == 200, "Readiness failed")
    require(request("GET", f"{api}/admin/all")[0] in (401, 403), "Anonymous admin access was not denied")
    status, headers, _ = request("POST", f"{api}/teams/admin/join", {"passcode": admin})
    cookie = headers.get("Set-Cookie", "")
    require(status == 200 and cookie and "; Secure" in cookie and "; HttpOnly" in cookie,
            "Admin sign-in or secure cookie check failed")
    require(request("GET", f"{api}/admin/all", cookie=cookie.split(";", 1)[0])[0] == 200,
            "Admin session did not reach the admin API")
    print("Readiness, anonymous admin denial, admin sign-in, secure cookie, and admin API passed", flush=True)
    if not args.team:
        return
    team_url = f"{api}/teams/{args.team}"
    started = time.monotonic()
    status, headers, body = request("POST", team_url + "/join", {})
    require(status == 200 and json.loads(body).get("passcode"), "New team join failed")
    cookie = headers.get("Set-Cookie", "").split(";", 1)[0]
    require(cookie, "New team session cookie missing")
    while time.monotonic() - started < 240:
        status, _, body = request("GET", team_url + "/status")
        if status == 200 and json.loads(body).get("readiness"):
            status, _, page = request("GET", "/", cookie=cookie)
            if status == 200 and b"<app-root" in page.lower():
                print(f"{args.team} ready and serving Juice Shop in {time.monotonic() - started:.1f}s")
                return
        time.sleep(2)
    raise SystemExit("Team did not serve the Juice Shop page within four minutes")


if __name__ == "__main__":
    main()
