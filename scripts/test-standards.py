#!/usr/bin/env python3
"""No-credit checks for the Crew repo standards (run: python3 scripts/test-standards.py).
1. .kiro/standards/repo-standards.md is in sync with every role prompt and the workflow's STANDARDS.
2. Every role loads the target repo's AGENTS.md (`file://AGENTS.md`).
3. A fake ctx drives pdlc-pipeline.py `build` end to end (no agents run) and checks every branch name,
   merge command and scripted commit subject it generates, plus the guards (main/master, bad type).
4. Every subject parses with the categorysolitaire rules: `<tokens>_<description>` (digits or
   `unknown`), optional ` [kind:...]`, optional ` [skip ci]`. If CS_COMMIT_TOKENS points at
   categorysolitaire's scripts/lib/commit-tokens.mjs, the same subjects are also fed to that parser.
"""
import asyncio
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAIL = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


# Spec from categorysolitaire AGENTS.md (## Commits). Merge commits keep git's default subject.
SUBJECT = re.compile(r"^(?P<tokens>\d+|unknown)_(?P<desc>[a-z0-9]+(?:_[a-z0-9]+)*)(?: \[kind:[a-z0-9-]+\])?(?: \[skip ci\])?$")
MERGE = re.compile(r"^Merge branch '(feature|hotfix)/[A-Za-z0-9._-]+/[a-z0-9-]+(-impl|-qa)?'( into [A-Za-z0-9._/-]+)?$")


def load_workflow():
    spec = importlib.util.spec_from_file_location("pdlc", ROOT / ".kiro/workflows/pdlc-pipeline.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeCtx:
    """Records each agent prompt; answers like a successful run."""

    def __init__(self, args, branch="toy.app", play_outcome="INCOMPLETE", play_status="DONE"):
        self.args, self.now, self.prompts, self.branch = args, "2026-01-01T00:00:00Z", [], branch
        self.play_outcome, self.play_status = play_outcome, play_status

    def phase(self, _t):
        pass

    def log(self, _m):
        pass

    async def parallel(self, thunks):
        return [await t() for t in thunks]

    async def agent(self, prompt, **kw):
        label = kw.get("label")
        self.prompts.append((label, prompt))
        if label == "preflight":
            return {"repo_ok": True, "git_branch": self.branch,
                    "specs": [{"path": "game-spec/footer-dryrun/TASK.md", "g1_approved": True, "has_design": True}]}
        if label in ("integrate",) or label.startswith("fix") or label == "review-fix":
            return {"status": "PASS"}
        if label == "qa-player":
            if self.play_status is None:
                return None  # the step produced no structured reply at all
            if self.play_status == "BLOCKED":
                return {"status": "BLOCKED", "summary": "run.py exited -1 with no output (refused or never ran)"}
            return {"status": "DONE", "outcome": self.play_outcome, "confirmed_findings": 0, "runtime_errors": 0,
                    "summary": "played"}
        if label == "review":
            return {"verdict": "APPROVE", "tokens": 9000}
        tokens = {"architect": 14000, "visual-designer": 8000, "po:g1": 3000}.get(label)
        return {"status": "DONE", "summary": "Merge branch 'x'", "tokens": tokens}


def run(mod, args, branch="toy.app", play_outcome="INCOMPLETE", play_status="DONE"):
    ctx = FakeCtx(args, branch, play_outcome, play_status)
    result = asyncio.run(mod.workflow(ctx))
    return ctx, result


def main():
    # 1 + 2: standards in sync, AGENTS.md loaded.
    r = subprocess.run([sys.executable, str(ROOT / "scripts/sync-standards.py"), "--check"], capture_output=True, text=True)
    check(r.returncode == 0, "standards block in sync (" + (r.stdout + r.stderr).strip() + ")")
    for p in sorted((ROOT / ".kiro/agents").glob("*.json")):
        s = json.loads(p.read_text())
        check("file://AGENTS.md" in s.get("resources", []), p.name + " loads file://AGENTS.md")
        check("## Repo standards" in s["prompt"] and "- Your role:" in s["prompt"], p.name + " has the Repo standards section")
        check("A: " not in s["prompt"] and "[crew:" not in s["prompt"], p.name + " has no old `A: ... [crew:...]` commit format")

    mod = load_workflow()
    check(mod.CONTRACT.startswith(mod.STANDARDS), "CONTRACT starts with STANDARDS")

    # 3: helpers.
    work, impl, qa = mod.work_branches("feature", "claude.vibe", "add-hint")
    check((work, impl, qa) == ("feature/claude.vibe/add-hint", "feature/claude.vibe/add-hint-impl",
                               "feature/claude.vibe/add-hint-qa"), "branch names " + str((work, impl, qa)))
    names = [work, impl, qa]
    check(not any(a != b and b.startswith(a + "/") for a in names for b in names), "no D/F ref collisions")
    check(mod.app_branch_of("feature/claude.vibe/x") == "claude.vibe" and mod.app_branch_of("hotfix/a.b/y") == "a.b"
          and mod.app_branch_of("kirocrew.auto.spec") == "kirocrew.auto.spec", "app_branch_of")
    check(not mod.valid_ref("main/x") and not mod.valid_ref("-x") and not mod.valid_ref("a..b")
          and mod.valid_ref("kirocrew.auto.spec"), "valid_ref")
    samples = [mod.commit_subject(12000, "add hint button"), mod.commit_subject(None, "footer-dryrun spec and design", kind="docs"),
               mod.commit_subject(0, "x"), mod.commit_subject(450, "Fix: draw count!", kind="fix", skip_ci=True)]
    check(samples == ["12000_add_hint_button", "unknown_footer_dryrun_spec_and_design [kind:docs]", "unknown_x",
                      "450_fix_draw_count [kind:fix] [skip ci]"], "commit_subject " + str(samples))
    check(mod.token_sum([{"tokens": 3}, {"tokens": 4}]) == 7 and mod.token_sum([{"tokens": 3}, None]) is None, "token_sum")

    # 3: fake build run.
    ctx, res = run(mod, {"input": "build footer-dryrun repo=/r branch=toy.app play=skip"})
    labels = [l for l, _ in ctx.prompts]
    check(res.get("status") == "MERGED_LOCALLY" and res.get("work_branch") == "feature/toy.app/footer-dryrun",
          "fake build -> MERGED_LOCALLY on feature/toy.app/footer-dryrun")
    check(labels == ["preflight", "architect", "visual-designer", "prepare", "coder", "unit-tests", "integrate", "review", "merge"],
          "step order " + str(labels))
    text = dict(ctx.prompts)
    subjects = re.findall(r"commit -qm '([^']*)'", text["prepare"] + text["merge"])
    check(subjects == ["22000_footer_dryrun_spec_and_design [kind:docs]", "9000_footer_dryrun_review_notes [kind:docs]"],
          "scripted commit subjects " + str(subjects))
    check("git checkout -b feature/toy.app/footer-dryrun toy.app" in text["prepare"], "work branch cut from the app branch")
    check("-B feature/toy.app/footer-dryrun-impl " in text["prepare"] and "-B feature/toy.app/footer-dryrun-qa " in text["prepare"],
          "writer worktrees on -impl / -qa")
    check("git show origin/main:scripts/hooks/commit-msg" in text["prepare"] and "--git-common-dir" in text["prepare"], "prepare installs the commit-msg hook from origin/main into the shared hooks dir (app branches have no scripts/)")
    check(text["integrate"].count("merge --no-ff --no-edit") == 2, "integrate: two --no-ff merges")
    check("git checkout toy.app\n" in text["merge"] and "merge --no-ff --no-edit feature/toy.app/footer-dryrun\n" in text["merge"],
          "final --no-ff merge into the app branch")
    allp = "\n".join(p for _, p in ctx.prompts)
    check(not re.search(r"git (push|tag)\b|merge[^\n]* main\b|checkout main\b", allp.replace(mod.STANDARDS, "")),
          "no push/tag/main merge in any step")
    ctx2, _ = run(mod, {"input": "build footer-dryrun repo=/r from=build play=skip type=hotfix"}, branch="feature/toy.app/old")
    check([l for l, _ in ctx2.prompts][1] == "prepare" and "hotfix/toy.app/footer-dryrun" in dict(ctx2.prompts)["prepare"]
          and "commit -qm 'unknown_footer_dryrun_spec_and_design [kind:docs]'" in dict(ctx2.prompts)["prepare"],
          "from=build + type=hotfix + app derived from current feature branch")
    for b in ("main", "master"):
        c, r2 = run(mod, {"input": "build footer-dryrun repo=/r"}, branch=b)
        check(r2.get("status") == "USAGE" and len(c.prompts) == 1, "guard: repo on " + b + " -> USAGE after preflight only")
    _, r3 = run(mod, {"input": "build footer-dryrun repo=/r branch=main"})
    check(r3.get("status") == "USAGE", "guard: branch=main -> USAGE")
    _, r4 = run(mod, {"input": "build footer-dryrun type=wip"})
    check(r4.get("status") == "USAGE", "guard: type=wip -> USAGE")

    # 3b: Nova Act QA player stage: AFTER the merge, on the merged app branch, report-only.
    out5 = "/home/kirocrew/workplace/nova-qa-runs/footer-dryrun"
    ctx5, r5 = run(mod, {"input": "build footer-dryrun repo=/r branch=toy.app"})
    labels5 = [l for l, _ in ctx5.prompts]
    qa = dict(ctx5.prompts).get("qa-player", "")
    check(r5.get("status") == "MERGED_LOCALLY" and labels5[-2:] == ["merge", "qa-player"]
          and r5.get("play", {}).get("outcome") == "INCOMPLETE" and r5.get("play", {}).get("status") == "DONE",
          "build merges first, then runs qa-player on the merged branch; INCOMPLETE is reported")
    check("python3 /workspace/repo/scripts/nova-qa/run.py --dist app/dist --slug footer-dryrun" in qa
          and "--max-acts 25 --timeout 900" in qa and "--build-exit <rc>" in qa
          and "--out " + out5 + " " in qa and "--metrics " + out5 + "/results.md" in qa,
          "post-merge play runs the Nova Act runner on app/dist, writing only outside the repo")
    check("Commit nothing" in qa and "git add" not in qa and "Copy it to" not in qa,
          "post-merge play commits nothing and copies nothing into the repo")
    check(not re.search(r"vite preview|npm run dev|http\.server|qa-harness|curl ", qa.replace("never start a preview/dev server", "")),
          "play step starts no server and uses no old harness")
    _, r6 = run(mod, {"input": "build footer-dryrun repo=/r branch=toy.app"}, play_outcome="BUILD_FAILED")
    check(r6.get("status") == "MERGED_LOCALLY" and "revert -m 1" in r6.get("play", {}).get("note", ""),
          "BUILD_FAILED after the merge is reported with an undo command, not a stall")
    for status, what in (("BLOCKED", "refused (exit -1)"), (None, "no reply")):
        _, rb = run(mod, {"input": "build footer-dryrun repo=/r branch=toy.app"}, play_status=status)
        pb = rb.get("play", {})
        check(rb.get("status") == "MERGED_LOCALLY" and pb.get("status") == "BLOCKED"
              and "run.py --dist app/dist --slug footer-dryrun --out " + out5 in pb.get("retry", "")
              and "git checkout toy.app" in pb.get("retry", ""),
              "qa-player " + what + " after the merge: MERGED_LOCALLY + BLOCKED play with a retry command")
    _, ru = run(mod, {"input": "build footer-dryrun repo=/r branch=toy.app url=https://example.com/"}, play_status="BLOCKED")
    check(ru.get("play", {}).get("retry") == "/workflow pdlc-pipeline play footer-dryrun https://example.com/",
          "BLOCKED play with url= retries via play mode")
    ctx7, r7 = run(mod, {"input": "play footer-dryrun https://example.com/ repo=/r max_acts=5 max_seconds=300"})
    qa7 = dict(ctx7.prompts).get("qa-player", "")
    check(r7.get("status") == "PLAYED" and "--url https://example.com/ --slug footer-dryrun" in qa7
          and "--max-acts 5 --timeout 300" in qa7 and "--dist" not in qa7, "play mode: --url, custom budgets, no build")
    role = json.loads((ROOT / ".kiro/agents/qa-player.json").read_text())
    allow = role["permissions"]["rules"][1]["match"]
    deny = role["permissions"]["rules"][2]["match"]
    check("python3 /workspace/repo/scripts/nova-qa/run.py *" in allow and not any("preview" in a or "curl" in a or a == "kill *" for a in allow)
          and "npx vite preview*" in deny and "git push*" in deny, "qa-player may run the runner, not servers; push still denied")

    # 4: subjects parse.
    every = samples + subjects + ["0_sync_pipeline_config [kind:setup]", "0_sync_crew_workspace_from_abc1234 [kind:setup]"]
    for s in every:
        check(bool(SUBJECT.match(s)), "parses: " + s)
    merges = ["Merge branch 'feature/toy.app/footer-dryrun-impl' into feature/toy.app/footer-dryrun",
              "Merge branch 'feature/toy.app/footer-dryrun' into toy.app"]
    for s in merges:
        check(bool(MERGE.match(s)), "merge subject: " + s)
    parser = os.environ.get("CS_COMMIT_TOKENS")
    if parser:
        js = ("import(process.argv[1]).then(m=>{const subs=JSON.parse(process.argv[2]);"
              "console.log(JSON.stringify(subs.map(s=>[s,(m.parseCommitTokens||m.parseCommitSubject||m.parse||m.default)(s)])))})")
        out = subprocess.run(["node", "-e", js, "file://" + os.path.abspath(parser), json.dumps(every)], capture_output=True, text=True)
        print(out.stdout.strip() or out.stderr.strip())
        check(out.returncode == 0, "categorysolitaire parser ran")
    else:
        print("note: CS_COMMIT_TOKENS not set; checked against the AGENTS.md format spec only")
    print("\n" + ("FAILED: " + str(len(FAIL)) if FAIL else "all passed"))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
