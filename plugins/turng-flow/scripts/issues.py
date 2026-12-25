"""Issue log of the current task: agent-workspace/tasks/TASK-<id>-*/ISSUES.tsv. The only way to change it.

  issues.py add "<issue>" --size large|small [--reason "<why no large group applies>"] [--by agent] [--source "<where>"]
  issues.py none                                  the agent has nothing to record
  issues.py size I-01 large|small [--reason ...]  classify a row again
  issues.py to-fix I-01 [--source owner:<time> --quote "<words>"]     large rows need the owner's words
  issues.py fixed I-01 --evidence "test:<path> ..." | "recheck:<reviewer agent id> ..."
  issues.py answered I-01 --source owner:<time> --quote "<words>"     settled by the owner's words, nothing to fix
  issues.py deferred I-01 --backlog B-001 --source owner:<time> --quote "<words>"
  issues.py confirm I-01 I-02 --source owner:<time> --quote "<words>" the owner confirmed small rows
  issues.py evidence I-01 --text "<text>"         add to the evidence of a row
  issues.py reviewed brief <path> | reviewed code recorded by the reviewer subagent only
  issues.py reports                               subagent reports saved since the last code review
  issues.py check                                 what still stops a code commit; exit code 1 when there is anything

The current task comes from the branch name task-<id>-.... The guard hook passes the id of the calling subagent
in TURNG_FLOW_AGENT; without it the caller is the main agent. Reviews, reports and the record of who reported
are kept in .turng-flow/issue-gate/.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mode import project_root, state_dir  # noqa: E402
from questions import one_line, quote_problems, task_folder  # noqa: E402

COLUMNS = ["id", "raised", "by", "source", "issue", "status", "evidence", "agent", "size", "size_reason", "confirmed"]
OLD_COLUMNS = COLUMNS[:7]
UNSETTLED = ("open", "to-fix")
MAIN = "main"
AGENT_ENV = "TURNG_FLOW_AGENT"
BRIEF_LINE = re.compile(r"^BRIEF:[ \t]*(\S.*?)[ \t]*$", re.M)
SECTION = re.compile(r"^[#*\s]*ISSUES[*:\s]*$", re.M)


def gate_dir() -> Path:
    d = state_dir() / "issue-gate"
    (d / "reported").mkdir(parents=True, exist_ok=True)
    (d / "reports").mkdir(exist_ok=True)
    return d


@contextmanager
def locked():
    with (gate_dir() / "lock").open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def issues_file(root: Path) -> Path | None:
    folder = task_folder(root)
    return folder / "ISSUES.tsv" if folder else None


def read_rows(path: Path | None) -> list[dict]:
    if not path or not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    if header not in (COLUMNS, OLD_COLUMNS):
        raise SystemExit(f"{path}: the first line must be {COLUMNS}")
    return [dict.fromkeys(COLUMNS, "") | dict(zip(header, line.split("\t"))) for line in lines[1:] if line.strip()]


def write_rows(path: Path, rows: list[dict]) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text("\n".join("\t".join(r[c] for c in COLUMNS) for r in [dict(zip(COLUMNS, COLUMNS)), *rows]) + "\n",
                    encoding="utf-8")
    temp.replace(path)


def add_row(path: Path, issue: str, agent: str, size: str = "", reason: str = "", by: str = "agent",
            source: str = "") -> str:
    """Append one row. The caller holds the lock."""
    rows = read_rows(path)
    number = max((int(r["id"][2:]) for r in rows if re.fullmatch(r"I-\d+", r["id"])), default=0) + 1
    row = dict.fromkeys(COLUMNS, "") | {
        "id": f"I-{number:02d}", "raised": datetime.now().astimezone().isoformat(timespec="minutes"), "by": by,
        "source": source or f"agent:{agent}", "issue": issue, "status": "open", "agent": agent, "size": size,
        "size_reason": reason}
    write_rows(path, [*rows, row])
    return row["id"]


def mark_reported(agent: str) -> None:
    if agent != MAIN:
        (gate_dir() / "reported" / agent).touch()


def waiting_for_owner(rows: list[dict]) -> list[str]:
    return [r["id"] for r in rows if r["status"] == "open" or (r["size"] == "small" and not r["confirmed"])]


def commit_problems(root: Path) -> list[str]:
    found = []
    for r in read_rows(issues_file(root)):
        if r["status"] in UNSETTLED:
            found.append(f"{r['id']} is {r['status']}: {r['issue'][:80]}")
        elif r["size"] == "small" and not r["confirmed"]:
            found.append(f"{r['id']} is small and the owner has not confirmed it: {r['issue'][:80]}")
    return found


# Reviews

def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "-"


def needs_code_review(rel: str) -> bool:
    """Code of the project; files in agent-workspace/ are records, and the verify skill has its own audit."""
    from guard import kind
    return kind(rel) == "code" and not rel.startswith(("agent-workspace/", ".claude/skills/verify/"))


def code_state(root: Path) -> dict[str, str]:
    out = subprocess.run(["git", "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"],
                         cwd=root, capture_output=True, text=True, check=True)
    paths = [entry[3:] for entry in out.stdout.split("\0") if len(entry) > 3]
    return {p: digest(root / p) for p in paths if needs_code_review(p)}


def reviews() -> list[dict]:
    path = gate_dir() / "reviews.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def brief_reviewed(path: Path) -> bool:
    value = digest(path)
    return value != "-" and any(r["kind"] == "brief" and r["hash"] == value for r in reviews())


def unreviewed_code(root: Path, files) -> list[str]:
    seen = {(p, h) for r in reviews() if r["kind"] == "code" for p, h in r["files"].items()}
    return [f for f in files if needs_code_review(f) and (f, digest(root / f)) not in seen]


def agent_brief(transcript: Path | None) -> str | None:
    """The path on the BRIEF: line of a subagent's first prompt."""
    if not transcript or not transcript.exists():
        return None
    for line in transcript.open(encoding="utf-8"):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("type") != "user":
            continue
        content = (rec.get("message") or {}).get("content", "")
        if not isinstance(content, str):
            content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
        found = BRIEF_LINE.search(content)
        return found.group(1).strip("`\"'") if found else None
    return None


def agent_transcript(root: Path, agent: str) -> Path | None:
    from transcripts import transcript_dir
    return next(iter(transcript_dir(root).glob(f"*/subagents/agent-{agent}.jsonl")), None)


def record_review(root: Path, agent: str, what: str, path: str | None) -> None:
    if agent == MAIN:
        raise SystemExit("REFUSED: only a reviewer subagent records a review, not the main agent.")
    if agent_brief(agent_transcript(root, agent)):
        raise SystemExit("REFUSED: this subagent was given a BRIEF to write code; a new subagent must review.")
    record = {"kind": what, "agent": agent, "time": datetime.now().astimezone().isoformat(timespec="seconds")}
    if what == "brief":
        target = (root / path).resolve() if path else None
        if not target or not target.is_file():
            raise SystemExit("reviewed brief needs the path of an existing brief")
        record |= {"path": path, "hash": digest(target)}
    else:
        record["files"] = code_state(root)
    with (gate_dir() / "reviews.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    print(f"recorded the {what} review by {agent}")


def new_reports(root: Path) -> list[Path]:
    since = max((datetime.fromisoformat(r["time"]).timestamp() for r in reviews() if r["kind"] == "code"), default=0)
    folders = [gate_dir() / "reports", root / "agent-workspace/codex-runs"]
    return sorted((p for f in folders if f.is_dir() for p in f.glob("*.md") if p.stat().st_mtime > since),
                  key=lambda p: p.stat().st_mtime)


# Reports that carry an ISSUES section (Codex, and subagents without a shell)

def report_items(text: str) -> list[str] | None:
    """The lines of the last ISSUES section, [] for `none`, None when the section is missing or empty."""
    heads = list(SECTION.finditer(text))
    if not heads:
        return None
    items = [re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip() for line in text[heads[-1].end():].splitlines()]
    items = [re.sub(r"\s+", " ", i) for i in items if i]
    if not items:
        return None
    return [] if len(items) == 1 and items[0].strip("`.").lower() == "none" else items


def record_items(root: Path, items: list[str], agent: str) -> list[str]:
    path = issues_file(root)
    with locked():
        return [add_row(path, item, agent) for item in items]


def owner_words(args) -> str:
    source, quote = one_line(args.source or ""), one_line(args.quote or "")
    if not source or not quote:
        raise SystemExit("this needs the owner's words: --source owner:<time> --quote \"<words>\"")
    problems = quote_problems(source, quote)
    if problems:
        raise SystemExit("NOT WRITTEN:\n  " + "\n  ".join(problems))
    return f"{source.removeprefix('owner:')} \"{quote}\""


def update(rows: list[dict], args, root: Path) -> None:
    ids = args.ids if args.cmd == "confirm" else [args.id]
    words = owner_words(args) if args.cmd in ("answered", "deferred", "confirm") else ""
    for issue_id in ids:
        row = next((r for r in rows if r["id"] == issue_id), None)
        if row is None:
            raise SystemExit(f"no issue {issue_id}")
        if args.cmd == "size":
            if args.size == "small" and not args.reason:
                raise SystemExit("small needs --reason: why no group in reference/issue-size.md applies")
            reason = one_line(args.reason or "")
            if row["size"] and row["size"] != args.size:
                reason += f" (was {row['size']}: {row['size_reason'] or 'no reason given'})"
            row.update(size=args.size, size_reason=reason.strip())
            continue
        if args.cmd == "evidence":
            row["evidence"] = "; ".join(t for t in (row["evidence"], one_line(args.text)) if t)
            continue
        if not row["size"]:
            raise SystemExit(f"{issue_id} has no size yet: issues.py size {issue_id} large|small --reason \"...\"")
        if args.cmd == "confirm":
            if row["size"] != "small":
                raise SystemExit(f"{issue_id} is large: the owner decides it on its own, not in a list")
            if row["status"] == "open":
                raise SystemExit(f"{issue_id} is still open: decide what to do with it before the owner confirms")
            row["confirmed"] = words
            continue
        if row["status"] not in UNSETTLED:
            raise SystemExit(f"{issue_id} is already {row['status']}")
        if args.cmd == "to-fix":
            if row["size"] == "large":
                row["confirmed"] = owner_words(args)
            row["status"] = "to-fix"
        elif args.cmd == "fixed":
            if row["size"] == "large" and row["status"] != "to-fix":
                raise SystemExit(f"{issue_id} is large: record the owner's decision first with to-fix")
            check_evidence(root, args.evidence)
            row.update(status="fixed", evidence="; ".join(t for t in (row["evidence"], one_line(args.evidence)) if t))
        else:
            evidence = [row["evidence"], args.backlog if args.cmd == "deferred" else "", words]
            row.update(status=args.cmd, confirmed=words, evidence="; ".join(t for t in evidence if t))


def check_evidence(root: Path, evidence: str) -> None:
    kind_, _, value = evidence.partition(":")
    name = value.split()[0] if value.split() else ""
    if kind_ == "test" and name and (root / name.split("::")[0]).is_file():
        return
    if kind_ == "recheck" and any(r["agent"] == name for r in reviews()):
        return
    raise SystemExit("evidence must start with test:<existing file> or recheck:<id of a reviewer that recorded a review>")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("issue")
    a.add_argument("--size", choices=["large", "small"], required=True)
    a.add_argument("--reason", default="")
    a.add_argument("--by", choices=["owner", "agent", "reviewer", "test"], default="agent")
    a.add_argument("--source", default="")
    for name in ("none", "reports", "check"):
        sub.add_parser(name)
    r = sub.add_parser("reviewed")
    r.add_argument("what", choices=["brief", "code"])
    r.add_argument("path", nargs="?")
    for name in ("size", "to-fix", "fixed", "answered", "deferred", "evidence"):
        sub.add_parser(name).add_argument("id")
    sub.choices["size"].add_argument("size", choices=["large", "small"])
    sub.choices["size"].add_argument("--reason", default="")
    sub.choices["fixed"].add_argument("--evidence", required=True)
    sub.choices["deferred"].add_argument("--backlog", required=True)
    sub.choices["evidence"].add_argument("--text", required=True)
    sub.add_parser("confirm").add_argument("ids", nargs="+")
    for name in ("to-fix", "answered", "deferred", "confirm"):
        sub.choices[name].add_argument("--source")
        sub.choices[name].add_argument("--quote")
    return p


def main() -> int:
    args = parser().parse_args()
    root, agent = project_root(), os.environ.get(AGENT_ENV) or MAIN
    path = issues_file(root)
    if path is None:
        raise SystemExit("no current task: the branch must be task-<id>-... with a folder agent-workspace/tasks/TASK-<id>-*")
    if args.cmd == "check":
        found = commit_problems(root)
        print("\n".join(found) or "no issue stops the commit")
        return 1 if found else 0
    if args.cmd == "reports":
        print("\n".join(str(p) for p in new_reports(root)) or "no report since the last code review")
        return 0
    if args.cmd == "none":
        mark_reported(agent)
        print("recorded: none")
        return 0
    with locked():
        if args.cmd == "reviewed":
            record_review(root, agent, args.what, args.path)
        elif args.cmd == "add":
            if args.size == "small" and not args.reason:
                raise SystemExit("small needs --reason: why no group in reference/issue-size.md applies")
            texts = [one_line(t) for t in (args.issue, args.reason, args.source)]
            print("written " + add_row(path, texts[0], agent, args.size, texts[1], args.by, texts[2]))
            mark_reported(agent)
        else:
            rows = read_rows(path)
            update(rows, args, root)
            write_rows(path, rows)
            print(f"{args.cmd}: {' '.join(args.ids) if args.cmd == 'confirm' else args.id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
