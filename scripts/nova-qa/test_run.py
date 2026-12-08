#!/usr/bin/env python3
"""No-cost checks for scripts/nova-qa/run.py (no AWS call, no browser): python3 scripts/nova-qa/test_run.py
- module import stays stdlib-only (nova_act is not imported)
- in-process static host: 127.0.0.1 only, serves index.html, assets, SPA fallback, 404 for missing files, stops
- report writer: qa-report.md / report.json / metrics row fields, metrics file append
- BUILD_FAILED path end to end through main() (missing index.html), usage errors
"""
import importlib.util
import json
import pathlib
import sys
import tempfile
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
FAIL = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def load():
    spec = importlib.util.spec_from_file_location("nova_qa_run", HERE / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, ""


def main():
    mod = load()
    check("nova_act" not in sys.modules, "importing run.py does not import nova_act")

    with tempfile.TemporaryDirectory() as td:
        d = pathlib.Path(td) / "dist"
        (d / "assets").mkdir(parents=True)
        (d / "index.html").write_text("<html><body>Category Solitaire</body></html>")
        (d / "assets" / "app.js").write_text("console.log(1)")
        host = mod.StaticHost(d)
        url = host.__enter__()
        check(url.startswith("http://127.0.0.1:"), "host binds 127.0.0.1 (" + url + ")")
        check(host.httpd.server_address[0] == "127.0.0.1", "server socket is loopback only")
        check(get(url) == (200, "<html><body>Category Solitaire</body></html>"), "GET / -> index.html")
        check(get(url + "assets/app.js")[0] == 200, "GET asset -> 200")
        check("Category Solitaire" in get(url + "some/route")[1], "SPA route falls back to index.html")
        check(get(url + "missing.js")[0] == 404, "missing file with extension -> 404")
        host.close()
        try:
            urllib.request.urlopen(url, timeout=2)
            stopped = False
        except Exception:
            stopped = True
        check(stopped, "host stops on close()")

        smoke = mod.StaticHost(".", smoke_page=mod.SMOKE_PAGE)
        surl = smoke.__enter__()
        check("Press me" in get(surl)[1], "smoke page served")
        smoke.close()

        # Report writer.
        args = mod.argparse.Namespace(slug="toy-app", max_acts=3, steps_per_act=5, timeout=120,
                                      workflow_definition="kirazy-qa-player", model_id="nova-act-latest", app_commit="abc1234")
        rep = mod.new_report(args, "http://127.0.0.1:1234/")
        rep["outcome"], rep["outcome_reason"] = "INCOMPLETE", "no win within 3 acts / 120 s"
        rep["nova_act"]["workflow_run_id"] = "abcdef01-abcd-4bcd-8bcd-abcdefabcdef"
        rep["acts"] = [{"n": 1, "kind": "orient", "status": "SUCCEEDED", "steps": 2, "seconds": 10.0, "result": {"loaded": True}},
                       {"n": 2, "kind": "move", "status": "ActExceededMaxStepsError", "steps": 5, "seconds": 26.0,
                        "error": "max steps | exceeded", "screenshot": "screens/act-02.png"}]
        rep["findings"]["suspected"].append({"finding": "card did not flip", "evidence": "act 2"})
        rep["runtime_errors"].append("console: boom")
        mod.finalize(rep, mod.time.time() - 42)
        out = pathlib.Path(td) / "out"
        metrics = pathlib.Path(td) / "metrics" / "results.md"
        mod.write_outputs(rep, out, metrics)
        md = (out / "qa-report.md").read_text()
        js = json.loads((out / "report.json").read_text())
        for field in ("Target URL: http://127.0.0.1:1234/", "Outcome: **INCOMPLETE**", "run id `abcdef01-",
                      "model `nova-act-latest`", "Acts executed: 2", "steps executed: 7", "Duration:",
                      "Suspected findings: 1", "Runtime errors: 1", "iPhone 15 Pro 393x852 @3x", "card did not flip",
                      "console: boom", "App commit: abc1234"):
            check(field in md, "qa-report.md has " + repr(field))
        check(js["acts_executed"] == 2 and js["steps_executed"] == 7 and js["agent_seconds"] == 36.0, "report.json totals")
        check(abs(js["estimated_cost_usd"] - round(36 / 3600 * 4.75, 3)) < 1e-9, "cost estimate = agent s x $4.75/h")
        rows = metrics.read_text().splitlines()
        check(rows[0].startswith("# Pipeline run metrics") and rows[-1].count(" | ") == 6 and "INCOMPLETE" in rows[-1],
              "metrics file created with header + one 7-column row")
        check("max steps / exceeded" in md, "pipe characters escaped in tables")

        # BUILD_FAILED through main().
        rc = mod.main(["--dist", str(pathlib.Path(td) / "nodist"), "--slug", "toy-app", "--out", str(pathlib.Path(td) / "bf")])
        bf = json.loads((pathlib.Path(td) / "bf" / "report.json").read_text())
        check(rc == 4 and bf["outcome"] == "BUILD_FAILED" and bf["acts_executed"] == 0, "missing dist -> BUILD_FAILED, exit 4, no acts")
        rc2 = mod.main(["--dist", str(d), "--slug", "toy-app", "--build-exit", "2", "--out", str(pathlib.Path(td) / "bf2")])
        bf2 = json.loads((pathlib.Path(td) / "bf2" / "report.json").read_text())
        check(rc2 == 4 and bf2["outcome"] == "BUILD_FAILED" and "exited 2" in bf2["outcome_reason"],
              "--build-exit 2 -> BUILD_FAILED even with an old dist present")
        try:
            mod.main(["--url", "ftp://x", "--slug", "Bad Slug"])
            usage = False
        except SystemExit as e:
            usage = e.code == 2
        check(usage, "bad args -> usage exit 2")
    check("nova_act" not in sys.modules, "still no nova_act import after the no-cost paths")
    print("\n" + ("FAILED: %d" % len(FAIL) if FAIL else "all passed"))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
