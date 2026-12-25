"""Hand work to Codex from Claude, and log every hand-off (skill turng-flow:codex-delegate).

  codex_run.py check                                     Codex installed, logged in, answering; disk not full
  codex_run.py run --kind read|write --brief FILE [--resume ID] [--task TASK-xxx]
                   [--model MODEL] [--effort EFFORT] [--runner SCRIPT] [--worktree PATH]
                                                        model and reasoning effort the owner approved
  codex_run.py skip --reason TEXT [--task TASK-xxx]      Claude did the work instead of Codex
  codex_run.py note ID --caught TEXT --lesson TEXT       what Claude found when checking the run
  codex_run.py lessons                                   lessons for the next brief, newest first
  codex_run.py stats [--task TASK-xxx]                   runs, Codex tokens and seconds per task

Log: <project>/agent-workspace/codex-log.tsv. Codex's last message of each run:
<project>/agent-workspace/codex-runs/<id>.md.
On a task branch a write run needs a reviewed brief, and the ISSUES section of every report goes to ISSUES.tsv.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issues  # noqa: E402
from mode import current_mode, git_status, project_root  # noqa: E402

COLUMNS = ["id", "date", "task", "kind", "resumed", "seconds", "codex_tokens", "exit",
           "files_changed", "caught", "lesson", "fallback_reason", "session", "model", "effort",
           "runner", "worktree"]
SANDBOX = {"read": "read-only", "write": "workspace-write"}
PROBE = "Reply with the single word: ok"
MIN_FREE_BYTES = 1 * 1024**3
RESUME_TOKEN_LIMIT = 250_000


def log_path(root: Path) -> Path:
    return root / "agent-workspace" / "codex-log.tsv"


def read_rows(root: Path) -> list[dict]:
    path = log_path(root)
    if not path.exists():
        return []
    content = path.read_text(encoding="utf-8").splitlines()
    if not content:
        return []
    header, *lines = content
    names = header.split("\t")
    return [{c: "" for c in COLUMNS} | dict(zip(names, line.split("\t")))
            for line in lines if line.strip()]


def write_rows(root: Path, rows: list[dict]) -> None:
    path = log_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = ["\t".join(COLUMNS)] + ["\t".join(r.get(c, "") for c in COLUMNS) for r in rows]
    path.write_text("\n".join(body) + "\n", encoding="utf-8")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def append(root: Path, **fields) -> str:
    rows = read_rows(root)
    row_id = str(max((int(r["id"]) for r in rows if r["id"].isdigit()), default=0) + 1)
    rows.append({c: "" for c in COLUMNS} | {"id": row_id, "date": date.today().isoformat()}
                | {k: clean(str(v)) for k, v in fields.items()})
    write_rows(root, rows)
    return row_id


def check(root: Path) -> tuple[bool, str]:
    free = shutil.disk_usage(root).free
    if free < MIN_FREE_BYTES:
        return False, f"disk almost full: {free / 1024**3:.1f} GB free, Codex needs at least 1 GB"
    try:
        version = subprocess.run(["codex", "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False, "codex CLI not found"
    if version.returncode != 0:
        return False, "codex --version failed"
    login = subprocess.run(["codex", "login", "status"], capture_output=True, text=True, timeout=30)
    if login.returncode != 0 or "logged in" not in (login.stdout + login.stderr).lower():
        return False, "codex is not logged in: " + clean(login.stdout + login.stderr)
    try:
        probe = subprocess.run(["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check", PROBE],
                               capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return False, "codex did not answer within 180 seconds"
    if probe.returncode != 0:
        return False, "codex call failed (plan or quota?): " + clean(probe.stderr or probe.stdout)[-300:]
    return True, clean(version.stdout)


def snapshot(root: Path) -> dict[str, str]:
    """Each file git reports as changed or untracked, with its status and content hash."""
    state = {}
    for line in git_status(root).splitlines():
        if len(line) <= 3:
            continue
        path = line[3:].split(" -> ")[-1]
        file = root / path
        digest = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else "-"
        state[path] = line[:2] + digest
    return state


def changed_files(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))


def tokens_used(output: str) -> str:
    match = re.search(r"tokens used\s*\n\s*([\d,.]+)", output)
    return match.group(1).replace(",", "").replace(".", "") if match else ""


def session_id(output: str) -> str:
    match = re.search(r"session id:\s*(\S+)", output)
    return match.group(1) if match else ""


def codex_command(sandbox: str, out_file: Path, brief: str, session: str = "",
                  model: str | None = None, effort: str | None = None,
                  runner: Path | None = None, worktree: Path | None = None) -> list[str]:
    choice = (["-m", model] if model else []) + (["-c", f'model_reasoning_effort="{effort}"'] if effort else [])
    if runner:
        prefix = [str(runner), str(worktree), "exec"]
        if session:
            return [*prefix, "resume", session, "--dangerously-bypass-approvals-and-sandbox", *choice,
                    "-o", str(out_file), brief]
        return [*prefix, "--dangerously-bypass-approvals-and-sandbox", *choice,
                "-o", str(out_file), brief]
    if session:
        return ["codex", "exec", "resume", session, "-c", f'sandbox_mode="{sandbox}"', *choice,
                "-o", str(out_file), brief]
    return ["codex", "exec", "--sandbox", sandbox, *choice, "-o", str(out_file), brief]


def run(args, root: Path) -> int:
    if args.runner and args.kind == "read":
        print("REFUSED: --runner is only for --kind write.")
        return 2
    mode = current_mode(root / ".turng-flow")
    if args.kind == "write" and mode != "work":
        print(f"REFUSED: a write run needs turng-flow work mode; the mode is {mode}.")
        return 2
    session = ""
    if args.resume:
        rows = read_rows(root)
        session = next((r.get("session", "") for r in rows if r["id"] == args.resume), "")
        if not session:
            print(f"REFUSED: run {args.resume} has no Codex session id in the log; start a fresh run instead.")
            return 2
        latest = next((r for r in reversed(rows) if r.get("session") == session), None)
        if latest and latest["codex_tokens"].isdigit() and int(latest["codex_tokens"]) > RESUME_TOKEN_LIMIT:
            print(f"REFUSED: session {session} used {latest['codex_tokens']} tokens in its last run, above "
                  f"RESUME_TOKEN_LIMIT ({RESUME_TOKEN_LIMIT}); start a fresh run whose brief says to read HANDOFF.md.")
            return 2
    brief = Path(args.brief).read_text(encoding="utf-8")
    worktree = (root / args.worktree if args.worktree else root).resolve()
    task_root = next((r for r in (root, worktree) if issues.task_folder(r)), None)
    if args.kind == "write" and task_root and not issues.brief_reviewed(Path(args.brief)):
        if not (session and re.search(r"\bI-\d+\b", brief)):
            print("REFUSED: this brief has not been reviewed, or changed after its review; run turng-flow:round-review, "
                  "part A. A fix brief sent with --resume needs no review when it names the ISSUES.tsv rows it fixes.")
            return 2
    runs = root / "agent-workspace" / "codex-runs"
    runs.mkdir(parents=True, exist_ok=True)
    out_file = worktree / "agent-workspace" / "codex-runs" / "pending.md"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    runner = Path(args.runner) if args.runner else None
    if runner and not runner.is_absolute():
        runner = root / runner
    sandbox = SANDBOX[args.kind]
    cmd = codex_command(sandbox, out_file, brief, session, args.model, args.effort, runner, worktree)
    before = snapshot(worktree)
    start = time.monotonic()
    result = subprocess.run(cmd, cwd=worktree, capture_output=True, text=True)
    seconds = round(time.monotonic() - start)
    files = [f for f in changed_files(before, snapshot(worktree)) if not f.startswith("agent-workspace/codex-")]
    output = result.stdout + result.stderr
    row_id = append(root, task=args.task or "-", kind=args.kind, resumed="yes" if args.resume else "no",
                    seconds=seconds, codex_tokens=tokens_used(output),
                    exit=result.returncode, files_changed=" ".join(files) or "none",
                    session=session or session_id(output),
                    model=args.model or "default", effort=args.effort or "default",
                    runner=str(runner) if runner else "", worktree=str(worktree))
    final = out_file.read_text(encoding="utf-8") if out_file.exists() else (result.stdout or result.stderr)[-4000:]
    out_file.unlink(missing_ok=True)
    (runs / f"{row_id}.md").write_text(final, encoding="utf-8")
    print(f"codex run {row_id}: exit {result.returncode}, {seconds}s, files changed: {' '.join(files) or 'none'}")
    print(final)
    if task_root and result.returncode == 0:
        items = issues.report_items(final)
        if items is None:
            print(f"FAILED: run {row_id} has no ISSUES section in its report, so the run does not count as done. Ask for "
                  "it with --resume, naming the rows or the report.")
            return 1
        written = issues.record_items(task_root, items, f"codex-{row_id}")
        print(f"ISSUES.tsv: {' '.join(written) or 'none'}" + (" (give each a size)" if written else ""))
    return result.returncode


def note(args, root: Path) -> int:
    rows = read_rows(root)
    for row in rows:
        if row["id"] == args.id:
            row["caught"], row["lesson"] = clean(args.caught), clean(args.lesson)
            write_rows(root, rows)
            print(f"row {args.id} noted")
            return 0
    print(f"no row {args.id}")
    return 1


def lessons(root: Path) -> int:
    rows = read_rows(root)
    none = {"", "none", "-"}
    for row in reversed(rows):
        if row["lesson"].lower() not in none:
            print(f"{row['id']} {row['date']} {row['task']}: {row['lesson']}")
    caught = Counter(row["caught"] for row in rows if row["caught"].lower() not in none)
    runs = [r for r in rows if r["kind"] in SANDBOX]
    print(f"\n{len(runs)} runs, {sum(1 for r in rows if r['kind'] == 'skip')} skipped, "
          f"{sum(caught.values())} with defects caught by Claude")
    for text, count in caught.most_common():
        print(f"  {count}x {text}")
    return 0


def stats(args, root: Path) -> int:
    rows = [r for r in read_rows(root) if r["kind"] in SANDBOX and (not args.task or r["task"] == args.task)]
    number = lambda value: int(value) if value.isdigit() else 0  # noqa: E731
    for task in dict.fromkeys(r["task"] for r in rows):
        mine = [r for r in rows if r["task"] == task]
        split = {k: [r for r in mine if r["resumed"] == ("yes" if k == "resumed" else "no")]
                 for k in ("fresh", "resumed")}
        tokens = {k: sum(number(r["codex_tokens"]) for r in v) for k, v in split.items()}
        print(f"{task}  runs {len(mine)} (fresh {len(split['fresh'])}, resumed {len(split['resumed'])})  "
              f"codex_tokens {sum(tokens.values())} (fresh {tokens['fresh']}, resumed {tokens['resumed']})  "
              f"seconds {sum(number(r['seconds']) for r in mine)}")
    if not rows:
        print("no Codex runs logged" + (f" for {args.task}" if args.task else ""))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p_run = sub.add_parser("run")
    p_run.add_argument("--kind", choices=SANDBOX, required=True)
    p_run.add_argument("--brief", required=True)
    p_run.add_argument("--resume", metavar="ID", help="the run id whose Codex session to continue")
    p_run.add_argument("--task")
    p_run.add_argument("--model", help="Codex model the owner approved, passed as -m")
    p_run.add_argument("--effort", help="reasoning effort the owner approved, passed as -c model_reasoning_effort=")
    p_run.add_argument("--runner", help="project script that runs Codex in a container (write runs only)")
    p_run.add_argument("--worktree", help="working folder for Codex and git status (default: project root)")
    p_skip = sub.add_parser("skip")
    p_skip.add_argument("--reason", required=True)
    p_skip.add_argument("--task")
    p_note = sub.add_parser("note")
    p_note.add_argument("id")
    p_note.add_argument("--caught", required=True)
    p_note.add_argument("--lesson", required=True)
    sub.add_parser("lessons")
    p_stats = sub.add_parser("stats")
    p_stats.add_argument("--task")
    args = parser.parse_args()
    root = project_root()
    if args.cmd == "check":
        ok, detail = check(root)
        print(("PASS: " if ok else "FAIL: ") + detail)
        return 0 if ok else 1
    if args.cmd == "run":
        return run(args, root)
    if args.cmd == "skip":
        row_id = append(root, task=args.task or "-", kind="skip", fallback_reason=args.reason)
        print(f"row {row_id}: Claude does the work ({clean(args.reason)})")
        return 0
    if args.cmd == "note":
        return note(args, root)
    if args.cmd == "stats":
        return stats(args, root)
    return lessons(root)


if __name__ == "__main__":
    sys.exit(main())
