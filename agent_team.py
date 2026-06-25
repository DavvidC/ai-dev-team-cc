"""
agent_team.py
=============
Four-agent AI dev loop powered by the Claude Code CLI.

  Product Owner → Developer → [Validator] → Reviewer ┐
                                                QA    ├─ parallel
                              └─────────── PO judges ┘
  └──────────────── repeats until approved or MAX_ITERS ──────┘

Improvements over v1:
  • Git branching   — dev works on ai-dev/task-{ts}, never touches main directly
  • Parallel agents — Reviewer and QA run simultaneously after Dev
  • Validation gate — VALIDATE_CMD (linter/tests) runs before Reviewer; fails fast
  • Context compression — feedback is summarised between rounds, not concatenated raw
  • Rollback        — branch survives on failure so you can inspect or delete it

Usage:
    export APP_DIR=/path/to/your/project
    python3 agent_team.py "Add a /health endpoint"
    python3 agent_team.py          # PO picks the task

    # Optional overrides
    export START_CMD="npm run dev"          # how QA starts the app
    export VALIDATE_CMD="npm run lint"      # hard gate after Dev
    export MAX_ITERS=3
    export CLAUDE_BIN=claude                # path to claude CLI

Requirements: claude CLI installed and logged in. Project must be a git repo.
"""

from __future__ import annotations
import os
import sys
import json
import subprocess
import textwrap
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
APP_DIR      = Path(os.environ.get("APP_DIR", Path(__file__).parent)).resolve()
START_CMD    = os.environ.get("START_CMD", "")
VALIDATE_CMD = os.environ.get("VALIDATE_CMD", "")
MAX_ITERS    = int(os.environ.get("MAX_ITERS", "3"))
CLAUDE       = os.environ.get("CLAUDE_BIN", "claude")
QA_TIMEOUT   = int(os.environ.get("QA_TIMEOUT", "1200"))


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------
def _git(cmd: str) -> str:
    result = subprocess.run(
        f"git {cmd}", shell=True, capture_output=True,
        text=True, cwd=str(APP_DIR)
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {cmd} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def setup_branch() -> tuple[str, str]:
    # If the repo has no commits yet, create an empty initial commit so HEAD exists
    result = subprocess.run("git rev-parse HEAD", shell=True,
                            capture_output=True, cwd=str(APP_DIR))
    if result.returncode != 0:
        subprocess.run("git commit --allow-empty -m 'chore: initial commit'",
                       shell=True, cwd=str(APP_DIR))

    base   = _git("rev-parse --abbrev-ref HEAD")
    branch = f"ai-dev/task-{int(time.time())}"
    _git(f"checkout -b {branch}")
    print(f"  Branch: {branch}  (base: {base})")
    return branch, base


def teardown_branch(branch: str, base: str, approved: bool) -> None:
    dirty = subprocess.run(
        "git status --porcelain", shell=True, capture_output=True,
        text=True, cwd=str(APP_DIR)
    ).stdout.strip()
    if dirty:
        subprocess.run("git stash", shell=True, cwd=str(APP_DIR))
    _git(f"checkout {base}")
    if approved:
        print(f"\n  Branch '{branch}' is ready — review and merge:")
        print(f"    git diff {base}..{branch}")
        print(f"    git merge {branch}")
    else:
        print(f"\n  Work is on branch '{branch}' — inspect or discard:")
        print(f"    git checkout {branch}")
        print(f"    git branch -D {branch}   # to discard")


def is_git_repo() -> bool:
    r = subprocess.run("git rev-parse --git-dir", shell=True,
                       capture_output=True, cwd=str(APP_DIR))
    return r.returncode == 0


# ---------------------------------------------------------------------------
# Run one agent via claude --print
# ---------------------------------------------------------------------------
def run_agent(role: str, prompt: str, timeout: int = 600) -> str:
    result = subprocess.run(
        [CLAUDE, "--print", "--dangerously-skip-permissions", prompt],
        capture_output=True, text=True,
        cwd=str(APP_DIR), timeout=timeout,
    )
    output = result.stdout.strip()
    if result.returncode != 0 and result.stderr:
        output += f"\n[stderr] {result.stderr[:400]}"
    return output


def run_agent_timed(role: str, prompt: str, timeout: int = 600) -> tuple[str, float]:
    start = time.time()
    output = run_agent(role, prompt, timeout=timeout)
    return output, time.time() - start


def run_agent_logged(role: str, prompt: str, timeout: int = 600) -> str:
    print(f"\n{'='*64}\n  [CC] {role}\n{'='*64}")
    result_box: list[str] = []
    start = time.time()

    def _run() -> None:
        result_box.append(run_agent(role, prompt, timeout=timeout))

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    while thread.is_alive():
        print(f"\r  ⏱  {int(time.time() - start)}s", end="", flush=True)
        time.sleep(0.5)
    thread.join()
    elapsed = time.time() - start
    print(f"\r  ⏱  {elapsed:.1f}s")

    output = result_box[0]
    if output:
        print(textwrap.fill(output[:1200], width=76, subsequent_indent="  "))
    return output


# ---------------------------------------------------------------------------
# Validation gate
# ---------------------------------------------------------------------------
def run_validation() -> tuple[bool, str]:
    if not VALIDATE_CMD:
        return True, ""
    print(f"\n  [validate] {VALIDATE_CMD}")
    result = subprocess.run(
        VALIDATE_CMD, shell=True, capture_output=True,
        text=True, cwd=str(APP_DIR), timeout=120,
    )
    out = (result.stdout + result.stderr).strip()[:2000]
    passed = result.returncode == 0
    print(f"  → {'PASS' if passed else 'FAIL'}")
    if not passed:
        print(f"  {out[:400]}")
    return passed, out


# ---------------------------------------------------------------------------
# Context compression
# ---------------------------------------------------------------------------
def compress_feedback(feedback: str) -> str:
    if not feedback or len(feedback) < 800:
        return feedback
    summary = run_agent(
        "compressor",
        f"Summarise the following development feedback in under 150 words, "
        f"keeping only actionable items:\n\n{feedback}"
    )
    return summary or feedback[:800]


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
_start_hint = (
    f"The command to start the app for testing is: {START_CMD}"
    if START_CMD else
    "Inspect the project to figure out how to start it (check package.json, "
    "Makefile, requirements.txt, Procfile, README, etc.) and include the start "
    "command in the spec. Use port 8001 to avoid conflicts."
)


def _po_plan_prompt(goal: str) -> str:
    task = f"Goal: {goal}" if goal else "No explicit goal. Choose the single highest-value next task."
    return f"""\
You are the Product Owner for the project at: {APP_DIR}

{task}

Inspect the codebase (read files, run ls/find/cat), then produce a spec:

1. Project type and how to start it (command + port)
   {_start_hint}
2. What to build — 2-3 sentences
3. Numbered acceptance criteria — each testable with curl or a shell command
4. Files likely to change

Be concrete. Do not implement anything.
"""


def _dev_prompt(spec: str) -> str:
    return f"""\
You are the Developer working on: {APP_DIR}

Spec:
{spec}

You are on a feature branch. Commit your changes when done:
  git add -A && git commit -m "feat: <short description>"

Rules:
- Read every file before editing it.
- Minimal change that satisfies the spec — nothing more.
- Prefer editing existing files over creating new ones.
- No explanatory comments.
- Actually make the changes and commit them now.

Finish with a short summary: files changed + why.
"""


def _reviewer_prompt(spec: str, dev_summary: str) -> str:
    return f"""\
You are the Code Reviewer for: {APP_DIR}

Spec:
{spec}

Developer summary:
{dev_summary}

Run: git diff HEAD~1  to see what changed. Review against the spec.
Check: correctness, edge cases, code style, security.

Output:
- What looks good
- What MUST change (if anything)
- Verdict: LGTM  or  NEEDS REWORK
"""


def _qa_prompt(spec: str) -> str:
    return f"""\
You are the QA Engineer for: {APP_DIR}

Spec (acceptance criteria):
{spec}

Steps:
1. Start the app as specified in the spec (background with &), wait 2-3 seconds.
2. Test EVERY acceptance criterion with curl or shell commands.
3. Report each: PASS or FAIL — with actual output as evidence.
4. Note unexpected behaviour.
5. Kill the test server when done.

Run the tests now.
"""


def _po_judge_prompt(spec: str, dev_summary: str, review: str, qa_report: str, val_output: str) -> str:
    val_section = f"\nValidation output:\n{val_output}\n" if val_output else ""
    return f"""\
You are the Product Owner for: {APP_DIR}

Judge whether the implementation is complete and correct.

Spec:
{spec}

Developer summary:
{dev_summary}
{val_section}
Code review:
{review}

QA report:
{qa_report}

Run: git diff HEAD~1  to verify the actual changes, then return ONLY valid JSON:

{{"approved": true, "reasons": ["..."], "next_steps": []}}
{{"approved": false, "reasons": ["..."], "next_steps": ["fix X", "add Y"]}}
"""


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
def run_team(goal: str) -> None:
    banner = f"  GOAL: {goal}" if goal else "  GOAL: (PO will choose)"
    print(f"\n{'#'*64}\n{banner}\n{'#'*64}")
    print(f"  PROJECT:  {APP_DIR}")
    if START_CMD:    print(f"  START:    {START_CMD}")
    if VALIDATE_CMD: print(f"  VALIDATE: {VALIDATE_CMD}")
    print(f"{'#'*64}")

    in_git = is_git_repo()
    branch = base = None
    if in_git:
        branch, base = setup_branch()
    else:
        print("  [warn] Not a git repo — skipping branching. Consider git init.")

    spec             = run_agent_logged("PRODUCT OWNER — Planning", _po_plan_prompt(goal))
    accumulated_feedback = ""
    approved         = False

    # Human checkpoint — review the spec before any files are touched
    print(f"\n{'─'*64}")
    print("  SPEC READY — review before the team starts coding.")
    print(f"{'─'*64}")
    answer = input("\n  Proceed? [y/n/edit] > ").strip().lower()
    if answer == "n":
        print("  Aborted.")
        if in_git and branch:
            _git(f"checkout {base}")
            _git(f"branch -D {branch}")
        return
    if answer == "edit":
        print("  Paste your revised spec below. Enter a blank line when done:")
        lines = []
        while True:
            line = input()
            if line == "":
                break
            lines.append(line)
        if lines:
            spec = "\n".join(lines)

    try:
        for iteration in range(1, MAX_ITERS + 1):
            print(f"\n{'─'*64}\n  ITERATION {iteration} / {MAX_ITERS}\n{'─'*64}")

            dev_summary = run_agent_logged("DEVELOPER", _dev_prompt(spec), timeout=QA_TIMEOUT)

            # Validation gate — fail fast before Reviewer + QA
            val_passed, val_output = run_validation()
            if not val_passed:
                print("  Validation failed — skipping Reviewer/QA, cycling back to Dev.")
                accumulated_feedback = compress_feedback(
                    f"Validation failed:\n{val_output}\n\n{accumulated_feedback}"
                )
                spec += f"\n\n--- Round {iteration} validation failure ---\n{accumulated_feedback}"
                continue

            # Reviewer + QA in parallel
            print(f"\n  Running Reviewer and QA in parallel...")
            par_start = time.time()
            with ThreadPoolExecutor(max_workers=2) as ex:
                fut_review = ex.submit(run_agent_timed, "REVIEWER", _reviewer_prompt(spec, dev_summary))
                fut_qa     = ex.submit(run_agent_timed, "QA",       _qa_prompt(spec), QA_TIMEOUT)
                while not (fut_review.done() and fut_qa.done()):
                    print(f"\r  ⏱  {int(time.time() - par_start)}s", end="", flush=True)
                    time.sleep(0.5)
                review,    review_time = fut_review.result()
                qa_report, qa_time     = fut_qa.result()
            print()

            print(f"\n{'='*64}\n  [CC] REVIEWER  ⏱  {review_time:.1f}s\n{'='*64}")
            print(textwrap.fill(review[:1200], width=76, subsequent_indent="  "))
            print(f"\n{'='*64}\n  [CC] QA  ⏱  {qa_time:.1f}s\n{'='*64}")
            print(textwrap.fill(qa_report[:1200], width=76, subsequent_indent="  "))

            verdict_raw = run_agent_logged(
                "PRODUCT OWNER — Judging",
                _po_judge_prompt(spec, dev_summary, review, qa_report, val_output)
            )

            try:
                raw = verdict_raw.strip()
                if "```" in raw:
                    raw = raw.split("```")[1].lstrip("json").strip()
                s, e = raw.find("{"), raw.rfind("}") + 1
                verdict: dict = json.loads(raw[s:e])
            except Exception as err:
                print(f"\n[warn] Could not parse verdict JSON: {err}")
                verdict = {"approved": False, "reasons": ["parse error"], "next_steps": []}

            approved = verdict.get("approved", False)
            print(f"\n{'='*64}")
            print(f"  PO VERDICT: {'✅  APPROVED' if approved else '❌  NEEDS WORK'}")
            for r in verdict.get("reasons", []):
                print(f"    • {r}")
            print(f"{'='*64}")

            if approved:
                print("\n🎉  Done! Delivering to you.\n")
                print("── DELIVERY ────────────────────────────────────────────────")
                print(f"Goal   : {goal or '(PO-chosen)'}")
                print(f"Branch : {branch or 'n/a'}")
                print(f"\nSpec   :\n{spec}")
                print(f"\nDone   :\n{dev_summary}")
                print(f"\nQA     :\n{qa_report}")
                break

            if iteration < MAX_ITERS:
                round_fb = f"Review: {review}\n\nQA: {qa_report}\n\nNext steps: {'; '.join(verdict.get('next_steps', []))}"
                accumulated_feedback = compress_feedback(round_fb)
                spec += f"\n\n--- Round {iteration} feedback ---\n{accumulated_feedback}"
                print("\n↩  Cycling back with compressed feedback.\n")
            else:
                print(f"\n⚠️  Max iterations ({MAX_ITERS}) reached without approval.")
                print(f"Last QA:\n{qa_report}")
                print(f"PO next steps: {verdict.get('next_steps', [])}")

    finally:
        if in_git and branch:
            teardown_branch(branch, base, approved)


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    check = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True)
    if check.returncode != 0:
        print(f"Error: '{CLAUDE}' not found. Make sure claude CLI is installed and logged in.")
        sys.exit(1)

    goal = " ".join(sys.argv[1:]).strip()
    if not goal and sys.stdin.isatty():
        goal = input("What should the team work on? (leave blank for PO to decide) > ").strip()
    run_team(goal)
