"""Merge pull requests for the agent, only while the owner's auto-merge switch is on (skill turng-flow:merge-pr).

  merge.py switch on|off|status     called only by the owner's /turng-flow:auto-merge
  merge.py status                   the switch, and a merge that is not finished
  merge.py ready [--title "<t>"] [--body "<text>"]
                                    bring in the default branch, push, open the pull request, list what is missing
  merge.py verdict pass|fail --commit <sha> [--data additive|destructive] --evidence "<text>"
                                    recorded by the verifier subagent only
  merge.py merge [--wait <minutes>] merge the current branch, check the default branch, revert a merge that broke it
  merge.py revert <number>          open a pull request that reverts a merged one; it does not merge it

A merge that was cut off is kept in .turng-flow/merge-pending.json; `merge.py merge` finishes it first.
The settings "check", "data_paths" and "revert_keep" are read from the default branch, so a pull request cannot
change the settings that judge it. "data_paths" must be there; use [] for a project with no database.
Every GitHub call goes through `gh`, with the token of this repository only (repo_token.py). Needs git 2.38 or newer.
"""
from __future__ import annotations

import argparse
import fcntl
import fnmatch
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gitbase import default_branch  # noqa: E402
from issues import MAIN, agent_brief, agent_transcript, commit_problems, unreviewed_code  # noqa: E402
from issues import AGENT_ENV  # noqa: E402
from mode import project_root, state_dir  # noqa: E402
from questions import open_questions, task_folder  # noqa: E402
from repo_token import NoToken, gh_env  # noqa: E402

CONFIG = "agent-workspace/turng-flow.json"
RECORDS = "agent-workspace/*"
OWNER = "owner command"
INCIDENT = "incident"
POLL_SECONDS = 15
CONFIRM_TRIES, CONFIRM_SECONDS = 4, 2


class Unknown(Exception):
    """A state that could not be read. It never counts as passed."""


def fail(message: str, code: int = 1) -> None:
    print(f"merge.py: {message}")
    sys.exit(code)


def run(cwd: Path, *cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def git(cwd: Path, *args: str) -> str:
    out = run(cwd, "git", *args)
    if out.returncode != 0:
        raise Unknown(f"git {' '.join(args)} failed: {(out.stdout + out.stderr).strip()}")
    return out.stdout.strip()


def git_ok(cwd: Path, *args: str) -> bool:
    return run(cwd, "git", *args).returncode == 0


def paths(cwd: Path, *args: str) -> list[str]:
    out = run(cwd, "git", *args)
    if out.returncode != 0:
        raise Unknown(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return [p for p in out.stdout.split("\0") if p]


def gh(cwd: Path, *args: str) -> str:
    try:
        out = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, env=gh_env(cwd))
    except NoToken as error:
        raise Unknown(str(error)) from None
    except FileNotFoundError:
        raise Unknown("the GitHub command line tool `gh` is not installed") from None
    if out.returncode != 0:
        raise Unknown(f"gh {' '.join(args[:3])} failed: {(out.stdout + out.stderr).strip()}")
    return out.stdout.strip()


def gh_json(cwd: Path, *args: str):
    text = gh(cwd, *args)
    try:
        return json.loads(text)
    except ValueError:
        raise Unknown(f"gh {' '.join(args[:3])} did not print JSON") from None


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


# State in .turng-flow/

def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data) + "\n", encoding="utf-8")
    temp.replace(path)


def switch_state(d: Path) -> dict:
    return read_json(d / "auto-merge.json")


def is_on(d: Path) -> bool:
    return switch_state(d).get("on") is True


def switch_line(d: Path) -> str:
    state = switch_state(d)
    line = f"turng-flow auto-merge is: {'on' if is_on(d) else 'off'}"
    return line + (f" (set by {state.get('set_by')} at {state.get('set_at')})" if state else "")


def log(d: Path, pr, kind: str, head: str, result: str, note: str = "") -> None:
    path = d / "merge-log.tsv"
    if not path.exists():
        path.write_text("time\tpr\tkind\thead\tresult\tnote\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\t".join([now(), str(pr), kind, head, result, " ".join(note.split())]) + "\n")


def set_switch(d: Path, on: bool, by: str) -> None:
    write_json(d / "auto-merge.json", {"on": on, "set_at": now(), "set_by": by})
    log(d, "-", "switch", "-", "on" if on else "off", by)


def pending_file(d: Path) -> Path:
    return d / "merge-pending.json"


def settings(root: Path, base: str) -> dict:
    out = run(root, "git", "show", f"{base}:{CONFIG}")
    try:
        data = json.loads(out.stdout) if out.returncode == 0 else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def string_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


# Conditions of a merge

def verdict_for(d: Path, commit: str) -> dict | None:
    path = d / "merge-verdicts.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return next((v for v in map(json.loads, reversed(lines)) if v["commit"] == commit), None)


def ci_state(root: Path, sha: str) -> tuple[str, str]:
    """("passed" | "running" | "failed" | "none", detail) of the checks on exactly this commit.
    A fine-grained token cannot read GitHub's Checks API, so GitHub Actions is read directly: each run and each of
    its jobs, because a run with a skipped job still reports success. Commit statuses cover other CI services."""
    api = "repos/{owner}/{repo}"
    listed = gh_json(root, "api", f"{api}/actions/runs?head_sha={sha}&per_page=100")
    statuses = gh_json(root, "api", f"{api}/commits/{sha}/status?per_page=100")
    try:
        found, total = list(listed["workflow_runs"]), listed["total_count"] + statuses["total_count"]
        for workflow in listed["workflow_runs"]:
            jobs = gh_json(root, "api", f"{api}/actions/runs/{workflow['id']}/jobs?per_page=100")
            found += jobs["jobs"]
            total += jobs["total_count"]
        checks = [(c["name"], c["conclusion"] if c["status"] == "completed" else "running") for c in found]
        checks += [(s["context"], "running" if s["state"] == "pending" else s["state"]) for s in statuses["statuses"]]
    except (KeyError, TypeError):
        raise Unknown("GitHub's answer about the CI checks has an unexpected form") from None
    if total != len(checks):
        raise Unknown(f"only {len(checks)} of {total} CI checks could be read")
    bad = [f"{name}: {state}" for name, state in checks if state not in ("success", "running")]
    if bad:
        return "failed", ", ".join(bad)
    waiting = [name for name, state in checks if state == "running"]
    if waiting:
        return "running", ", ".join(waiting)
    return ("passed", "") if checks else ("none", "no CI check has started")


def wait_ci(root: Path, sha: str, minutes: float) -> tuple[str, str]:
    until = time.monotonic() + minutes * 60
    while True:
        state = ci_state(root, sha)
        left = until - time.monotonic()
        if state[0] in ("passed", "failed") or left <= 0:
            return state
        time.sleep(min(POLL_SECONDS, left))


def open_pr(root: Path, branch: str, base: str) -> dict | None:
    found = gh_json(root, "pr", "list", "--head", branch, "--base", base, "--state", "open",
                    "--json", "number,headRefOid,url")
    return found[0] if found else None


def local_problems(root: Path, d: Path, branch: str, default: str) -> list[str]:
    """Everything that can be checked without GitHub. The caller has fetched the default branch and the branch."""
    base, head, found = f"origin/{default}", git(root, "rev-parse", "HEAD"), []
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        found.append("there are uncommitted changes")
    if run(root, "git", "rev-parse", f"origin/{branch}").stdout.strip() != head:
        found.append("the last commit is not pushed (merge.py ready pushes it)")
    if not git_ok(root, "merge-base", "--is-ancestor", base, "HEAD"):
        found.append(f"the branch does not contain the latest {default} (run merge.py ready)")
    found += [f"question {q} is open" for q in open_questions(root)]
    changed = paths(root, "diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD")
    if task_folder(root):
        found += commit_problems(root)
        found += [f"not covered by round-review: {f}" for f in unreviewed_code(root, changed)]
    config = settings(root, base)
    if not str(config.get("check") or "").strip() or str(config.get("check")).startswith("<"):
        found.append(f"{CONFIG} on {default} has no \"check\" command")
    if not string_list(config.get("data_paths")) or not string_list(config.get("revert_keep", [])):
        found.append(f"{CONFIG} on {default} needs \"data_paths\" (a list; [] for no database), and \"revert_keep\" "
                     "must be a list")
        return found
    verdict = verdict_for(d, head)
    if verdict is None:
        found.append(f"no verifier verdict for commit {head[:12]}")
    elif verdict["result"] != "pass":
        found.append(f"the verifier's verdict is fail: {verdict['evidence'][:200]}")
    else:
        data_files = [f for f in changed if matches(f, config["data_paths"])]
        if data_files and verdict.get("data") != "additive":
            found.append(f"the verdict does not say `additive` for {', '.join(data_files)}; when existing data is deleted "
                         "or changed, the owner decides")
    return found


def current_branch(root: Path) -> tuple[str, str]:
    default = default_branch(root)
    branch = git(root, "branch", "--show-current")
    if default == "HEAD" or not branch:
        fail("cannot tell the current or the default branch.")
    return branch, default


def fetch(root: Path, *branches: str) -> None:
    for branch in branches:
        git(root, "fetch", "--quiet", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")


def run_check(root: Path, command: str) -> bool:
    print(f"merge.py: running {command}", flush=True)
    return subprocess.run(command, shell=True, cwd=root).returncode == 0


# Commands

def ready(root: Path, d: Path, title: str | None, body: str) -> None:
    require_on(d)
    branch, default = current_branch(root)
    if branch == default:
        fail(f"{branch} is the default branch; run this on the branch of the pull request.")
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        fail("there are uncommitted changes; commit them with commit.py first.")
    fetch(root, default)
    if not git_ok(root, "merge-base", "--is-ancestor", f"origin/{default}", "HEAD"):
        merged = run(root, "git", "merge", "--no-edit", f"origin/{default}")
        if merged.returncode != 0:
            conflicts = paths(root, "diff", "--name-only", "-z", "--diff-filter=U")
            run(root, "git", "merge", "--abort")
            fail(f"{default} conflicts with this branch in: {', '.join(conflicts) or merged.stderr.strip()}. Nothing was "
                 "changed. Resolve it as a normal code round.")
        print(f"merge.py: brought the latest {default} into {branch}")
    git(root, "push", "-u", "origin", branch)
    fetch(root, branch)
    pr = open_pr(root, branch, default)
    if pr is None:
        if not title:
            fail("there is no pull request yet; run merge.py ready again with --title and --body.")
        gh(root, "pr", "create", "--base", default, "--head", branch, "--title", title, "--body", body)
        pr = open_pr(root, branch, default)
        if pr is None:
            raise Unknown("the new pull request cannot be read back")
    print(f"merge.py: pull request {pr['number']} {pr['url']}\ncommit {git(root, 'rev-parse', 'HEAD')}")
    missing = local_problems(root, d, branch, default)
    print("still missing:\n- " + "\n- ".join(missing) if missing else "nothing is missing except CI; run merge.py merge")


def record_verdict(root: Path, d: Path, args, agent: str) -> None:
    if agent == MAIN:
        fail("REFUSED: only the verifier subagent records a verdict, not the main agent.")
    transcript = agent_transcript(root, agent)
    if transcript is None:
        fail("REFUSED: the transcript of this subagent cannot be found, so it cannot be told whether it wrote code.")
    if agent_brief(transcript):
        fail("REFUSED: this subagent was given a BRIEF to write code; a new subagent must verify.")
    head = git(root, "rev-parse", "HEAD")
    if args.commit != head:
        fail(f"REFUSED: the current commit is {head}; verify that one and pass its full id.")
    if not args.evidence.strip():
        fail("REFUSED: --evidence is empty.")
    earlier = verdict_for(d, head)
    if args.result == "pass" and earlier and earlier["result"] == "fail":
        fail(f"REFUSED: {head[:12]} already has the verdict fail. Fix the finding in a new commit; when the finding is "
             "wrong, the owner merges the pull request.")
    record = {"result": args.result, "commit": head, "data": args.data, "evidence": args.evidence, "agent": agent,
              "time": now()}
    with (d / "merge-verdicts.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"recorded the verdict {args.result} for {head[:12]}")


def require_on(d: Path) -> None:
    if not is_on(d):
        fail(f"{switch_line(d)}. Only the owner turns it on, with /turng-flow:auto-merge on. Give the owner the pull "
             "request link to merge.")


def merge(root: Path, d: Path, minutes: float) -> None:
    if pending_file(d).exists():
        resume(root, d, minutes)
        return
    require_on(d)
    branch, default = current_branch(root)
    if branch == default:
        fail(f"{branch} is the default branch.")
    fetch(root, default, branch)
    known = git(root, "rev-parse", f"origin/{default}")
    found = local_problems(root, d, branch, default)
    head = git(root, "rev-parse", "HEAD")
    pr = open_pr(root, branch, default)
    if pr is None:
        found.append("there is no open pull request (run merge.py ready)")
    elif pr["headRefOid"] != head:
        found.append("the pull request does not show the last commit yet")
    if found:
        fail("not merged. Still missing:\n- " + "\n- ".join(found))
    state, detail = wait_ci(root, head, minutes)
    if state != "passed":
        fail(f"not merged. CI on {head[:12]} is {state}: {detail}", 2 if state in ("running", "none") else 1)
    # A check that cannot pass on this machine would look like a broken merge afterwards.
    if not run_check(root, settings(root, known)["check"]):
        fail("not merged. The project's check command fails on this branch.")
    send_merge(root, d, {"kind": "merge", "pr": pr["number"], "branch": branch, "default": default, "head": head,
                         "wait": minutes, "base": known, "rules": known})


def send_merge(root: Path, d: Path, p: dict) -> None:
    """Ask GitHub for the merge, then confirm it. The pending file is written first: after a cut-off, the next
    run reads from GitHub what happened. p["base"] is the default branch as it was before the conditions were
    checked; p["rules"] is the commit whose settings judge the merge, so a pull request cannot change them."""
    fetch(root, p["default"])
    if git(root, "rev-parse", f"origin/{p['default']}") != p["base"]:
        again = "ready" if p["kind"] == "merge" else "merge"
        fail(f"not merged. {p['default']} moved while the conditions were checked; run merge.py {again} again.")
    p["stage"] = "merging"
    if p["kind"] == "merge" and not is_on(d):
        fail("not merged. The switch was turned off in the meantime.")
    write_json(pending_file(d), p)
    sent = None
    try:
        gh(root, "pr", "merge", str(p["pr"]), "--merge", "--match-head-commit", p["head"])
        p["accepted"] = True
        write_json(pending_file(d), p)
    except Unknown as error:  # it may still have merged; confirm reads the real state
        sent = str(error)
    confirm(root, d, p, sent)


def view_merge(root: Path, number) -> dict:
    """The state of the pull request. GitHub can still show OPEN shortly after a merge, so OPEN is read again."""
    for left in reversed(range(CONFIRM_TRIES)):
        view = gh_json(root, "pr", "view", str(number), "--json", "state,mergeCommit,headRefOid,baseRefName")
        if view.get("state") != "OPEN" or not left:
            return view
        time.sleep(CONFIRM_SECONDS)


def not_merged(d: Path, p: dict, reason: str) -> None:
    log(d, p["pr"], p["kind"], p["head"], "not merged", reason)
    if p.get("incident"):
        write_json(pending_file(d), p["incident"])
        fail(f"INCIDENT: {p['default']} is still broken: GitHub did not merge the revert, pull request {p['pr']}: {reason}\n"
             "Report this to the owner first. `merge.py merge` tries the revert again.", 3)
    pending_file(d).unlink(missing_ok=True)
    fail(f"GitHub did not merge pull request {p['pr']}: {reason}")


def unconfirmed(d: Path, p: dict, reason: str) -> None:
    if is_on(d):
        set_switch(d, False, INCIDENT)
    log(d, p["pr"], p["kind"], p["head"], "unconfirmed", reason)
    fail(f"INCIDENT: the result of merging pull request {p['pr']} cannot be confirmed: {reason}\nThe auto-merge switch "
         "is off. Report this to the owner first. `merge.py merge` tries to confirm it again.", 3)


def confirm(root: Path, d: Path, p: dict, sent: str | None = None) -> None:
    default, base = p["default"], f"origin/{p['default']}"
    try:
        view = view_merge(root, p["pr"])
        if view.get("state") == "OPEN" and p.get("accepted"):
            raise Unknown("GitHub accepted the merge but still shows the pull request as open")
        if view.get("state") in ("OPEN", "CLOSED"):
            not_merged(d, p, sent or view["state"])
        commit = (view.get("mergeCommit") or {}).get("oid")
        if view.get("state") != "MERGED" or not commit:
            raise Unknown(f"GitHub reports {view.get('state')} without a merge commit")
        fetch(root, default)
        if not git_ok(root, "merge-base", "--is-ancestor", commit, base):
            raise Unknown(f"{default} does not contain the merge commit {commit[:12]}")
        same = git(root, "rev-parse", f"{commit}^{{tree}}") == git(root, "rev-parse", f"{p['head']}^{{tree}}")
        git(root, "switch", "--quiet", default)
        git(root, "merge", "--ff-only", "--quiet", base)
    except Unknown as error:
        unconfirmed(d, p, str(error))
    p |= {"stage": "checking", "merge": commit}
    write_json(pending_file(d), p)
    problem = None
    if not same:
        problem = f"{default} does not hold exactly the verified content"
    elif not run_check(root, settings(root, p.get("rules", base)).get("check") or "false"):
        problem = f"the check command fails on {default} after the merge"
    if problem is None:
        pending_file(d).unlink(missing_ok=True)
        log(d, p["pr"], p["kind"], p["head"], "ok", commit)
        if p["kind"] == "revert":
            fail(f"INCIDENT HANDLED: pull request {p['of']} was reverted by {p['pr']}, and the check passes on {default}. "
                 "The auto-merge switch is off. Report this to the owner first.", 3)
        print(f"merge.py: merged pull request {p['pr']} as {commit[:12]}; the check passes on {default}.\n"
              f"To revert it: merge.py revert {p['pr']}")
        return
    if is_on(d):
        set_switch(d, False, INCIDENT)
    log(d, p["pr"], p["kind"], p["head"], "broken", problem)
    print(f"merge.py: INCIDENT: {problem} (pull request {p['pr']}). The auto-merge switch is off.", flush=True)
    if p["kind"] == "revert":
        pending_file(d).unlink(missing_ok=True)
        fail(f"{default} is still broken after the revert, so the cause may be elsewhere. Report this to the owner first.", 3)
    p["stage"] = "reverting"
    write_json(pending_file(d), p)
    revert_incident(root, d, p, p.get("wait", 8))


def resume(root: Path, d: Path, minutes: float) -> None:
    p = read_json(pending_file(d))
    if not {"kind", "pr", "head", "default", "stage"} <= p.keys():
        fail("INCIDENT: merge-pending.json cannot be read. Report this to the owner.", 3)
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        fail(f"the merge of pull request {p['pr']} is not finished, and there are uncommitted changes; commit them first.")
    print(f"merge.py: finishing the merge of pull request {p['pr']} (stage: {p['stage']})", flush=True)
    if p["stage"] == "reverting":
        revert_incident(root, d, p, minutes)
    else:
        confirm(root, d, p | {"wait": minutes})


# Revert

class CannotRevert(Exception):
    pass


def build_revert(root: Path, default: str, number, commit: str, keep: list[str]) -> tuple[str, str, bool]:
    """Commit the revert on branch revert-pr-<number>, in a temporary worktree. Returns the branch, its commit, and
    whether its code equals the code before the merge."""
    base, branch = f"origin/{default}", f"revert-pr-{number}"
    before = f"{commit}^1"
    if git_ok(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
        if git(root, "rev-parse", f"{branch}^") != git(root, "rev-parse", base):
            raise CannotRevert(f"the branch {branch} already exists and is not built on the latest {default}")
    else:
        with tempfile.TemporaryDirectory(prefix="turng-flow-revert-") as folder:
            tree = Path(folder) / "tree"
            git(root, "worktree", "add", "--quiet", "--detach", str(tree), base)
            try:
                run(tree, "git", "revert", "--no-commit", "-m", "1", commit)
                touched = {*paths(tree, "diff", "--name-only", "-z", "--no-renames", "HEAD"),
                           *paths(tree, "diff", "--name-only", "-z", "--diff-filter=U")}
                for path in sorted(p for p in touched if matches(p, keep)):
                    if git_ok(tree, "cat-file", "-e", f"HEAD:{path}"):
                        git(tree, "--literal-pathspecs", "checkout", "HEAD", "--", path)
                    else:
                        git(tree, "--literal-pathspecs", "rm", "--quiet", "-f", "--", path)
                conflicts = sorted(set(paths(tree, "diff", "--name-only", "-z", "--diff-filter=U")))
                if conflicts:
                    later = git(root, "--literal-pathspecs", "log", "--first-parent", "--format=%h %s",
                                f"{commit}..{base}", "--", *conflicts)
                    raise CannotRevert(f"later changes touched the same code: {', '.join(conflicts)}\n{later}")
                if git_ok(tree, "diff", "--quiet", "HEAD"):
                    raise CannotRevert("nothing is left to revert")
                git(tree, "commit", "--quiet", "-m", f"Revert pull request #{number}")
                git(root, "branch", branch, git(tree, "rev-parse", "HEAD"))
            finally:
                run(root, "git", "worktree", "remove", "--force", str(tree))
    differs = [f for f in paths(root, "diff", "--name-only", "-z", "--no-renames", before, branch) if not matches(f, keep)]
    return branch, git(root, "rev-parse", branch), not differs


def publish_revert(root: Path, default: str, number, commit: str, rules: str) -> tuple[dict, str, str, bool]:
    keep = [RECORDS, *settings(root, rules).get("revert_keep", [])]
    branch, head, equal = build_revert(root, default, number, commit, keep)
    git(root, "push", "-u", "origin", branch)
    pr = open_pr(root, branch, default)
    if pr is None:
        gh(root, "pr", "create", "--base", default, "--head", branch, "--title", f"Revert pull request #{number}",
           "--body", f"Reverts the code of #{number}. Records and the paths in revert_keep stay.")
        pr = open_pr(root, branch, default)
    if pr is None:
        raise Unknown("the pull request of the revert cannot be read back")
    return pr, branch, head, equal


def revert_incident(root: Path, d: Path, p: dict, minutes: float) -> None:
    default, number = p["default"], p["pr"]

    def stop(reason: str) -> None:
        pending_file(d).unlink(missing_ok=True)
        log(d, number, "revert", p["head"], "stopped", reason)
        fail(f"{default} is broken and pull request {number} was NOT reverted: {reason}\nReport this to the owner first.", 3)

    try:
        fetch(root, default)
        known = git(root, "rev-parse", f"origin/{default}")
        rules = p.get("rules", known)
        pr, branch, head, equal = publish_revert(root, default, number, p["merge"], rules)
        if not equal:
            stop(f"the revert {pr['url']} is not equal to the code before the merge, so it needs a verifier")
        if switch_state(d).get("set_by") == OWNER and not is_on(d):
            stop(f"the owner turned the switch off; the owner merges {pr['url']}")
        state, detail = wait_ci(root, head, minutes)
    except CannotRevert as error:
        stop(str(error))
    except Unknown as error:
        fail(f"{default} is broken and the revert of pull request {number} is not finished: {error}\nReport this to the "
             "owner first. `merge.py merge` continues it.", 3)
    if state == "failed":
        stop(f"CI failed on the revert {pr['url']}: {detail}")
    if state != "passed":
        fail(f"the revert {pr['url']} waits for CI ({state}: {detail}). Run merge.py merge to continue.", 2)
    send_merge(root, d, {"kind": "revert", "of": number, "pr": pr["number"], "branch": branch, "default": default,
                         "head": head, "base": known, "rules": rules, "incident": p})


def revert(root: Path, d: Path, number: int) -> None:
    if pending_file(d).exists():
        fail("a merge is not finished; run merge.py merge first.")
    default = default_branch(root)
    fetch(root, default)
    view = gh_json(root, "pr", "view", str(number), "--json", "state,mergeCommit,headRefOid,baseRefName")
    commit = (view.get("mergeCommit") or {}).get("oid")
    if view.get("state") != "MERGED" or not commit or not git_ok(root, "merge-base", "--is-ancestor", commit, f"origin/{default}"):
        fail(f"pull request {number} is not merged into {default}.")
    if not git_ok(root, "rev-parse", "--verify", "--quiet", f"{commit}^2"):
        fail(f"pull request {number} was not merged with a merge commit; revert it by hand.")
    try:
        pr, branch, _, equal = publish_revert(root, default, number, commit, f"origin/{default}")
    except CannotRevert as error:
        fail(f"cannot revert pull request {number}: {error}\nPropose a fix, or a revert of the whole chain.")
    log(d, number, "revert", "-", "opened", pr["url"])
    print(f"merge.py: opened {pr['url']} on branch {branch}. Its code {'equals' if equal else 'does not equal'} the code "
          "before the merge. It goes through \"Before the merge\" of turng-flow:merge-pr; when the switch is off, the owner "
          "merges it.")


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="cmd", required=True)
    sub.add_parser("switch").add_argument("value", nargs="?", default="status", choices=["on", "off", "status"])
    sub.add_parser("status")
    r = sub.add_parser("ready")
    r.add_argument("--title")
    r.add_argument("--body", default="")
    v = sub.add_parser("verdict")
    v.add_argument("result", choices=["pass", "fail"])
    v.add_argument("--commit", required=True)
    v.add_argument("--data", choices=["additive", "destructive"])
    v.add_argument("--evidence", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--wait", type=float, default=8, help="minutes to wait for CI")
    sub.add_parser("revert").add_argument("number", type=int)
    return top


def main() -> None:
    args = parser().parse_args()
    root, d = project_root().resolve(), state_dir()
    agent = os.environ.get(AGENT_ENV) or MAIN
    if args.cmd == "switch":
        if args.value != "status":
            set_switch(d, args.value == "on", OWNER)
        print(switch_line(d))
        return
    if args.cmd == "status":
        print(switch_line(d))
        if pending_file(d).exists():
            p = read_json(pending_file(d))
            print(f"The merge of pull request {p.get('pr')} is not finished (stage: {p.get('stage')}): run merge.py merge.")
        return
    if args.cmd != "verdict" and agent != MAIN:
        fail("REFUSED: a subagent may only record a verdict.")
    with (d / "merge.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fail("another merge.py is running.")
        try:
            if args.cmd == "ready":
                ready(root, d, args.title, args.body)
            elif args.cmd == "verdict":
                record_verdict(root, d, args, agent)
            elif args.cmd == "merge":
                merge(root, d, args.wait)
            else:
                revert(root, d, args.number)
        except Unknown as error:
            fail(str(error))


if __name__ == "__main__":
    main()
