#!/usr/bin/env python3
"""No-cost checks for scripts/nova-qa/run.py (no AWS call, no browser): python3 scripts/nova-qa/test_run.py
- module import stays stdlib-only (nova_act is not imported)
- in-process static host: 127.0.0.1 only, serves index.html, assets, SPA fallback, 404 for missing files, stops
- report writer: qa-report.md / report.json / metrics row fields, metrics file append
- BUILD_FAILED path end to end through main() (missing index.html), usage errors
- harness loader (categorysolitaire qa-harness-nova-act/): fixture harness, every refusal path, prompt filling,
  budgets defaulting from the harness, missing harness -> BLOCKED before any AWS call, categorysolitaire profile refused
- the real harness too when $NOVA_QA_HARNESS (or ~/workplace/qa-harness/qa-harness-nova-act) exists
"""
import importlib.util
import json
import os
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


def write_harness(root, **over):
    """A minimal valid qa-harness-nova-act folder; `over` replaces manifest keys or file contents (key 'files')."""
    files = {
        "prompts/rules.txt": "Toy rules:\n  tap   to move.",
        "prompts/orient.txt": "{{rules}}\nLook only.",
        "prompts/move.txt": "{{rules}} {{recent_moves}} Make one move. Report moved, move, won, anomaly.",
        "schemas/orient.schema.json": json.dumps({"type": "object", "properties": {"loaded": {}, "board": {}},
                                                  "required": ["loaded", "board"]}),
        "schemas/move.schema.json": json.dumps({"type": "object", "properties": {"moved": {}, "move": {}, "won": {},
                                                "anomaly": {}}, "required": ["moved", "move", "won", "anomaly"]}),
        "report/report.schema.json": "{}",
    }
    files.update(over.pop("files", {}))
    manifest = {
        "variant": "nova-act", "format_version": 1, "harness_version": "9.9.9",
        "device": {"name": "Toy Phone", "width": 400, "height": 800, "scale": 2, "user_agent": "toy iPhone"},
        "budgets": {"max_acts": 7, "steps_per_act": 6, "orient_steps": 2, "timeout_s": 120, "act_timeout_s": 60,
                    "stop_after_failed_acts": 2},
        "prompts": {"rules": "prompts/rules.txt", "orient": "prompts/orient.txt", "move": "prompts/move.txt"},
        "schemas": {"orient": "schemas/orient.schema.json", "move": "schemas/move.schema.json"},
        "evidence": {"win_text_regex": "you win", "score_regex": r"score\D{0,12}(\d+)", "category_points": 100,
                     "recent_moves": 3, "dom_labels_max": 40},
        "report": {"schema": "report/report.schema.json", "metrics_columns": ["date", "slug", "target", "outcome",
                                                                             "findings", "player", "notes"]},
    }
    manifest.update(over)
    for rel, text in files.items():
        if text is None:
            continue
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    root.mkdir(parents=True, exist_ok=True)
    (root / "harness.json").write_text(json.dumps(manifest))
    return root


def harness_checks(mod, td):
    h = mod.load_harness(write_harness(td / "h-ok"))
    check(h["harness_version"] == "9.9.9" and h["device"]["width"] == 400 and h["budgets"]["max_acts"] == 7,
          "fixture harness loads (version, device, budgets)")
    check(h["prompts"]["rules"] == "Toy rules: tap to move.", "prompt whitespace collapsed")
    check(mod.fill(h["prompts"]["orient"], rules=h["prompts"]["rules"]) == "Toy rules: tap to move. Look only.",
          "orient prompt filled")
    check(mod.fill(h["prompts"]["move"], rules="R", recent_moves="") == "R Make one move. Report moved, move, won, anomaly.",
          "empty recent_moves leaves no double space")
    try:
        mod.fill("{{rules}} {{oops}}", rules="R")
        unknown = False
    except mod.HarnessError:
        unknown = True
    check(unknown, "unknown placeholder -> HarnessError")

    bad = {
        "missing folder": None,
        "variant": {"variant": "playwright"},
        "format_version": {"format_version": 2},
        "missing prompt file": {"files": {"prompts/move.txt": None}},
        "escaping path": {"prompts": {"rules": "../../etc/passwd", "orient": "prompts/orient.txt", "move": "prompts/move.txt"}},
        "move lacks recent_moves": {"files": {"prompts/move.txt": "{{rules}} move"}},
        "rules has placeholder": {"files": {"prompts/rules.txt": "{{rules}}"}},
        "schema required undeclared": {"files": {"schemas/move.schema.json": json.dumps(
            {"type": "object", "properties": {}, "required": ["moved"]})}},
        "bad regex": {"evidence": {"win_text_regex": "(", "score_regex": "x"}},
        "zero budget": {"budgets": {"max_acts": 0}},
    }
    for i, (what, over) in enumerate(bad.items()):
        path = td / ("h-bad-%d" % i)
        if over is not None:
            write_harness(path, **over)
        try:
            mod.load_harness(path)
            refused = False
        except mod.HarnessError:
            refused = True
        check(refused, "harness refused: " + what)

    # Budgets default from the harness; the report carries the harness block and the metrics row its label.
    d = td / "dist2"
    d.mkdir()
    rc = mod.main(["--dist", str(td / "nodist2"), "--slug", "toy-app", "--harness", str(td / "h-ok"),
                   "--out", str(td / "hb")])
    js = json.loads((td / "hb" / "report.json").read_text())
    check(rc == 4 and js["budget"] == {"max_acts": 7, "steps_per_act": 6, "timeout_s": 120},
          "budgets default from the harness")
    check(js["harness"]["harness_version"] == "9.9.9" and js["harness"]["variant"] == "nova-act"
          and js["device"]["name"] == "Toy Phone", "report.json records harness + harness device")
    check("harness 9.9.9@" in (td / "hb" / "metrics-row.md").read_text(), "metrics row names the harness version")
    rc = mod.main(["--dist", str(td / "nodist2"), "--slug", "toy-app", "--harness", str(td / "h-ok"),
                   "--max-acts", "3", "--out", str(td / "hb2")])
    check(json.loads((td / "hb2" / "report.json").read_text())["budget"]["max_acts"] == 3, "--max-acts overrides the harness")

    # Missing harness: BLOCKED (exit 3) before the SDK or AWS is touched.
    rc = mod.main(["--url", "https://example.com/", "--slug", "toy-app", "--harness", str(td / "nowhere"),
                   "--out", str(td / "hm")])
    hm = json.loads((td / "hm" / "report.json").read_text())
    check(rc == 3 and hm["outcome"] == "BLOCKED" and hm["outcome_reason"].startswith("harness: no harness.json")
          and hm["acts_executed"] == 0 and hm["harness"]["error"], "missing harness -> BLOCKED, exit 3, no acts")
    check("nova_act" not in sys.modules, "missing harness stops before the SDK import")

    try:
        mod.main(["--url", "https://example.com/", "--slug", "toy-app", "--aws-profile", "categorysolitaire"])
        refused = False
    except SystemExit as e:
        refused = e.code == 2
    check(refused, "--aws-profile categorysolitaire refused (usage exit 2)")

    real = os.environ.get("NOVA_QA_HARNESS") or mod.DEFAULT_HARNESS
    if (pathlib.Path(real) / "harness.json").is_file():
        rh = mod.load_harness(real)
        move = mod.fill(rh["prompts"]["move"], rules=rh["prompts"]["rules"], recent_moves="Previous moves: x.")
        check(rh["device"]["width"] == 393 and "Previous moves: x." in move and "{{" not in move
              and all(f in move for f in rh["schemas"]["move"]["required"]),
              "real harness %s@%s loads and fills" % (rh["harness_version"], (rh["commit"] or "?")[:7]))
    else:
        print("skip real harness check (no %s)" % real)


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
        harness_checks(mod, pathlib.Path(td))
    check("nova_act" not in sys.modules, "still no nova_act import after the no-cost paths")
    print("\n" + ("FAILED: %d" % len(FAIL) if FAIL else "all passed"))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
