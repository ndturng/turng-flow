"""Hand work to Codex from Claude, and log every hand-off (skill turng-flow:codex-delegate).

  codex_run.py check                                     Codex installed, logged in, and answering
  codex_run.py run --kind read|write --brief FILE [--resume] [--task TASK-xxx]
  codex_run.py skip --reason TEXT [--task TASK-xxx]      Claude did the work instead of Codex
  codex_run.py note ID --caught TEXT --lesson TEXT       what Claude found when checking the run
  codex_run.py lessons                                   lessons for the next brief, newest first

Log: <project>/agent-workspace/codex-log.tsv. Codex's last message of each run:
<project>/agent-workspace/codex-runs/<id>.md.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mode import current_mode, git_status, project_root  # noqa: E402

COLUMNS = ["id", "date", "task", "kind", "resumed", "seconds", "codex_tokens", "exit",
           "files_changed", "caught", "lesson", "fallback_reason"]
SANDBOX = {"read": "read-only", "write": "workspace-write"}
PROBE = "Reply with the single word: ok"


def log_path(root: Path) -> Path:
    return root / "agent-workspace" / "codex-log.tsv"


def read_rows(root: Path) -> list[dict]:
    path = log_path(root)
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[1:]
    return [dict(zip(COLUMNS, line.split("\t"))) for line in lines if line.strip()]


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


def check() -> tuple[bool, str]:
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


def run(args, root: Path) -> int:
    mode = current_mode(root / ".turng-flow")
    if args.kind == "write" and mode != "work":
        print(f"REFUSED: a write run needs turng-flow work mode; the mode is {mode}.")
        return 2
    brief = Path(args.brief).read_text(encoding="utf-8")
    runs = root / "agent-workspace" / "codex-runs"
    runs.mkdir(parents=True, exist_ok=True)
    out_file = runs / "pending.md"
    sandbox = SANDBOX[args.kind]
    if args.resume:
        cmd = ["codex", "exec", "resume", "--last", "-c", f'sandbox_mode="{sandbox}"', "-o", str(out_file), brief]
    else:
        cmd = ["codex", "exec", "--sandbox", sandbox, "-o", str(out_file), brief]
    before = snapshot(root)
    start = time.monotonic()
    result = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    seconds = round(time.monotonic() - start)
    files = [f for f in changed_files(before, snapshot(root)) if not f.startswith("agent-workspace/codex-")]
    row_id = append(root, task=args.task or "-", kind=args.kind, resumed="yes" if args.resume else "no",
                    seconds=seconds, codex_tokens=tokens_used(result.stdout + result.stderr),
                    exit=result.returncode, files_changed=" ".join(files) or "none")
    final = out_file.read_text(encoding="utf-8") if out_file.exists() else (result.stdout or result.stderr)[-4000:]
    out_file.unlink(missing_ok=True)
    (runs / f"{row_id}.md").write_text(final, encoding="utf-8")
    print(f"codex run {row_id}: exit {result.returncode}, {seconds}s, files changed: {' '.join(files) or 'none'}")
    print(final)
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


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p_run = sub.add_parser("run")
    p_run.add_argument("--kind", choices=SANDBOX, required=True)
    p_run.add_argument("--brief", required=True)
    p_run.add_argument("--resume", action="store_true")
    p_run.add_argument("--task")
    p_skip = sub.add_parser("skip")
    p_skip.add_argument("--reason", required=True)
    p_skip.add_argument("--task")
    p_note = sub.add_parser("note")
    p_note.add_argument("id")
    p_note.add_argument("--caught", required=True)
    p_note.add_argument("--lesson", required=True)
    sub.add_parser("lessons")
    args = parser.parse_args()
    root = project_root()
    if args.cmd == "check":
        ok, detail = check()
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
    return lessons(root)


if __name__ == "__main__":
    sys.exit(main())
