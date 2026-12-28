"""Commit and push for the agent (rule 8). A hook blocks `git commit`, `git push` and `gh pr merge` typed directly.

  commit.py docs -m "<message>" [--branch <new-branch>] <paths...>
  commit.py code -m "<message>" [--branch <new-branch>] [--verify-audited] <paths...>
  commit.py push                 push the current branch again, after a push that failed

The first argument is always docs, code or push. A path may be a file or a folder; each changed file under
it is committed, and each must belong to the area named:
docs: rule files, decision logs, design notes, task records. Runs history.py check and check_backlog.py.
      The guard hook requires turng-flow:docs-audit since the owner's last message.
code: everything else. Runs the "check" command of agent-workspace/turng-flow.json (on the whole working
      tree) and commits only when it passes. Files under .claude/skills/verify/ need --verify-audited,
      and the guard hook then requires turng-flow:verify-audit since the owner's last message.
      On a task branch it also refuses while ISSUES.tsv has a row not closed or a small row not confirmed
      by the owner, or a code file differs from what turng-flow:round-review checked.
Every form refuses the default branch; --branch creates a new branch from it. Only the named files are
committed, then the branch is pushed. Pull requests are merged by the owner, or by merge.py while the owner's switch is on.
A task's decisions.tsv is committed even when git ignores it (the pstack logger adds it to info/exclude),
because git status never lists an ignored file.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gitbase import default_branch  # noqa: E402
from guard import kind  # noqa: E402
from issues import commit_problems, unreviewed_code  # noqa: E402
from mode import project_root  # noqa: E402
from questions import task_folder  # noqa: E402

CONFIG = "agent-workspace/turng-flow.json"
DOC_KINDS = {"decision-log", "rules-or-design", "task-record"}
VERIFY = ".claude/skills/verify/"
SCRIPTS = Path(__file__).resolve().parent
TASKS = "agent-workspace/tasks/"
IGNORED_RECORD = "decisions.tsv"


def fail(message: str) -> None:
    sys.exit(f"commit.py: {message}")


def git(root: Path, *args: str) -> str:
    # --literal-pathspecs: a file named "b*.md" is that file, not a pattern that also matches bx.md.
    out = subprocess.run(["git", "--literal-pathspecs", *args], cwd=root, capture_output=True, text=True)
    if out.returncode != 0:
        fail(f"git {' '.join(args)} failed:\n{out.stdout}{out.stderr}")
    return out.stdout.strip()


def parse(argv: list[str]) -> dict:
    if not argv or argv[0] not in ("docs", "code", "push"):
        fail("the first argument must be docs, code or push.\n" + __doc__)
    args = {"area": argv[0], "message": None, "branch": None, "verify_audited": False, "paths": []}
    rest = iter(argv[1:])
    for word in rest:
        if word in ("-m", "--message", "--branch"):
            value = next(rest, None)
            if value is None:
                fail(f"{word} needs a value")
            args["message" if word != "--branch" else "branch"] = value
        elif word == "--verify-audited":
            args["verify_audited"] = True
        elif word.startswith("-"):
            fail(f"unknown option {word}")
        else:
            args["paths"].append(word)
    if args["area"] == "push":
        if args["message"] or args["branch"] or args["paths"] or args["verify_audited"]:
            fail("push takes no other argument")
    elif not args["message"] or not args["paths"]:
        fail(f"{args['area']} needs -m \"<message>\" and at least one path")
    return args


def changed_files(root: Path, paths: list[str]) -> dict[str, str]:
    """Each changed file under paths, mapped to its two-letter git status."""
    specs = []
    for p in paths:
        resolved = (Path.cwd() / p).resolve()
        if not resolved.is_relative_to(root):
            fail(f"{p} is outside the project.")
        specs.append(resolved.relative_to(root).as_posix())
    # -z: names are not quoted or escaped, and no line is stripped (its first character is a status column).
    out = subprocess.run(["git", "--literal-pathspecs", "status", "--porcelain", "-z", "--untracked-files=all",
                          "--no-renames", "--", *specs], cwd=root, capture_output=True, text=True)
    if out.returncode != 0:
        fail(f"git status failed:\n{out.stderr}")
    files = {entry[3:]: entry[:2] for entry in sorted(out.stdout.split("\0")) if len(entry) > 3}
    # git status never lists a file that info/exclude hides, so a task's decisions.tsv would stay out of the commit.
    hidden = subprocess.run(["git", "--literal-pathspecs", "ls-files", "-z", "--others", "--ignored",
                             "--exclude-standard", "--", *specs], cwd=root, capture_output=True, text=True)
    if hidden.returncode != 0:
        fail(f"git ls-files failed:\n{hidden.stderr}")
    for rel in hidden.stdout.split("\0"):
        if rel.startswith(TASKS) and rel.rsplit("/", 1)[-1] == IGNORED_RECORD:
            files[rel] = "??"
    if not files:
        fail(f"nothing to commit under {' '.join(specs)}.")
    nested = [f for f in files if f.endswith("/")]
    if nested:
        fail(f"{', '.join(nested)} is another git repository or worktree; commit inside it, not from here.")
    return files


def check_command(root: Path) -> str:
    try:
        command = json.loads((root / CONFIG).read_text(encoding="utf-8"))["check"].strip()
    except (OSError, ValueError, KeyError, AttributeError):
        command = ""
    if not command or command.startswith("<"):
        fail(f"{CONFIG} has no \"check\" command. Ask the owner which command checks the code, and write it there "
             "in plan mode (it is a rule file).")
    return command


def run_checks(root: Path, area: str) -> None:
    if area == "code":
        commands = [check_command(root)]
    else:
        commands = []
        if (root / "agent-workspace/HISTORY.tsv").exists():
            commands.append(f'python3 "{SCRIPTS / "history.py"}" check')
        if (root / "agent-workspace/BACKLOG.md").exists():
            commands.append(f'python3 "{SCRIPTS / "check_backlog.py"}"')
    for command in commands:
        print(f"commit.py: running {command}", flush=True)
        if subprocess.run(command, shell=True, cwd=root).returncode != 0:
            fail(f"`{command}` failed; nothing was committed. Fix the problems and run commit.py again.")


def check_issue_gate(root: Path, files) -> None:
    """On a task branch: no unsettled or unconfirmed issue, and every code file reviewed as it is now."""
    if task_folder(root) is None or all(f.startswith("agent-workspace/") for f in files):
        return
    found = commit_problems(root)
    if found:
        fail("ISSUES.tsv has rows to settle before a code commit:\n- " + "\n- ".join(found))
    found = unreviewed_code(root, files)
    if found:
        fail("not reviewed, or changed after the review (run turng-flow:round-review, part B): " + ", ".join(found))


def push(root: Path, branch: str) -> None:
    out = subprocess.run(["git", "push", "-u", "origin", branch], cwd=root, capture_output=True, text=True)
    if out.returncode != 0:
        fail(f"the push failed:\n{out.stdout}{out.stderr}\nFix the cause, then run `commit.py push`.")
    print(f"commit.py: pushed {branch}")


def main() -> None:
    args = parse(sys.argv[1:])
    root = project_root().resolve()
    default = default_branch(root)
    if default == "HEAD":
        fail("cannot tell the default branch; run `git remote set-head origin --auto` and try again.")
    branch = git(root, "branch", "--show-current")
    if not branch:
        fail("HEAD is not on a branch.")
    if args["branch"] == default:
        fail(f"--branch must name a new branch, not the default branch {default}.")
    if branch == default and not args["branch"]:
        fail(f"{branch} is the default branch (rule 7). Pass --branch <new-branch> to create a branch and commit there.")
    if branch != default and args["branch"] and args["branch"] != branch:
        fail(f"--branch creates a branch from the default branch; HEAD is already on {branch}.")
    if args["area"] == "push":
        push(root, branch)
        return

    files = changed_files(root, args["paths"])
    for rel in files:
        k = kind(rel)
        if k in ("owner-state", "report"):
            fail(f"{rel} is not a project file that can be committed.")
        if (k in DOC_KINDS) != (args["area"] == "docs"):
            other = "code" if args["area"] == "docs" else "docs"
            fail(f"{rel} is a {k.replace('-', ' ')} file; commit it with `commit.py {other}`, in its own commit "
                 "(rule 7). Name files or narrower folders.")
        if rel.startswith(VERIFY) and not args["verify_audited"]:
            fail(f"{rel} is in {VERIFY}: run turng-flow:verify-audit, then add --verify-audited.")

    if args["area"] == "code":
        check_issue_gate(root, files)
    run_checks(root, args["area"])
    if args["branch"] and args["branch"] != branch:
        git(root, "switch", "-c", args["branch"])
        branch = args["branch"]
    # A deletion already staged (git rm, the old name of git mv) is not on disk, so git add refuses it;
    # git commit -- <files> commits it all the same.
    to_add = [f for f, status in files.items() if status[0] != "D"]
    if to_add:
        git(root, "add", "-f", "--", *to_add)
    git(root, "commit", "-m", args["message"], "--", *files)
    print(git(root, "log", "-1", "--oneline"))
    push(root, branch)


if __name__ == "__main__":
    main()
