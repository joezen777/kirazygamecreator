#!/usr/bin/env python3
"""Nova Act QA player: plays a Category Solitaire build at iPhone 15 Pro size and writes an honest report.

  python3 scripts/nova-qa/run.py --dist app/dist --slug <slug> [--out DIR] [--max-acts 25] [--timeout 900]
  python3 scripts/nova-qa/run.py --url https://host/ --slug <slug> ...
  python3 scripts/nova-qa/run.py --smoke --out DIR            # one trivial act on a built-in test page

This file is the PLATFORM half: AWS account, browser, device emulation, in-process host, report writer. The GAME half
(rules, prompts, act schemas, evidence patterns, device, budgets, report format) is the categorysolitaire
`qa-harness-nova-act/` folder, read with --harness (default $NOVA_QA_HARNESS, else
~/workplace/qa-harness/qa-harness-nova-act: the origin/main clone kept by scripts/pipeline-setup.sh).

--dist hosts the built static folder INSIDE this process (http.server thread on 127.0.0.1, random port);
there is no separate server daemon. Auth: Amazon Nova Act AWS service (us-east-1 only) in the kirazygamecreator
(opensearchdev) account, through the default boto3 credential chain (the EC2 instance role inside the Crew
container) or --aws-profile opensearchdev off the instance; workflow definition `kirazy-qa-player` must exist
(create once: see scripts/nova-qa/README.md).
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
import subprocess
import sys
import threading
import time
import traceback

RUNNER_VERSION = "1.1.0"
SUPPORTED_HARNESS_FORMATS = (1,)  # qa-harness-nova-act/harness.json format_version values this runner reads
WORKFLOW_DEFINITION = "kirazy-qa-player"
DEFAULT_MODEL = "nova-act-latest"
REGION = "us-east-1"  # the only region with the Nova Act service (2026-12)
PRICE_PER_AGENT_HOUR = 4.75  # USD, aws.amazon.com/nova/pricing (agent hours = elapsed time while an agent works)
DEFAULT_VENV = os.path.expanduser("~/.venvs/nova-act")  # live install (persisted /home/kirocrew volume)
IMAGE_VENV = "/opt/nova-act"  # baked by local/Dockerfile (outside the volume, so the mount cannot hide it)
DEFAULT_HARNESS = os.path.expanduser("~/workplace/qa-harness/qa-harness-nova-act")
FORBIDDEN_PROFILES = ("categorysolitaire",)  # production-hosting account: never used for AI (kirazygamecreator AGENTS.md)

# Used only when no harness is loaded (--smoke, or a run that stops before playing): iPhone 15 Pro, iOS 17 Safari.
FALLBACK_DEVICE = {"name": "iPhone 15 Pro", "width": 393, "height": 852, "scale": 3, "mobile": True, "touch": True,
                   "max_touch_points": 5,
                   "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
                                 "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"}
FALLBACK_BUDGETS = {"max_acts": 25, "steps_per_act": 15, "orient_steps": 4, "timeout_s": 900, "act_timeout_s": 300,
                    "stop_after_failed_acts": 3}
FALLBACK_METRICS_COLUMNS = ["date", "slug", "target", "outcome", "findings", "player", "notes"]
SMOKE_SCHEMA = {"type": "object", "properties": {"heading": {"type": "string"}}, "required": ["heading"]}
SMOKE_PAGE = (b"<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
              b"<title>nova-qa smoke</title></head><body style='font:20px sans-serif;padding:24px'>"
              b"<h1 id='msg'>Waiting</h1><button style='font-size:24px;padding:16px' "
              b"onclick=\"document.getElementById('msg').textContent='Pressed'\">Press me</button></body></html>")


# ---------------------------------------------------------------- harness (categorysolitaire qa-harness-nova-act/)
class HarnessError(Exception):
    pass


PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
PROMPT_SLOTS = {"rules": set(), "orient": {"rules"}, "move": {"rules", "recent_moves"}}


def fill(template, **values):
    """Replace {{name}} placeholders; an unknown one is an error, never sent to the agent literally."""
    missing = [m for m in PLACEHOLDER.findall(template) if m not in values]
    if missing:
        raise HarnessError("unknown placeholder(s) %s" % sorted(set(missing)))
    return " ".join(PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), template).split())


def load_harness(path):
    """Read and validate a qa-harness-nova-act folder. Returns a dict; raises HarnessError with a precise reason."""
    root = pathlib.Path(path).expanduser().resolve()
    mf = root / "harness.json"
    if not mf.is_file():
        raise HarnessError("no harness.json in %s (clone categorysolitaire main and pass --harness "
                           "<clone>/qa-harness-nova-act)" % root)
    try:
        m = json.loads(mf.read_text())
    except ValueError as e:
        raise HarnessError("harness.json is not valid JSON: %s" % e)
    if m.get("variant") != "nova-act":
        raise HarnessError("harness.json variant is %r, expected 'nova-act'" % m.get("variant"))
    if m.get("format_version") not in SUPPORTED_HARNESS_FORMATS:
        raise HarnessError("harness format_version %r is not supported by runner %s (supports %s): update the runner"
                           % (m.get("format_version"), RUNNER_VERSION, list(SUPPORTED_HARNESS_FORMATS)))

    def rel(p):
        f = (root / str(p)).resolve()
        if root not in f.parents or not f.is_file():
            raise HarnessError("harness file %r is missing or outside the harness folder" % p)
        return f

    try:
        prompts = {k: " ".join(rel(m["prompts"][k]).read_text().split()) for k in PROMPT_SLOTS}
        schemas = {k: json.loads(rel(m["schemas"][k]).read_text()) for k in ("orient", "move")}
        device, budgets, evidence = dict(m["device"]), dict(FALLBACK_BUDGETS, **m["budgets"]), dict(m["evidence"])
        win_re, score_re = re.compile(evidence["win_text_regex"], re.I), re.compile(evidence["score_regex"], re.I)
        rel(m["report"]["schema"])
    except HarnessError:
        raise
    except (KeyError, TypeError, ValueError, re.error) as e:
        raise HarnessError("harness.json incomplete or invalid: %s: %s" % (type(e).__name__, e))
    for k, allowed in PROMPT_SLOTS.items():
        used = set(PLACEHOLDER.findall(prompts[k]))
        if used != allowed:
            raise HarnessError("prompt %r uses placeholders %s, expected %s" % (k, sorted(used), sorted(allowed)))
    for k, sc in schemas.items():
        if sc.get("type") != "object" or not set(sc.get("required", [])) <= set(sc.get("properties", {})):
            raise HarnessError("schema %r must be an object schema whose required fields are declared" % k)
    for k in ("width", "height", "scale", "user_agent"):
        if k not in device:
            raise HarnessError("harness device lacks %r" % k)
    if not all(isinstance(v, int) and v > 0 for v in budgets.values()):
        raise HarnessError("harness budgets must be positive integers")
    try:
        commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                                timeout=10).stdout.strip() or None
    except Exception:
        commit = None
    return {"path": str(root), "commit": commit, "harness_version": str(m.get("harness_version")),
            "format_version": m["format_version"], "device": device, "budgets": budgets, "evidence": evidence,
            "win_re": win_re, "score_re": score_re, "prompts": prompts, "schemas": schemas,
            "metrics_columns": list(m.get("report", {}).get("metrics_columns") or FALLBACK_METRICS_COLUMNS)}


def harness_info(h, path, error=None):
    if h is None:
        return {"variant": "nova-act", "format_version": None, "harness_version": None, "commit": None,
                "path": str(path), "error": error}
    return {"variant": "nova-act", "format_version": h["format_version"], "harness_version": h["harness_version"],
            "commit": h["commit"], "path": h["path"]}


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


def new_report(args, target, harness=None, harness_error=None):
    device = dict((harness or {}).get("device") or FALLBACK_DEVICE)
    return {
        "runner": "scripts/nova-qa/run.py " + RUNNER_VERSION,
        "harness": harness_info(harness, getattr(args, "harness", "") or "", harness_error),
        "slug": args.slug,
        "target_url": target,
        "outcome": None,
        "outcome_reason": "",
        "started_at": now_iso(),
        "ended_at": None,
        "duration_s": 0.0,
        "device": dict(device, emulation={}),
        "nova_act": {"region": REGION, "workflow_definition": args.workflow_definition, "model_id": args.model_id,
                     "aws_profile": getattr(args, "aws_profile", None) or "default chain (instance role)",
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


def harness_label(report):
    h = report.get("harness") or {}
    if not h.get("harness_version"):
        return "no harness"
    return "harness %s@%s" % (h["harness_version"], (h.get("commit") or "?")[:7])


def metrics_row(report):
    f = report["findings"]
    return " | ".join(_cell(x) for x in [
        report["started_at"][:10], report["slug"], report["target_url"], report["outcome"],
        "%d confirmed, %d suspected, %d runtime errors" % (len(f["confirmed"]), len(f["suspected"]),
                                                           len(report["runtime_errors"])),
        "nova-act " + str(report["nova_act"]["model_id"]) + ", " + harness_label(report),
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
        "- Harness: categorysolitaire qa-harness-nova-act, " + harness_label(report) + " ("
        + str((report.get("harness") or {}).get("path")) + ")",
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


def write_outputs(report, out_dir, metrics_file=None, columns=None):
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report["files"].update({"qa_report": str(out / "qa-report.md"), "report_json": str(out / "report.json"),
                            "metrics_row": str(out / "metrics-row.md")})
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (out / "qa-report.md").write_text(render_markdown(report))
    row = metrics_row(report)
    cols = columns or FALLBACK_METRICS_COLUMNS
    (out / "metrics-row.md").write_text("| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n| " + row + " |\n")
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


def read_score(text, score_re=re.compile(r"score\D{0,12}(\d+)", re.I)):
    m = score_re.search(text)
    return int(m.group(1)) if m else None


def apply_device(page, report, device):
    """iPhone 15 Pro via CDP on the SDK's page: metrics (393x852, DPR 3, mobile) + touch + UA. The SDK itself
    only exposes window size and user agent; its observations are resized to the CSS viewport, so DPR 3 keeps
    click coordinates consistent."""
    em = report["device"]["emulation"]
    cdp = page.context.new_cdp_session(page)
    for method, params, key in (
        ("Emulation.setDeviceMetricsOverride", {"width": device["width"], "height": device["height"],
                                                "deviceScaleFactor": device["scale"],
                                                "mobile": bool(device.get("mobile", True))}, "metrics_dpr3_mobile"),
        ("Emulation.setTouchEmulationEnabled", {"enabled": bool(device.get("touch", True)),
                                                "maxTouchPoints": int(device.get("max_touch_points", 5))}, "touch"),
        ("Emulation.setUserAgentOverride", {"userAgent": device["user_agent"], "platform": "iPhone"}, "ios_user_agent"),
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


def play(args, target, out_dir, report, t0, harness=None):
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
    h = harness
    device = (h or {}).get("device") or FALLBACK_DEVICE
    budgets = (h or {}).get("budgets") or FALLBACK_BUDGETS
    score_re = h["score_re"] if h else re.compile(r"score\D{0,12}(\d+)", re.I)
    boto = {"region_name": REGION}
    if args.aws_profile:
        boto["profile_name"] = args.aws_profile

    def remaining():
        return args.timeout - (time.time() - t0)

    with Workflow(model_id=args.model_id, boto_session_kwargs=boto,
                  workflow_definition_name=args.workflow_definition) as wf:
        report["nova_act"]["workflow_run_id"] = wf.workflow_run_id
        with NovaAct(starting_page=target, workflow=wf, headless=True, tty=False, chrome_channel="chromium",
                     screen_width=device["width"], screen_height=device["height"], ignore_screen_dims_check=True,
                     user_agent=device["user_agent"], logs_directory=str(logs), go_to_url_timeout=60,
                     # the SDK pre-checks TLS on https:// even for an http:// target; loopback hosts have no TLS
                     skip_ssl_precheck=target.startswith("http://")) as nova:
            page = nova.page
            page.on("console", lambda m: m.type == "error" and errors.append("console: " + m.text))
            page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
            page.on("response", lambda r: r.status >= 400 and errors.append("http %d: %s" % (r.status, r.url)))
            _cdp = apply_device(page, report, device)  # keep the CDP session alive for the whole run
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            report["device"]["emulation"]["viewport_after_reload"] = page.evaluate(
                "() => [innerWidth, innerHeight, devicePixelRatio, navigator.maxTouchPoints, navigator.userAgent.includes('iPhone')]")
            vw = report["device"]["emulation"]["viewport_after_reload"][0]
            if not args.smoke and isinstance(vw, (int, float)) and vw > device["width"]:
                # Mobile Chrome widens the layout viewport (zooms out) when content overflows device-width.
                report["findings"]["confirmed"].append({
                    "finding": "layout is wider than the %d px iPhone viewport (innerWidth %s after load): the page "
                               "is zoomed out / scrolls horizontally" % (device["width"], vw),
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
                    res = nova.act_get(prompt, schema=schema, max_steps=steps,
                                       timeout=int(min(t_left, budgets["act_timeout_s"])))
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
                              SMOKE_SCHEMA, 5)
                ok = "Pressed" in page_text(page)
                report["outcome"] = "SMOKE_OK" if ok and rec and rec["status"] == "SUCCEEDED" else "SMOKE_FAIL"
                report["outcome_reason"] = "DOM heading after act: " + ("Pressed" if ok else "not Pressed")
                return

            # 1 orientation act, then one-move acts until win / budget.
            # Everything game-specific below comes from the harness (categorysolitaire qa-harness-nova-act/).
            P, ev = h["prompts"], h["evidence"]
            o = run_act(1, "orient", fill(P["orient"], rules=P["rules"]), h["schemas"]["orient"], budgets["orient_steps"])
            if o is None or o["status"] != "SUCCEEDED":
                report["outcome"], report["outcome_reason"] = "BLOCKED", "orientation act failed: " + str((o or {}).get("error") or "no time")
                return
            if not (o.get("result") if isinstance(o.get("result"), dict) else {}).get("loaded", False):
                report["findings"]["suspected"].append({"finding": "board not recognised as loaded at start",
                                                        "evidence": "act 1 " + str(o.get("result")) + ", " + str(o.get("screenshot"))})
            history, fails, last_score = [], 0, read_score(page_text(page), score_re)
            for n in range(2, args.max_acts + 1):
                k = int(ev.get("recent_moves", 3))
                recent = ("Previous moves (newest last): " + " | ".join(history[-k:]) + ".") if history and k else ""
                prompt = fill(P["move"], rules=P["rules"], recent_moves=recent)
                rec = run_act(n, "move", prompt, h["schemas"]["move"], args.steps_per_act)
                if rec is None:
                    report["notes"].append("stopped before act %d: wall-clock budget used" % n)
                    break
                text = page_text(page)
                score = read_score(text, score_re)
                res = rec.get("result") if isinstance(rec.get("result"), dict) else {}
                if res:
                    history.append(str(res.get("move"))[:120])
                    if str(res.get("anomaly") or "").strip():
                        report["findings"]["suspected"].append({"finding": str(res["anomaly"])[:400],
                                                                "evidence": "act %d (%s), %s" % (n, rec.get("act_id"), rec.get("screenshot"))})
                pts = int(ev.get("category_points", 100))
                if score is not None and last_score is not None and score > last_score and (score - last_score) % pts != 0:
                    report["findings"]["confirmed"].append({"finding": "score rose by %d (not a multiple of %d)" % (score - last_score, pts),
                                                            "evidence": "DOM text after act %d, %s" % (n, rec.get("screenshot"))})
                last_score = score if score is not None else last_score
                # Evidence for later review: visible text + aria labels (foundation slots, piles) after the act.
                try:
                    rec["dom_labels"] = page.evaluate(
                        "(n) => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).slice(0, n)",
                        int(ev.get("dom_labels_max", 40)))
                except Exception:
                    pass
                rec["dom_score"] = score
                if h["win_re"].search(text):
                    report["outcome"], report["outcome_reason"] = "WIN", "'You Win' text in the DOM after act %d" % n
                    break
                if res.get("won"):
                    report["findings"]["suspected"].append({"finding": "agent reported a win modal but the DOM has no 'You Win' text",
                                                            "evidence": "act %d, %s" % (n, rec.get("screenshot"))})
                fails = 0 if rec["status"] == "SUCCEEDED" else fails + 1
                if fails >= budgets["stop_after_failed_acts"]:
                    report["notes"].append("stopped after %d consecutive failed acts (last: %s)"
                                           % (fails, rec.get("error")))
                    break
            report["final_score"] = read_score(page_text(page), score_re)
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
    ap.add_argument("--harness", default=os.environ.get("NOVA_QA_HARNESS") or DEFAULT_HARNESS,
                    help="categorysolitaire qa-harness-nova-act folder (default $NOVA_QA_HARNESS or %(default)s)")
    ap.add_argument("--aws-profile", default=os.environ.get("NOVA_QA_AWS_PROFILE") or None,
                    help="AWS profile for Nova Act (opensearchdev off the instance; default: boto3 chain = instance role)")
    ap.add_argument("--max-acts", type=int, help="default: harness budgets.max_acts")
    ap.add_argument("--steps-per-act", type=int, help="default: harness budgets.steps_per_act")
    ap.add_argument("--timeout", type=int, help="wall-clock budget in seconds (default: harness budgets.timeout_s)")
    ap.add_argument("--model-id", default=DEFAULT_MODEL)
    ap.add_argument("--workflow-definition", default=WORKFLOW_DEFINITION)
    ap.add_argument("--app-commit", default="")
    ap.add_argument("--build-exit", type=int, default=0,
                    help="exit code of the app build the caller ran; non-zero -> BUILD_FAILED without playing a stale dist")
    args = ap.parse_args(argv)
    if args.aws_profile in FORBIDDEN_PROFILES:
        ap.error("--aws-profile %s is the production-hosting account; Nova Act runs only in the kirazygamecreator "
                 "(opensearchdev) account" % args.aws_profile)
    harness, harness_error = None, None
    if not args.smoke:
        try:
            harness = load_harness(args.harness)
        except HarnessError as e:
            harness_error = str(e)
    budgets = (harness or {}).get("budgets") or FALLBACK_BUDGETS
    args.max_acts = args.max_acts if args.max_acts is not None else budgets["max_acts"]
    args.steps_per_act = args.steps_per_act if args.steps_per_act is not None else budgets["steps_per_act"]
    args.timeout = args.timeout if args.timeout is not None else budgets["timeout_s"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", args.slug) or args.max_acts < 1 or args.steps_per_act < 1 \
            or not 60 <= args.timeout <= 3600 or (args.url and not re.match(r"https?://", args.url)):
        ap.error("bad --slug/--max-acts/--steps-per-act/--timeout(60..3600)/--url")
    out_dir = pathlib.Path(args.out or ("game-spec/%s/progress" % args.slug)).resolve()
    t0 = time.time()
    report = new_report(args, args.url or "(in-process)", harness, harness_error)

    def done(rc_override=None):
        finalize(report, t0)
        path = write_outputs(report, out_dir, args.metrics, (harness or {}).get("metrics_columns"))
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
    if harness_error:  # after the build checks: a broken app build is reported as such even without a harness
        report["outcome"], report["outcome_reason"] = "BLOCKED", "harness: " + harness_error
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
        play(args, target, out_dir, report, t0, harness)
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
