"""Mode switch for the agent, with the checks of "Switching to work mode" and "Returning to plan mode".

  switch.py work
  switch.py plan [--blocked "<reason>"]

work, on a task branch (task-<id>-...): no question todo or asked in QUESTIONS.tsv, no ISSUES.tsv row open,
TASK_SPEC.md exists with a "Mock approved" item or the line "UI: no change". Everywhere: no decision log,
rule file, or task record has uncommitted changes. The approved scope is the committed TASK_SPEC.md.
plan: no uncommitted code; on a task branch, HANDOFF.md changed after the switch to work mode. --blocked
skips these checks; the reason goes into mode-log.tsv, and /turng-flow:review-task counts such returns.
The owner's /turng-flow:plan-mode and /turng-flow:work-mode skip every check.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from guard import kind  # noqa: E402
from mode import current_mode, git_status, project_root, set_mode, state_dir  # noqa: E402
from plan_check import entry_path  # noqa: E402
from questions import open_questions, task_folder  # noqa: E402

DOC_KINDS = {"decision-log", "rules-or-design", "task-record"}


def uncommitted(root: Path, kinds: set[str]) -> list[str]:
    paths = [entry_path(line) for line in git_status(root).splitlines() if line.strip()]
    return [p for p in paths if kind(p) in kinds]


def open_issues(folder: Path) -> list[str]:
    path = folder / "ISSUES.tsv"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    if "status" not in header:
        return [f"{path.name} has no status column"]
    rows = [dict(zip(header, line.split("\t"))) for line in lines[1:] if line.strip()]
    return [r.get("id", "?") for r in rows if r.get("status") == "open"]


def work_problems(root: Path) -> list[str]:
    found = [f"uncommitted: {p} (commit it with commit.py docs)" for p in uncommitted(root, DOC_KINDS)]
    folder = task_folder(root)
    if folder:
        ids = open_questions(root)
        if ids:
            found.append(f"questions not settled in QUESTIONS.tsv: {', '.join(ids)}")
        ids = open_issues(folder)
        if ids:
            found.append(f"ISSUES.tsv rows still open: {', '.join(ids)}")
        spec = folder / "TASK_SPEC.md"
        if not spec.exists():
            found.append(f"{spec.relative_to(root)} does not exist")
        else:
            text = spec.read_text(encoding="utf-8")
            if "Mock approved" not in text and "UI: no change" not in text:
                found.append("TASK_SPEC.md has neither a \"Mock approved\" item nor the line \"UI: no change\"")
    return found


def plan_problems(root: Path, d: Path) -> list[str]:
    found = [f"uncommitted code: {p} (commit it with commit.py code)" for p in uncommitted(root, {"code"})]
    folder = task_folder(root)
    if folder:
        handoff = folder / "HANDOFF.md"
        try:
            since = datetime.fromisoformat(json.loads((d / "mode.json").read_text(encoding="utf-8"))["set_at"])
        except (OSError, ValueError, KeyError):
            since = None
        if not handoff.exists():
            found.append(f"{handoff.relative_to(root)} does not exist")
        elif since and datetime.fromtimestamp(handoff.stat().st_mtime).astimezone() < since:
            found.append("HANDOFF.md was not updated after the switch to work mode")
    return found


def write_scope(root: Path, d: Path) -> None:
    folder = task_folder(root)
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    if folder:
        scope = f"{(folder / 'TASK_SPEC.md').relative_to(root)} at commit {head}"
    else:
        scope = f"no task branch; the approach the owner agreed to last in the session (commit {head})"
    entry = f"Switched to work mode by the agent at {stamp}.\n\nApproved scope: {scope}.\n"
    (d / "approved-scope.md").write_text(entry, encoding="utf-8")
    with (d / "approvals.md").open("a", encoding="utf-8") as fh:
        fh.write(f"\n## {stamp}\n\n{entry}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["plan", "work"])
    parser.add_argument("--blocked")
    args = parser.parse_args()
    if args.blocked is not None and (args.mode != "plan" or not args.blocked.strip()):
        sys.exit("switch.py: --blocked needs a reason and works only with plan")
    root, d = project_root(), state_dir()
    if current_mode(d) == args.mode:
        print(f"turng-flow mode is already: {args.mode}")
        return
    if args.mode == "work":
        found = work_problems(root)
    else:
        found = [] if args.blocked else plan_problems(root, d)
    if found:
        print(f"switch.py: cannot switch to {args.mode} mode yet:")
        print("\n".join(f"- {p}" for p in found))
        sys.exit(1)
    if args.mode == "work":
        write_scope(root, d)
    source = "agent"
    if args.blocked:
        source += " blocked: " + " ".join(args.blocked.split())
    set_mode(args.mode, source)


if __name__ == "__main__":
    main()
