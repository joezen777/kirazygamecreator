#!/usr/bin/env python3
"""crew-login broker: turns a Cognito-authenticated browser into a Kiro Crew dashboard session.

Runs INSIDE the kirocrew container (as the kirocrew user, started by the host's kirazy-broker.service via
`docker exec -i`), because `kirocrew token` only mints for a caller it can prove is this install's own user
(local secret + connected-peer check). It listens on 127.0.0.1:8099 in the shared network namespace, so only
nginx/oauth2-proxy (same namespace) can reach it; nothing is published.

GET /_crew/login
  requires  X-Kirazy-Broker: <key>       set by nginx only on /_crew/ (key read from stdin at start, never on disk
                                         inside the container, never logged)
            X-Forwarded-Email: <email>   set by oauth2-proxy after a verified Cognito login (it strips client copies)
  checks    email is exactly @ALLOWED_EMAIL_DOMAIN (third check after the pre-sign-up Lambda and oauth2-proxy)
  does      `kirocrew token --ttl $CREW_TOKEN_TTL`, redeems the 5-min link itself on loopback and 302s the browser
            to / with the gateway's HttpOnly+Secure session cookies, so the link never leaves the instance
            (fallback: 302 to /?token=<link>). Neither token nor cookie is ever logged.
`crew-broker.py --stop` terminates any other running broker (docker exec children survive their client).
"""
import hmac
import http.server
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ADDR, PORT = "127.0.0.1", 8099
GATEWAY_PORT = int(os.environ.get("KIROCREW_PORT", "5476"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # keep the gateway's own response (and its cookies)
        return None


NO_REDIRECT = urllib.request.build_opener(_NoRedirect)
SCRIPT = os.path.basename(__file__)


def stop_others() -> None:
    me = os.getpid()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            argv = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
        except OSError:
            continue
        if int(pid) != me and len(argv) > 1 and argv[0].endswith(b"python3") and any(
            a.endswith(SCRIPT.encode()) for a in argv[1:2] + argv[2:3]
        ):
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass


def log(**kv) -> None:
    kv["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(json.dumps(kv), file=sys.stderr, flush=True)


class Limiter:
    """Tiny in-memory rate limit: per email and global, sliding 60 s window."""

    def __init__(self, per_key: int, total: int) -> None:
        self.per_key, self.total, self.hits, self.lock = per_key, total, {}, threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            for k in list(self.hits):
                self.hits[k] = [t for t in self.hits[k] if now - t < 60]
                if not self.hits[k]:
                    del self.hits[k]
            if len(self.hits.get(key, [])) >= self.per_key or sum(map(len, self.hits.values())) >= self.total:
                return False
            self.hits.setdefault(key, []).append(now)
            return True


def make_handler(key: str, domain: str, ttl: str, limiter: Limiter):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "crew-broker"
        sys_version = ""

        def log_message(self, *args) -> None:  # default logger would print the request line
            pass

        def reply(self, code: int, body: str = "", location: str = "", cookies=()) -> None:
            self.send_response(code)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            if location:
                self.send_header("Location", location)
            for c in cookies:
                self.send_header("Set-Cookie", c)
            data = body.encode()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path == "/_crew/health":
                return self.reply(200, "ok\n")
            if path != "/_crew/login":
                return self.reply(404, "not found\n")
            if not hmac.compare_digest(self.headers.get("X-Kirazy-Broker", "").encode(), key.encode()):
                log(event="crew-login", outcome="denied", reason="missing proxy key")
                return self.reply(403, "forbidden\n")
            email = self.headers.get("X-Forwarded-Email", "").strip().lower()
            parts = email.split("@")
            if len(parts) != 2 or not parts[0] or parts[1] != domain:
                log(event="crew-login", outcome="denied", reason="email domain")
                return self.reply(403, f"Only @{domain} accounts may use this Crew.\n")
            if not limiter.allow(email):
                log(event="crew-login", outcome="denied", reason="rate limit", user=email)
                return self.reply(429, "Too many logins, wait a minute.\n")
            try:
                out = subprocess.run(
                    ["kirocrew", "token", "--ttl", ttl], capture_output=True, text=True, timeout=30
                )
            except Exception as exc:  # noqa: BLE001
                log(event="crew-login", outcome="error", reason=type(exc).__name__, user=email)
                return self.reply(502, "Could not mint a Crew session; try again.\n")
            m = re.search(r"[?&]token=([A-Za-z0-9._~%+=-]+)", out.stdout)
            if out.returncode != 0 or not m:
                first = (out.stderr.strip().splitlines() or ["no output"])[0][:200]
                log(event="crew-login", outcome="error", reason=first, user=email)
                return self.reply(502, "Could not mint a Crew session; is the gateway up?\n")
            cookies = self.redeem(m.group(1))
            if cookies:
                log(event="crew-login", outcome="granted", user=email, ttl=ttl, mode="cookie")
                return self.reply(302, "", "/", cookies)
            # Fallback: hand the browser the (5-min) link itself.
            log(event="crew-login", outcome="granted", user=email, ttl=ttl, mode="link")
            return self.reply(302, "", "/?token=" + m.group(1))

        def redeem(self, token: str) -> list:
            """Redeem the link on loopback ourselves and return the gateway's session Set-Cookie headers.

            Crew 0.14.1 accepts a link more than once inside its 5-minute window, so the link must not travel:
            it stays on the instance, and the browser gets only the HttpOnly session cookies (the same ones it
            would get by opening the link). Forwarding headers make the gateway treat this exactly like the
            proxied browser request: remote (not "direct local"), HTTPS (Secure cookie), same Host.
            """
            req = urllib.request.Request(
                f"http://127.0.0.1:{GATEWAY_PORT}/?token={token}",
                headers={
                    "Host": self.headers.get("X-Forwarded-Host") or self.headers.get("Host", ""),
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-For": self.headers.get("X-Forwarded-For", "127.0.0.1"),
                    "User-Agent": self.headers.get("User-Agent", "crew-broker"),
                    "Accept": "text/html",
                },
            )
            try:
                with NO_REDIRECT.open(req, timeout=15) as resp:
                    got = resp.headers.get_all("Set-Cookie") or []
            except urllib.error.HTTPError as exc:  # a 3xx/4xx still carries headers
                got = (exc.headers.get_all("Set-Cookie") or []) if exc.code < 400 else []
            except Exception:  # noqa: BLE001
                return []
            ok = any(c.startswith(f"mc_token_{GATEWAY_PORT}=") and "Secure" in c and not c.startswith(
                f"mc_token_{GATEWAY_PORT}=;") for c in got)
            return got if ok else []

    return Handler


def main() -> None:
    if "--stop" in sys.argv:
        stop_others()
        return
    key = sys.stdin.readline().strip()
    domain = os.environ.get("ALLOWED_EMAIL_DOMAIN", "").strip().lower()
    ttl = os.environ.get("CREW_TOKEN_TTL", "8h")
    if len(key) < 32 or not domain or not re.fullmatch(r"\d+[smhd]", ttl):
        log(event="start", outcome="error", reason="need key on stdin, ALLOWED_EMAIL_DOMAIN, CREW_TOKEN_TTL")
        sys.exit(2)
    stop_others()
    time.sleep(0.5)
    srv = http.server.ThreadingHTTPServer((ADDR, PORT), make_handler(key, domain, ttl, Limiter(6, 60)))
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown).start())
    log(event="start", outcome="listening", addr=f"{ADDR}:{PORT}", domain=domain, ttl=ttl)
    srv.serve_forever()


if __name__ == "__main__":
    main()
