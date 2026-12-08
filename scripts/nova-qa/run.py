#!/usr/bin/env python3
"""Nova Act QA player: plays a Category Solitaire build at iPhone 15 Pro size and writes an honest report.

  python3 scripts/nova-qa/run.py --dist app/dist --slug <slug> [--out DIR] [--max-acts 25] [--timeout 900]
  python3 scripts/nova-qa/run.py --url https://host/ --slug <slug> ...
  python3 scripts/nova-qa/run.py --smoke --out DIR            # one trivial act on a built-in test page

--dist hosts the built static folder INSIDE this process (http.server thread on 127.0.0.1, random port);
there is no separate server daemon. Auth: Amazon Nova Act AWS service (us-east-1 only) through the default
boto3 credential chain (the EC2 instance role inside the Crew container); workflow definition
`kirazy-qa-player` must exist (create once: see scripts/nova-qa/README.md).
The SDK lives in its own venv (~/.venvs/nova-act, else /opt/nova-act); this script re-executes itself there when the
calling python3 lacks `nova_act`, so the module-level code below is stdlib only.

Outcomes: WIN | INCOMPLETE (budget used, no win) | BLOCKED (browser/auth/page could not start) |
BUILD_FAILED (--dist has no index.html) | SMOKE_OK / SMOKE_FAIL (--smoke).
Exit codes: 0 WIN/INCOMPLETE/SMOKE_OK, 2 usage, 3 BLOCKED/SMOKE_FAIL, 4 BUILD_FAILED, 6 hard timeout.
"""
import argparse
import datetime as dt
import functools
import http.server
import json
import os
import pathlib
import re
import sys
import threading
import time
import traceback

RUNNER_VERSION = "1.0.0"
WORKFLOW_DEFINITION = "kirazy-qa-player"
DEFAULT_MODEL = "nova-act-latest"
REGION = "us-east-1"  # the only region with the Nova Act service (2026-12)
PRICE_PER_AGENT_HOUR = 4.75  # USD, aws.amazon.com/nova/pricing (agent hours = elapsed time while an agent works)
DEFAULT_VENV = os.path.expanduser("~/.venvs/nova-act")  # live install (persisted /home/kirocrew volume)
IMAGE_VENV = "/opt/nova-act"  # baked by local/Dockerfile (outside the volume, so the mount cannot hide it)

# iPhone 15 Pro: 393x852 CSS px, DPR 3, iOS 17 Safari.
DEVICE = {"name": "iPhone 15 Pro", "width": 393, "height": 852, "scale": 3, "mobile": True, "touch": True}
IOS_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")

RULES = (
    "You are QA-testing the Category Solitaire web game on a phone-sized screen. Rules (game-spec/TASK.md): "
    "the score is at the top left. The top row has the face-down SOURCE deck (tap it to deal one card onto the "
    "face-up DRAFT pile; when the source is empty, tap the empty source slot to recycle the draft pile) and the "
    "draft pile (its top card can be played). Below are five FOUNDATION slots: an empty slot accepts only a "
    "category TITLE card; an ITEM card may go onto a slot only if that slot already holds its category's title "
    "card (a counter shows the category and x/y collected). Below is the TABLEAU of five columns; only face-up "
    "cards move. An item card may go onto a face-up item card of the same category or into an empty column; a "
    "title card may go onto an item card of its own category, into an empty column, or into an empty foundation "
    "slot. A correctly stacked same-category sequence moves together. Move cards by tapping a card and then "
    "tapping the destination (tap-to-move). A completed category glitters, disappears and adds 100 points. "
    "When every card is cleared a 'Game Over - You Win!' modal appears."
)
MOVE_ORDER = (
    "Make exactly ONE legal move now, in this order of preference: (1) a face-up item card onto the foundation "
    "slot holding its category title; (2) a face-up title card into an empty foundation slot; (3) a face-up "
    "card onto a same-category face-up card in another tableau column, or into an empty column; (4) otherwise "
    "tap the source deck once to deal a card (or tap the empty source slot to recycle the draft pile). Do not "
    "undo or repeat the previous move. Then stop and report."
)
MOVE_SCHEMA = {
    "type": "object",
    "properties": {
        "moved": {"type": "boolean"},
        "move": {"type": "string"},
        "won": {"type": "boolean"},
        "anomaly": {"type": "string"},
    },
    "required": ["moved", "move", "won", "anomaly"],
}
ORIENT_SCHEMA = {
    "type": "object",
    "properties": {"loaded": {"type": "boolean"}, "score": {"type": "string"}, "board": {"type": "string"}},
    "required": ["loaded", "board"],
}
SMOKE_PAGE = (b"<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
              b"<title>nova-qa smoke</title></head><body style='font:20px sans-serif;padding:24px'>"
              b"<h1 id='msg'>Waiting</h1><button style='font-size:24px;padding:16px' "
              b"onclick=\"document.getElementById('msg').textContent='Pressed'\">Press me</button></body></html>")


# ---------------------------------------------------------------- in-process static host (stdlib only)
class _Handler(http.server.SimpleHTTPRequestHandler):
    """Serves one folder; unknown paths without an extension fall back to index.html (SPA routes)."""

    def log_message(self, *_a):  # keep stdout clean
        pass

    def send_head(self):
        path = self.translate_path(self.path)
        if not os.path.exists(path) and "." not in os.path.basename(self.path.split("?")[0]):
            self.path = "/index.html"
        return super().send_head()


class StaticHost:
    """`with StaticHost(dir) as url:` -> http://127.0.0.1:<random port>/ served by a daemon thread."""

    def __init__(self, directory, smoke_page=None):
        self.directory = str(directory)
        self.smoke_page = smoke_page
        self.httpd = None
        self.thread = None

    def __enter__(self):
        if self.smoke_page is not None:
            page = self.smoke_page

            class Smoke(_Handler):
                def do_GET(self):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)
            handler = Smoke
        else:
            handler = functools.partial(_Handler, directory=self.directory)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="nova-qa-static", daemon=True)
        self.thread.start()
        return "http://127.0.0.1:%d/" % self.httpd.server_address[1]

    def __exit__(self, *_exc):
        self.close()

    def close(self):
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


# ---------------------------------------------------------------- report (stdlib only)
def now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_report(args, target):
    return {
        "runner": "scripts/nova-qa/run.py " + RUNNER_VERSION,
        "slug": args.slug,
        "target_url": target,
        "outcome": None,
        "outcome_reason": "",
        "started_at": now_iso(),
        "ended_at": None,
        "duration_s": 0.0,
        "device": dict(DEVICE, user_agent=IOS_UA, emulation={}),
        "nova_act": {"region": REGION, "workflow_definition": args.workflow_definition, "model_id": args.model_id,
                     "workflow_run_id": None, "session_id": None, "sdk_version": None},
        "budget": {"max_acts": args.max_acts, "steps_per_act": args.steps_per_act, "timeout_s": args.timeout},
        "app_commit": args.app_commit or "",
        "acts": [],
        "acts_executed": 0,
        "steps_executed": 0,
        "agent_seconds": 0.0,
        "estimated_cost_usd": 0.0,
        "final_score": None,
        "findings": {"confirmed": [], "suspected": []},
        "runtime_errors": [],
        "files": {},
        "notes": [],
    }


def finalize(report, t0):
    report["ended_at"] = now_iso()
    report["duration_s"] = round(time.time() - t0, 1)
    report["acts_executed"] = len(report["acts"])
    report["steps_executed"] = sum(a.get("steps") or 0 for a in report["acts"])
    report["agent_seconds"] = round(sum(a.get("seconds") or 0 for a in report["acts"]), 1)
    report["estimated_cost_usd"] = round(report["agent_seconds"] / 3600 * PRICE_PER_AGENT_HOUR, 3)
    return report


def _cell(s):
    return str(s).replace("|", "/").replace("\n", " ")


def metrics_row(report):
    f = report["findings"]
    return " | ".join(_cell(x) for x in [
        report["started_at"][:10], report["slug"], report["target_url"], report["outcome"],
        "%d confirmed, %d suspected, %d runtime errors" % (len(f["confirmed"]), len(f["suspected"]),
                                                           len(report["runtime_errors"])),
        "nova-act " + str(report["nova_act"]["model_id"]),
        "acts=%d steps=%d %.0fs ~$%.2f run=%s" % (report["acts_executed"], report["steps_executed"],
                                                 report["duration_s"], report["estimated_cost_usd"],
                                                 report["nova_act"]["workflow_run_id"] or "-"),
    ])


def render_markdown(report):
    na, f, d = report["nova_act"], report["findings"], report["device"]
    em = d.get("emulation") or {}
    lines = [
        "# QA report: " + report["slug"],
        "",
        "- Target URL: " + report["target_url"],
        "- Outcome: **" + str(report["outcome"]) + "**" + (" (" + report["outcome_reason"] + ")" if report["outcome_reason"] else ""),
        "- Player: Amazon Nova Act (AWS service, " + na["region"] + "), model `" + str(na["model_id"]) + "`, SDK "
        + str(na["sdk_version"]) + ", runner " + report["runner"],
        "- Nova Act workflow: definition `" + str(na["workflow_definition"]) + "`, run id `" + str(na["workflow_run_id"])
        + "`, session `" + str(na["session_id"]) + "`",
        "- Device: %s %dx%d @%sx, user agent iOS Safari; emulation applied: %s" % (
            d["name"], d["width"], d["height"], d["scale"],
            ", ".join(k + "=" + str(v) for k, v in em.items()) or "none (browser did not start)"),
        "- App commit: " + (report["app_commit"] or "n/a"),
        "- Acts executed: %d (budget %d, %d steps max each); steps executed: %d" % (
            report["acts_executed"], report["budget"]["max_acts"], report["budget"]["steps_per_act"],
            report["steps_executed"]),
        "- Duration: %.0f s wall (budget %d s); agent time %.0f s; estimated cost ~$%.2f at $%.2f/agent hour "
        "(the service returns no token counts)" % (report["duration_s"], report["budget"]["timeout_s"],
                                                   report["agent_seconds"], report["estimated_cost_usd"],
                                                   PRICE_PER_AGENT_HOUR),
        "- Final score (DOM): " + (str(report["final_score"]) if report["final_score"] is not None else "not read"),
        "- Confirmed findings: %d. Suspected findings: %d. Runtime errors: %d." % (
            len(f["confirmed"]), len(f["suspected"]), len(report["runtime_errors"])),
        "",
        "## Findings",
    ]
    if not f["confirmed"] and not f["suspected"]:
        lines.append("None observed.")
    for kind in ("confirmed", "suspected"):
        for x in f[kind]:
            lines.append("- [%s] %s (evidence: %s)" % (kind, x.get("finding"), x.get("evidence")))
    lines += ["", "## Runtime / console errors"]
    lines += ["- " + _cell(e)[:300] for e in report["runtime_errors"][:30]] or ["None captured."]
    lines += ["", "## Acts", "| # | status | steps | s | result | screenshot |", "|---|---|---|---|---|---|"]
    for a in report["acts"]:
        lines.append("| %d | %s | %s | %s | %s | %s |" % (
            a["n"], a["status"], a.get("steps"), a.get("seconds"), _cell(a.get("result") or a.get("error") or "")[:220],
            a.get("screenshot") or ""))
    if report["notes"]:
        lines += ["", "## Notes"] + ["- " + n for n in report["notes"]]
    lines += ["", "Files: " + ", ".join(k + "=" + v for k, v in sorted(report["files"].items())), ""]
    return "\n".join(lines)


def write_outputs(report, out_dir, metrics_file=None):
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report["files"].update({"qa_report": str(out / "qa-report.md"), "report_json": str(out / "report.json"),
                            "metrics_row": str(out / "metrics-row.md")})
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (out / "qa-report.md").write_text(render_markdown(report))
    row = metrics_row(report)
    (out / "metrics-row.md").write_text("| date | slug | target | outcome | findings | player | notes |\n"
                                        "|---|---|---|---|---|---|---|\n| " + row + " |\n")
    if metrics_file:
        mf = pathlib.Path(metrics_file)
        mf.parent.mkdir(parents=True, exist_ok=True)
        if not mf.exists():
            mf.write_text("# Pipeline run metrics\n| date | slug | target | outcome | findings | harness SHA | notes |\n"
                          "|---|---|---|---|---|---|---|\n")
        with mf.open("a") as fh:
            fh.write("| " + row + " |\n")
    return out / "qa-report.md"


EXIT = {"WIN": 0, "INCOMPLETE": 0, "SMOKE_OK": 0, "BLOCKED": 3, "SMOKE_FAIL": 3, "BUILD_FAILED": 4}


# ---------------------------------------------------------------- Nova Act driver (imports the SDK lazily)
def ensure_sdk():
    """Re-exec into the nova-act venv if this interpreter lacks the SDK. Returns only when importable."""
    try:
        import nova_act  # noqa: F401
        return
    except ImportError:
        pass
    cands = [os.environ.get("NOVA_QA_PYTHON")] + [os.path.join(v, "bin", "python") for v in (DEFAULT_VENV, IMAGE_VENV)]
    py = next((c for c in cands if c and os.path.exists(c)), cands[1])
    venv = os.path.dirname(os.path.dirname(os.path.abspath(py)))
    # Compare prefixes, not realpaths: a venv's bin/python is a symlink to the base interpreter.
    if os.path.exists(py) and os.path.abspath(sys.prefix) != venv and not os.environ.get("NOVA_QA_REEXEC"):
        os.environ["NOVA_QA_REEXEC"] = "1"
        os.execv(py, [py, os.path.abspath(__file__)] + sys.argv[1:])
    raise ImportError("nova_act not installed (expected a venv at %s or %s; see scripts/nova-qa/README.md)" % (DEFAULT_VENV, IMAGE_VENV))


def page_text(page):
    try:
        return page.evaluate("() => document.body ? document.body.innerText : ''") or ""
    except Exception:
        return ""


def read_score(text):
    m = re.search(r"score\D{0,12}(\d+)", text, re.I)
    return int(m.group(1)) if m else None


def apply_device(page, report):
    """iPhone 15 Pro via CDP on the SDK's page: metrics (393x852, DPR 3, mobile) + touch + UA. The SDK itself
    only exposes window size and user agent; its observations are resized to the CSS viewport, so DPR 3 keeps
    click coordinates consistent."""
    em = report["device"]["emulation"]
    cdp = page.context.new_cdp_session(page)
    for method, params, key in (
        ("Emulation.setDeviceMetricsOverride", {"width": DEVICE["width"], "height": DEVICE["height"],
                                                "deviceScaleFactor": DEVICE["scale"], "mobile": True}, "metrics_dpr3_mobile"),
        ("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}, "touch"),
        ("Emulation.setUserAgentOverride", {"userAgent": IOS_UA, "platform": "iPhone"}, "ios_user_agent"),
    ):
        try:
            cdp.send(method, params)
            em[key] = True
        except Exception as e:  # report, don't hide
            em[key] = "failed: " + str(e)[:120]
    try:
        em["viewport"] = page.evaluate("() => [innerWidth, innerHeight, devicePixelRatio, navigator.maxTouchPoints]")
    except Exception:
        pass
    return cdp


def act_record(n, prompt_kind, res=None, err=None, shot=None):
    rec = {"n": n, "kind": prompt_kind, "status": "SUCCEEDED" if err is None else type(err).__name__,
           "steps": None, "seconds": None, "act_id": None, "result": None, "screenshot": shot}
    md = getattr(res, "metadata", None) if res is not None else getattr(err, "metadata", None)
    if md is not None:
        rec["steps"] = getattr(md, "num_steps_executed", None)
        rec["act_id"] = getattr(md, "act_id", None)
        st, en = getattr(md, "start_time", None), getattr(md, "end_time", None)
        rec["seconds"] = round(getattr(md, "time_worked_s", None) or ((en - st) if st and en else 0), 1)
        rec["server_step_s"] = [round(x, 2) for x in (getattr(md, "step_server_times_s", None) or [])]
        rec["session_id"] = getattr(md, "session_id", None)
    if res is not None:
        rec["result"] = getattr(res, "parsed_response", None) or getattr(res, "response", None)
    if err is not None:
        rec["error"] = (str(err).splitlines() or [""])[0][:300]
    return rec


def play(args, target, out_dir, report, t0):
    ensure_sdk()
    import importlib.metadata as md
    from nova_act import NovaAct, Workflow

    report["nova_act"]["sdk_version"] = md.version("nova-act")
    os.environ.setdefault("NOVA_ACT_SKIP_PLAYWRIGHT_INSTALL", "1")  # browsers are preinstalled (~/.cache/ms-playwright)
    shots = pathlib.Path(out_dir) / "screens"
    shots.mkdir(parents=True, exist_ok=True)
    logs = pathlib.Path(out_dir) / "nova-act-logs"
    logs.mkdir(parents=True, exist_ok=True)
    report["files"]["screens"], report["files"]["nova_act_logs"] = str(shots), str(logs)
    errors = report["runtime_errors"]

    def remaining():
        return args.timeout - (time.time() - t0)

    with Workflow(model_id=args.model_id, boto_session_kwargs={"region_name": REGION},
                  workflow_definition_name=args.workflow_definition) as wf:
        report["nova_act"]["workflow_run_id"] = wf.workflow_run_id
        with NovaAct(starting_page=target, workflow=wf, headless=True, tty=False, chrome_channel="chromium",
                     screen_width=DEVICE["width"], screen_height=DEVICE["height"], ignore_screen_dims_check=True,
                     user_agent=IOS_UA, logs_directory=str(logs), go_to_url_timeout=60,
                     # the SDK pre-checks TLS on https:// even for an http:// target; loopback hosts have no TLS
                     skip_ssl_precheck=target.startswith("http://")) as nova:
            page = nova.page
            page.on("console", lambda m: m.type == "error" and errors.append("console: " + m.text))
            page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
            page.on("response", lambda r: r.status >= 400 and errors.append("http %d: %s" % (r.status, r.url)))
            _cdp = apply_device(page, report)  # keep the CDP session alive for the whole run
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            report["device"]["emulation"]["viewport_after_reload"] = page.evaluate(
                "() => [innerWidth, innerHeight, devicePixelRatio, navigator.maxTouchPoints, navigator.userAgent.includes('iPhone')]")
            vw = report["device"]["emulation"]["viewport_after_reload"][0]
            if not args.smoke and isinstance(vw, (int, float)) and vw > DEVICE["width"]:
                # Mobile Chrome widens the layout viewport (zooms out) when content overflows device-width.
                report["findings"]["confirmed"].append({
                    "finding": "layout is wider than the %d px iPhone viewport (innerWidth %s after load): the page "
                               "is zoomed out / scrolls horizontally" % (DEVICE["width"], vw),
                    "evidence": "report.json device.emulation.viewport_after_reload"})

            def snap(n):
                p = shots / ("act-%02d.png" % n)
                try:
                    page.screenshot(path=str(p))
                    return str(p.relative_to(out_dir))
                except Exception:
                    return None

            def run_act(n, kind, prompt, schema, steps):
                t_left = remaining()
                if t_left < 20:
                    return None
                try:
                    res = nova.act_get(prompt, schema=schema, max_steps=steps, timeout=int(min(t_left, 300)))
                    rec = act_record(n, kind, res=res, shot=snap(n))
                except Exception as e:  # ActError family: recorded honestly, run continues within budget
                    rec = act_record(n, kind, err=e, shot=snap(n))
                report["acts"].append(rec)
                if rec.get("session_id"):
                    report["nova_act"]["session_id"] = rec["session_id"]
                print("act %02d %-6s %-22s steps=%s %ss %s" % (n, kind, rec["status"], rec["steps"], rec["seconds"],
                                                               str(rec.get("result") or rec.get("error"))[:140]), flush=True)
                return rec

            if args.smoke:
                rec = run_act(1, "smoke", "Click the button labeled 'Press me' once, then report the heading text.",
                              {"type": "object", "properties": {"heading": {"type": "string"}}, "required": ["heading"]}, 5)
                ok = "Pressed" in page_text(page)
                report["outcome"] = "SMOKE_OK" if ok and rec and rec["status"] == "SUCCEEDED" else "SMOKE_FAIL"
                report["outcome_reason"] = "DOM heading after act: " + ("Pressed" if ok else "not Pressed")
                return

            # 1 orientation act, then one-move acts until win / budget.
            o = run_act(1, "orient", RULES + " Do not move anything. Look at the screen and report whether the game "
                        "board is loaded (source deck, draft pile, five foundation slots, five tableau columns), the "
                        "score, and a one-paragraph description of the face-up cards.", ORIENT_SCHEMA, 4)
            if o is None or o["status"] != "SUCCEEDED":
                report["outcome"], report["outcome_reason"] = "BLOCKED", "orientation act failed: " + str((o or {}).get("error") or "no time")
                return
            if not (o.get("result") if isinstance(o.get("result"), dict) else {}).get("loaded", False):
                report["findings"]["suspected"].append({"finding": "board not recognised as loaded at start",
                                                        "evidence": "act 1 " + str(o.get("result")) + ", " + str(o.get("screenshot"))})
            history, fails, last_score = [], 0, read_score(page_text(page))
            for n in range(2, args.max_acts + 1):
                recent = ("Previous moves (newest last): " + " | ".join(history[-3:]) + ". ") if history else ""
                prompt = (RULES + " " + recent + MOVE_ORDER + " Report: moved (true only if the board changed), "
                          "move (what you did, naming the cards), won (true only if the 'Game Over - You Win!' modal "
                          "is visible), anomaly (anything that contradicts the rules above, e.g. an illegal move "
                          "accepted, a legal move refused, a card that did not flip face-up, a wrong x/y counter or "
                          "score; empty string if none).")
                rec = run_act(n, "move", prompt, MOVE_SCHEMA, args.steps_per_act)
                if rec is None:
                    report["notes"].append("stopped before act %d: wall-clock budget used" % n)
                    break
                text = page_text(page)
                score = read_score(text)
                res = rec.get("result") if isinstance(rec.get("result"), dict) else {}
                if res:
                    history.append(str(res.get("move"))[:120])
                    if str(res.get("anomaly") or "").strip():
                        report["findings"]["suspected"].append({"finding": str(res["anomaly"])[:400],
                                                                "evidence": "act %d (%s), %s" % (n, rec.get("act_id"), rec.get("screenshot"))})
                if score is not None and last_score is not None and score > last_score and score % 100 != 0:
                    report["findings"]["confirmed"].append({"finding": "score rose by %d (not a multiple of 100)" % (score - last_score),
                                                            "evidence": "DOM text after act %d, %s" % (n, rec.get("screenshot"))})
                last_score = score if score is not None else last_score
                # Evidence for later review: visible text + aria labels (foundation slots, piles) after the act.
                try:
                    rec["dom_labels"] = page.evaluate(
                        "() => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).slice(0, 40)")
                except Exception:
                    pass
                rec["dom_score"] = score
                if re.search(r"you win", text, re.I):
                    report["outcome"], report["outcome_reason"] = "WIN", "'You Win' text in the DOM after act %d" % n
                    break
                if res.get("won"):
                    report["findings"]["suspected"].append({"finding": "agent reported a win modal but the DOM has no 'You Win' text",
                                                            "evidence": "act %d, %s" % (n, rec.get("screenshot"))})
                fails = 0 if rec["status"] == "SUCCEEDED" else fails + 1
                if fails >= 3:
                    report["notes"].append("stopped after 3 consecutive failed acts (last: %s)" % rec.get("error"))
                    break
            report["final_score"] = read_score(page_text(page))
            if report["outcome"] is None:
                report["outcome"] = "INCOMPLETE"
                report["outcome_reason"] = "no win within %d acts / %d s" % (args.max_acts, args.timeout)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="a running http(s) URL to play")
    src.add_argument("--dist", help="built static folder to host in-process on 127.0.0.1")
    src.add_argument("--smoke", action="store_true", help="one trivial act on a built-in test page")
    ap.add_argument("--slug", default="smoke")
    ap.add_argument("--out", help="output dir (default game-spec/<slug>/progress)")
    ap.add_argument("--metrics", help="append the metrics row to this results.md too")
    ap.add_argument("--max-acts", type=int, default=25)
    ap.add_argument("--steps-per-act", type=int, default=15)
    ap.add_argument("--timeout", type=int, default=900, help="wall-clock budget in seconds")
    ap.add_argument("--model-id", default=DEFAULT_MODEL)
    ap.add_argument("--workflow-definition", default=WORKFLOW_DEFINITION)
    ap.add_argument("--app-commit", default="")
    ap.add_argument("--build-exit", type=int, default=0,
                    help="exit code of the app build the caller ran; non-zero -> BUILD_FAILED without playing a stale dist")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", args.slug) or args.max_acts < 1 or args.steps_per_act < 1 \
            or not 60 <= args.timeout <= 3600 or (args.url and not re.match(r"https?://", args.url)):
        ap.error("bad --slug/--max-acts/--steps-per-act/--timeout(60..3600)/--url")
    out_dir = pathlib.Path(args.out or ("game-spec/%s/progress" % args.slug)).resolve()
    t0 = time.time()
    report = new_report(args, args.url or "(in-process)")

    def done(rc_override=None):
        finalize(report, t0)
        path = write_outputs(report, out_dir, args.metrics)
        print("%s  %s  acts=%d steps=%d %.0fs  report=%s" % (report["outcome"], report["outcome_reason"],
                                                            report["acts_executed"], report["steps_executed"],
                                                            report["duration_s"], path), flush=True)
        return rc_override if rc_override is not None else EXIT.get(report["outcome"], 3)

    if args.build_exit:
        report["outcome"], report["outcome_reason"] = "BUILD_FAILED", "app build exited %d; nothing played" % args.build_exit
        return done()
    if args.dist and not (pathlib.Path(args.dist) / "index.html").is_file():
        report["target_url"] = "file:" + str(pathlib.Path(args.dist).resolve())
        report["outcome"], report["outcome_reason"] = "BUILD_FAILED", "no index.html in --dist (build missing or failed)"
        return done()

    try:
        ensure_sdk()  # may re-exec into the venv; done before the host thread starts
    except ImportError as e:
        report["outcome"] = "SMOKE_FAIL" if args.smoke else "BLOCKED"
        report["outcome_reason"] = str(e)
        return done()

    # Hard stop: if the SDK hangs past the budget, write what we have and exit (the browser dies with the driver).
    def watchdog():
        time.sleep(args.timeout + 120)
        report["notes"].append("hard timeout: the process was stopped %d s after the budget" % 120)
        report["outcome"] = report["outcome"] or "INCOMPLETE"
        report["outcome_reason"] = (report["outcome_reason"] + "; " if report["outcome_reason"] else "") + "hard timeout"
        try:
            done()
        finally:
            os._exit(6)
    threading.Thread(target=watchdog, daemon=True).start()

    host = None
    try:
        target = args.url
        if not target:
            host = StaticHost(args.dist or ".", smoke_page=SMOKE_PAGE if args.smoke else None)
            target = host.__enter__()
            report["target_url"] = target + ("  (in-process host of %s)" % pathlib.Path(args.dist).resolve() if args.dist else "  (built-in smoke page)")
        play(args, target, out_dir, report, t0)
    except Exception as e:
        report["outcome"] = report["outcome"] or ("SMOKE_FAIL" if args.smoke else "BLOCKED")
        report["outcome_reason"] = type(e).__name__ + ": " + (str(e).splitlines() or [""])[0][:300]
        report["notes"].append("traceback tail: " + " / ".join(traceback.format_exc().strip().splitlines()[-4:])[:800])
    finally:
        if host is not None:
            host.close()
    return done()


if __name__ == "__main__":
    sys.exit(main())
