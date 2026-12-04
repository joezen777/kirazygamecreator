#!/usr/bin/env python3
"""E2E: CloudFront -> nginx -> oauth2-proxy (Cognito hosted UI login) -> broker -> Crew dashboard, API, WebSocket.
usage: scripts/auth-e2e.py URL EMAIL PWFILE   (needs `pip install requests certifi`; prints no secrets)
Use a throwaway, admin-created test user (scripts/crew-users.sh add <email> --suppress + set-password); delete it after.
Optional env: WS_SECS (default 70) = how long to hold the WebSocket open; FORGE=1 also tries forged identity headers."""
import base64, os, re, socket, ssl, struct, sys, time, urllib.parse as up
import requests

URL, EMAIL, PW = sys.argv[1].rstrip("/"), sys.argv[2], open(sys.argv[3]).read().strip()
HOST = up.urlsplit(URL).hostname
s = requests.Session()
s.headers["User-Agent"] = "kirazy-e2e/1.0"
red = lambda t: re.sub(r"(token=|code=|state=)[^&\s]+", r"\1<redacted>", t)
ok = True

def step(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {red(info)}")

def get(u, **kw):
    r = s.get(u, allow_redirects=False, timeout=20, **kw)
    return r, r.headers.get("Location", "")

# 1. root, no cookies -> /_crew/login -> Cognito
r, loc = get(URL + "/")
step("GET / -> /_crew/login", r.status_code == 302 and loc == "/_crew/login", f"{r.status_code} {loc}")
r, loc = get(URL + "/_crew/login")
step("GET /_crew/login unauth -> Cognito authorize", r.status_code == 302 and "amazoncognito.com/oauth2/authorize" in loc, f"{r.status_code}")
# 2. hosted UI (classic): authorize -> /login form with _csrf
r, loc = get(loc)
login_url = up.urljoin(r.url, loc) if r.status_code == 302 else r.url
r = s.get(login_url, timeout=20)
m = re.search(r'name="_csrf"\s+value="([^"]+)"', r.text)
step("hosted UI login form", r.status_code == 200 and m, f"{r.status_code}")
r = s.post(login_url, data={"_csrf": m.group(1), "username": EMAIL, "password": PW, "signInSubmitButton": "Sign in"},
           allow_redirects=False, timeout=20)
cb = r.headers.get("Location", "")
step("hosted UI POST -> callback with code", r.status_code == 302 and "/oauth2/callback?code=" in cb, f"{r.status_code} {cb[:80]}")
# 3. callback -> oauth2-proxy session cookie
r, loc = get(cb)
cookies = r.headers.get("Set-Cookie", "")
step("callback sets _oauth2_proxy cookie (Secure, HttpOnly, SameSite=Lax)",
     r.status_code == 302 and "_oauth2_proxy" in cookies and "Secure" in cookies and "HttpOnly" in cookies and "SameSite=Lax" in cookies,
     f"{r.status_code} -> {loc}")
# 4. follow to broker -> /?token=
nxt = up.urljoin(URL + "/", loc)
if not nxt.endswith("/_crew/login"):
    r, loc = get(nxt)  # / -> /_crew/login (no crew cookie yet)
    nxt = up.urljoin(URL + "/", loc)
r, loc = get(nxt)
sc = "\n".join(r.raw.headers.getlist("Set-Cookie")) if hasattr(r.raw.headers, "getlist") else r.headers.get("Set-Cookie", "")
step("broker /_crew/login -> 302 / with Crew session cookie (link never sent to browser)",
     r.status_code == 302 and loc == "/" and "token=" not in loc, f"{r.status_code} {loc[:20]}")
step("broker response no-store", "no-store" in r.headers.get("Cache-Control", ""))
mc = re.search(r"(mc_token_\d+)=[^;]+;([^\n]*)", sc)
attrs = mc.group(2) if mc else ""
step("mc_token cookie Secure+HttpOnly+SameSite=Lax", mc and all(a in attrs for a in ("Secure", "HttpOnly", "SameSite=Lax")),
     f"name={mc.group(1) if mc else None} attrs={attrs.strip()[:90]}")
print("   cookies from broker:", [re.sub(r"=[^;]*;", "=<v>;", c)[:120] for c in sc.split("\n")])
# 6. dashboard + API
r = s.get(URL + "/", allow_redirects=False, timeout=20)
step("GET / with cookies -> Crew UI 200", r.status_code == 200 and ("Kiro Crew" in r.text or "<div id=\"root\"" in r.text), f"{r.status_code} {len(r.text)}B")
for api in ("/api/health", "/api/status", "/api/sessions"):
    r = s.get(URL + api, allow_redirects=False, timeout=20)
    step(f"GET {api}", r.status_code == 200, f"{r.status_code} {r.headers.get('Content-Type','')[:30]} {r.text[:60]!r}")
# 7. WebSocket /api/ws through CloudFront
cookie_hdr = "; ".join(f"{k}={v}" for k, v in s.cookies.items())
import certifi; ctx = ssl.create_default_context(cafile=certifi.where())
sock = ctx.wrap_socket(socket.create_connection((HOST, 443), timeout=20), server_hostname=HOST)
key = base64.b64encode(os.urandom(16)).decode()
sock.sendall((f"GET /api/ws HTTP/1.1\r\nHost: {HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
              f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: {URL}\r\nCookie: {cookie_hdr}\r\n"
              f"User-Agent: kirazy-e2e/1.0\r\n\r\n").encode())
resp = b""
while b"\r\n\r\n" not in resp:
    resp += sock.recv(4096)
head, _, rest = resp.partition(b"\r\n\r\n")
status = head.split(b"\r\n")[0].decode()
step("WebSocket upgrade /api/ws", " 101 " in status, status)
frames, t0, buf = 0, time.time(), rest
sock.settimeout(5)
first = ""
while time.time() - t0 < float(os.environ.get("WS_SECS", "70")):
    try:
        data = sock.recv(65536)
        if not data:
            break
        buf += data
    except socket.timeout:
        continue
    while len(buf) >= 2:
        b1, b2 = buf[0], buf[1]; ln = b2 & 0x7F; off = 2
        if ln == 126: ln = struct.unpack(">H", buf[2:4])[0]; off = 4
        elif ln == 127: ln = struct.unpack(">Q", buf[2:10])[0]; off = 10
        if len(buf) < off + ln: break
        payload, buf = buf[off:off + ln], buf[off + ln:]
        frames += 1
        if not first: first = payload[:60].decode("utf-8", "replace")
        if b1 & 0x0F == 0x9:  # ping -> pong (masked)
            mk = os.urandom(4); sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + mk + bytes(c ^ mk[i % 4] for i, c in enumerate(payload)))
        if b1 & 0x0F == 0x8:
            print("   ws closed by server", payload[:2].hex()); t0 = 0; break
alive = time.time() - (t0 or time.time())
step("WebSocket receives frames and stays open", frames > 0 and t0 != 0, f"frames={frames} first={first!r} open>={int(alive)}s")
sock.close()
print("RESULT:", "ALL PASS" if ok else "FAILURES")
if os.environ.get("FORGE"):
    r = s.get(URL + "/_crew/login", allow_redirects=False, timeout=20,
              headers={"X-Forwarded-Email": "evil@example.invalid", "X-Kirazy-Broker": "guess", "X-Auth-Request-Email": "evil@example.invalid"})
    print("forged-header login as session user:", r.status_code, r.headers.get("Location"))
