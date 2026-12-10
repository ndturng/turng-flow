"""Copies of the documents a docs-audit reviewer checked, so the recheck sees only the lines changed since
(skill turng-flow:docs-audit, steps 3 and 4). A script does the copy because plan mode blocks shell copies.

  docs_snapshot.py save   copy each file in scope to .turng-flow/reports/docs-audit/<same relative path>
  docs_snapshot.py diff   print the lines changed since the last save, with line numbers of the current file

Scope: agent-workspace/BACKLOG.md, agent-workspace/HISTORY.tsv and agent-workspace/tasks/**/TASK_SPEC.md that
differ from the default branch or are not yet tracked.
"""
from __future__ import annotations

import difflib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gitbase import default_branch  # noqa: E402
from mode import project_root  # noqa: E402

PATHS = ["agent-workspace/BACKLOG.md", "agent-workspace/HISTORY.tsv", "agent-workspace/tasks/*/TASK_SPEC.md"]


def git_lines(root: Path, *args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return [line for line in out.stdout.splitlines() if line]


def in_scope(root: Path) -> list[str]:
    changed = git_lines(root, "diff", "--name-only", default_branch(root), "--", *PATHS)
    untracked = git_lines(root, "ls-files", "--others", "--exclude-standard", "--", *PATHS)
    return sorted(p for p in set(changed + untracked) if (root / p).is_file())


def copy_dir(root: Path) -> Path:
    return root / ".turng-flow" / "reports" / "docs-audit"


def save(root: Path) -> int:
    files = in_scope(root)
    for rel in files:
        target = copy_dir(root) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / rel).read_bytes())
    print("saved: " + (" ".join(files) or "nothing in scope"))
    return 0


def diff(root: Path) -> int:
    for rel in in_scope(root):
        saved = copy_dir(root) / rel
        old = saved.read_text(encoding="utf-8").splitlines() if saved.is_file() else []
        new = (root / rel).read_text(encoding="utf-8").splitlines()
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            for line in old[i1:i2]:
                print(f"{rel} removed: {line}")
            for n in range(j1, j2):
                print(f"{rel}:{n + 1}: {new[n]}")
    return 0


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("save", "diff"):
        print(__doc__)
        return 2
    root = project_root()
    return save(root) if sys.argv[1] == "save" else diff(root)


if __name__ == "__main__":
    sys.exit(main())
