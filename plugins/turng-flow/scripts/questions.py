"""Question checklist of the current task: agent-workspace/tasks/TASK-<id>-*/QUESTIONS.tsv.

  questions.py add "<question>"
  questions.py asked Q-01
  questions.py answer Q-01 --source owner:<time> --quote "<the owner's words>"
  questions.py drop Q-01 --reason "<reason>"
  questions.py check            prints the questions still todo or asked; exit code 1 when there are any

The current task comes from the branch name task-<id>-...; with no task branch or no QUESTIONS.tsv,
check finds nothing open. An answer is written only when the quote appears verbatim in the owner
message at the cited time (to the minute), checked as history.py checks it.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mode import project_root  # noqa: E402

COLUMNS = ["id", "added", "question", "status", "time", "answer"]
OPEN = ("todo", "asked")
BRANCH = re.compile(r"^task-(\d+)-")


def task_folder(root: Path) -> Path | None:
    out = subprocess.run(["git", "branch", "--show-current"], cwd=root, capture_output=True, text=True)
    found = BRANCH.match(out.stdout.strip()) if out.returncode == 0 else None
    if not found:
        return None
    return next(iter(sorted((root / "agent-workspace/tasks").glob(f"TASK-{found.group(1)}-*"))), None)


def questions_file(root: Path) -> Path | None:
    folder = task_folder(root)
    return folder / "QUESTIONS.tsv" if folder else None


def read_rows(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].split("\t") != COLUMNS:
        raise SystemExit(f"{path}: the first line must be {COLUMNS}")
    return [dict(zip(COLUMNS, line.split("\t"))) for line in lines[1:] if line.strip()]


def write_rows(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join("\t".join(r.get(c, "") for c in COLUMNS) for r in [dict(zip(COLUMNS, COLUMNS)), *rows])
                    + "\n", encoding="utf-8")


def open_questions(root: Path) -> list[str]:
    """Ids of the current task's questions still todo or asked; empty with no task branch or no file."""
    path = questions_file(root)
    if not path or not path.exists():
        return []
    return [r["id"] for r in read_rows(path) if r.get("status") in OPEN]


def one_line(text: str) -> str:
    if any(c in text for c in "\t\n"):
        raise SystemExit("tabs and line breaks are not allowed in the content")
    return text


def settle(rows: list[dict], qid: str) -> dict:
    row = next((r for r in rows if r["id"] == qid), None)
    if row is None:
        raise SystemExit(f"no question {qid}")
    if row["status"] not in OPEN:
        raise SystemExit(f"{qid} is already {row['status']}")
    return row


def quote_problems(source: str, quote: str) -> list[str]:
    if not source.startswith("owner:"):
        return [f"source '{source}': must be owner:<time>"]
    import history
    problems, owner_texts = history.source_problems(source)
    return problems or history.quote_problems(quote, owner_texts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("add").add_argument("question")
    sub.add_parser("asked").add_argument("id")
    a = sub.add_parser("answer")
    a.add_argument("id")
    a.add_argument("--source", required=True)
    a.add_argument("--quote", required=True)
    d = sub.add_parser("drop")
    d.add_argument("id")
    d.add_argument("--reason", required=True)
    sub.add_parser("check")
    args = parser.parse_args()

    root = project_root()
    path = questions_file(root)
    if args.cmd == "check":
        ids = open_questions(root)
        rows = {r["id"]: r for r in read_rows(path)} if ids else {}
        for qid in ids:
            print(f"{qid}\t{rows[qid]['status']}\t{rows[qid]['question']}")
        print(f"{len(ids)} open questions")
        return 1 if ids else 0
    if path is None:
        raise SystemExit("no current task: the branch must be task-<id>-... with a folder agent-workspace/tasks/TASK-<id>-*")
    rows = read_rows(path) if path.exists() else []

    if args.cmd == "add":
        row = {"id": f"Q-{len(rows) + 1:02d}", "added": date.today().isoformat(),
               "question": one_line(args.question), "status": "todo", "time": "", "answer": ""}
        rows.append(row)
        print(f"written {row['id']}")
    elif args.cmd == "asked":
        settle(rows, args.id)["status"] = "asked"
    elif args.cmd == "answer":
        row = settle(rows, args.id)
        problems = quote_problems(one_line(args.source), one_line(args.quote))
        if problems:
            print("NOT WRITTEN:\n  " + "\n  ".join(problems))
            return 1
        row.update(status="answered", time=args.source.removeprefix("owner:"), answer=args.quote)
    else:
        row = settle(rows, args.id)
        row.update(status="dropped", answer=one_line(args.reason))
    write_rows(path, rows)
    if args.cmd != "add":
        print(f"{args.id}: {next(r for r in rows if r['id'] == args.id)['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
