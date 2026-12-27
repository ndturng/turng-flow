"""SessionStart hook: name a new session "[prefix] <current branch>", e.g. "[corp] task-052-names".

Only a session with source "startup" is named; a title the owner already set (claude --name) is kept.
Without a readable branch (no git repository, detached HEAD) the title is "[prefix]". Any failure prints
nothing and exits 0, so this hook never disturbs the start of a session.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

# Repository root folder -> prefix. A repository that is not listed uses its folder name.
PREFIXES = {
    "stream-companion-backend": "stream",
    "corp_accountant": "corp",
}


def git(cwd: Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def repo_root(cwd: Path) -> Path:
    # In a linked worktree the shared .git folder still sits in the main repository, whose name is wanted.
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common and Path(common).name == ".git":
        return Path(common).parent
    return Path(git(cwd, "rev-parse", "--show-toplevel") or cwd)


def title(cwd: Path) -> str:
    name = repo_root(cwd).name
    return f"[{PREFIXES.get(name, name)}] {git(cwd, 'branch', '--show-current')}".strip()


def main() -> None:
    event = json.load(sys.stdin)
    if event.get("source") != "startup" or event.get("session_title"):
        return
    output = {"hookEventName": "SessionStart", "sessionTitle": title(Path(event.get("cwd") or Path.cwd()))}
    print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a missing title is harmless; a hook error at every session start is not
        pass
