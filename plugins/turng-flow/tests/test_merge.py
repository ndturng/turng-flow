"""merge.py and its guard, in a disposable repo with a bare remote and a fake `gh` that merges in that remote."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_commit_switch import GIT_ID, SCRIPTS, Base  # noqa: E402

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
home = Path(os.environ["HOME"]); store = home / "gh.json"; remote = home / "remote.git"
s = json.loads(store.read_text())
def save(): store.write_text(json.dumps(s))
def git(*a): return subprocess.run(["git", *a], cwd=remote, check=True, capture_output=True, text=True).stdout.strip()
def opt(name): return a[a.index(name) + 1]
a = sys.argv[1:]
if os.environ.get("GH_TOKEN") != "github_pat_test": sys.exit("fake gh: not the token of this repository")
with (home / "gh.log").open("a") as fh: fh.write(" ".join(a) + "\n")
if a[:2] == ["pr", "list"]:
    print(json.dumps([{"number": int(n), "url": f"https://example.invalid/{n}", "headRefOid": git("rev-parse", p["head"])}
                      for n, p in s["prs"].items() if p["head"] == opt("--head") and p["state"] == "OPEN"]))
elif a[:2] == ["pr", "create"]:
    s["prs"][str(len(s["prs"]) + 1)] = {"head": opt("--head"), "state": "OPEN", "commit": None}; save()
elif a[:2] == ["pr", "view"]:
    if s.get("view_fails"): sys.exit("network down")
    p = s["prs"][a[2]]
    print(json.dumps({"state": p["state"], "mergeCommit": {"oid": p["commit"]} if p["commit"] else None,
                      "headRefOid": git("rev-parse", p["head"]), "baseRefName": "main"}))
elif a[:2] == ["pr", "merge"]:
    p = s["prs"][a[2]]; head = git("rev-parse", p["head"]); main = git("rev-parse", "main")
    if opt("--match-head-commit") != head or s.get("refuse"): sys.exit("head changed")
    tree = git("rev-parse", (s.get("wrong_tree") or head) + "^{tree}")
    p["commit"] = git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit-tree", tree, "-p", main, "-p", head,
                      "-m", f"Merge pull request #{a[2]}")
    git("update-ref", "refs/heads/main", p["commit"]); p["state"] = "MERGED"; save()
elif a[0] == "api" and "/actions/runs?head_sha=" in a[1]:
    # As on GitHub, a run whose only job was skipped or failed quietly can still report success.
    done = all(c["status"] == "completed" for c in s["checks"])
    runs = [{"id": 7, "name": "CI", "status": "completed" if done else "in_progress",
             "conclusion": "success" if done else None}] if s["checks"] else []
    print(json.dumps({"total_count": len(runs), "workflow_runs": runs}))
elif a[0] == "api" and "/actions/runs/7/jobs" in a[1]:
    print(json.dumps({"total_count": len(s["checks"]) + s.get("unseen_jobs", 0), "jobs": s["checks"]}))
elif a[0] == "api" and "/status" in a[1]:
    statuses = s.get("statuses", [])
    print(json.dumps({"total_count": len(statuses), "statuses": statuses}))
else:
    sys.exit("fake gh: unknown call " + " ".join(a))
'''
GREEN = [{"name": "check", "status": "completed", "conclusion": "success"}]
RED = [{"name": "check", "status": "completed", "conclusion": "failure"}]


class Merge(Base):
    def setUp(self):
        super().setUp()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        self.gh_state(prs={}, checks=GREEN)
        (self.root / "token").write_text("github_pat_test\n")
        self.run_cmd("git", "config", "--local", "turng-flow.tokenfile", str(self.root / "token"))
        # The check fails on main only when broken.flag is there, so a merge can break main after a green branch.
        check = 'test ! -e broken.flag || test "$(git branch --show-current)" != main'
        self.write("agent-workspace/turng-flow.json", json.dumps(
            {"check": check, "data_paths": ["db/*"], "revert_keep": ["db/*"]}))
        self.write(".gitignore", ".turng-flow/\n")
        self.write("app.py", "one\n")
        self.save("settings")
        self.run_cmd("git", "push", "-q", "origin", "main")
        self.sessions = self.root / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo.resolve()))
        (self.sessions / "s1/subagents").mkdir(parents=True)
        self.agent("v1", "verify this")
        self.merge("switch", "on")
        self.branch("fix-1", {"app.py": "two\n"})

    def gh_state(self, **changes):
        path = self.root / "gh.json"
        state = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps(state | changes))

    def agent(self, name, prompt):
        (self.sessions / f"s1/subagents/agent-{name}.jsonl").write_text(
            json.dumps({"type": "user", "message": {"content": prompt}}) + "\n")

    def save(self, message):
        self.run_cmd("git", *GIT_ID, "add", ".")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", message)

    def branch(self, name, files):
        self.run_cmd("git", "switch", "-q", "-c", name)
        for rel, text in files.items():
            self.write(rel, text)
        self.save(name)

    def merge(self, *args, agent="", status=0):
        self.env["TURNG_FLOW_AGENT"] = agent
        return self.script("merge.py", *args, status=status)

    def sha(self, ref="HEAD"):
        return self.run_cmd("git", "rev-parse", ref).strip()

    def ready(self, *extra):
        self.merge("ready", "--title", "T")
        self.merge("verdict", "pass", "--commit", self.sha(), "--evidence", "ran the app", *extra, agent="v1")

    def go(self, status=0):
        return self.merge("merge", "--wait", "0", status=status)

    def remote_file(self, rel, ref="main"):
        out = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=self.root / "remote.git", capture_output=True, text=True)
        return out.stdout if out.returncode == 0 else None

    def switch(self):
        return self.merge("status").splitlines()[0]

    def not_merged(self, reason, status=1):
        self.assertIn(reason, self.go(status=status))
        self.assertEqual(self.remote_file("app.py"), "one\n")


class Conditions(Merge):
    def test_merges_when_every_condition_is_met(self):
        self.ready()
        self.go()
        self.assertEqual(self.remote_file("app.py"), "two\n")

    def test_switch_is_off_by_default(self):
        (self.repo / ".turng-flow/auto-merge.json").unlink()
        self.assertIn("is: off", self.switch())

    def test_refused_while_the_switch_is_off(self):
        self.ready()
        self.merge("switch", "off")
        self.not_merged("is: off")

    def test_refused_without_a_verdict(self):
        self.merge("ready", "--title", "T")
        self.not_merged("no verifier verdict")

    def test_refused_when_the_verdict_is_fail(self):
        self.ready()
        self.merge("verdict", "fail", "--commit", self.sha(), "--evidence", "wrong total", agent="v1")
        self.not_merged("wrong total")

    def test_a_new_commit_cancels_the_verdict(self):
        self.ready()
        self.write("other.py", "x\n")
        self.save("more")
        self.merge("ready")
        self.not_merged("no verifier verdict")

    def test_refused_when_ci_failed(self):
        self.ready()
        self.gh_state(checks=RED)
        self.not_merged("is failed")

    def test_refused_when_another_ci_service_failed(self):
        self.ready()
        self.gh_state(statuses=[{"context": "other-ci", "state": "failure"}])
        self.not_merged("other-ci: failure")

    def test_refused_when_not_every_ci_job_could_be_read(self):
        self.ready()
        self.gh_state(unseen_jobs=1)
        self.not_merged("could be read")

    def test_refused_without_a_token_even_when_the_machine_is_logged_in(self):
        self.ready()
        self.run_cmd("git", "config", "--local", "--unset", "turng-flow.tokenfile")
        self.env["GH_TOKEN"] = "github_pat_test"
        self.not_merged("no GitHub token")

    def test_refused_when_no_ci_check_ran(self):
        self.ready()
        self.gh_state(checks=[])
        self.not_merged("no CI check has started", status=2)

    def test_refused_when_ci_is_running(self):
        self.ready()
        self.gh_state(checks=[{"name": "check", "status": "in_progress", "conclusion": None}])
        self.not_merged("is running", status=2)

    def test_a_skipped_check_does_not_count_as_passed(self):
        self.ready()
        self.gh_state(checks=[{"name": "check", "status": "completed", "conclusion": "skipped"}])
        self.not_merged("is failed")

    def test_refused_with_uncommitted_changes(self):
        self.ready()
        self.write("other.py", "x\n")
        self.not_merged("uncommitted")

    def test_refused_when_the_default_branch_moved(self):
        self.ready()
        self.run_cmd("git", "switch", "-q", "main")
        self.write("later.py", "x\n")
        self.save("later")
        self.run_cmd("git", "push", "-q", "origin", "main")
        self.run_cmd("git", "switch", "-q", "fix-1")
        self.not_merged("does not contain the latest main")

    def test_ready_brings_in_the_latest_default_branch(self):
        self.run_cmd("git", "switch", "-q", "main")
        self.write("later.py", "x\n")
        self.save("later")
        self.run_cmd("git", "push", "-q", "origin", "main")
        self.run_cmd("git", "switch", "-q", "fix-1")
        self.ready()
        self.go()
        self.assertEqual((self.remote_file("app.py"), self.remote_file("later.py")), ("two\n", "x\n"))

    def test_ready_stops_on_a_conflict_and_changes_nothing(self):
        self.run_cmd("git", "switch", "-q", "main")
        self.write("app.py", "three\n")
        self.save("later")
        self.run_cmd("git", "push", "-q", "origin", "main")
        self.run_cmd("git", "switch", "-q", "fix-1")
        before = self.sha()
        self.assertIn("app.py", self.merge("ready", "--title", "T", status=1))
        self.assertEqual((self.sha(), self.run_cmd("git", "status", "--porcelain")), (before, ""))

    def test_refused_when_a_database_change_is_not_additive(self):
        self.branch("fix-2", {"db/2.sql": "drop\n"})
        self.ready("--data", "destructive")
        self.not_merged("the owner decides")

    def test_an_additive_database_change_is_merged(self):
        self.branch("fix-2", {"db/2.sql": "add\n"})
        self.ready("--data", "additive")
        self.go()
        self.assertEqual(self.remote_file("db/2.sql"), "add\n")

    def test_settings_changed_by_the_branch_do_not_count(self):
        self.branch("fix-2", {"db/2.sql": "drop\n", "agent-workspace/turng-flow.json": json.dumps(
            {"check": "true", "data_paths": []})})
        self.ready()
        self.not_merged("does not say `additive`")

    def test_refused_when_the_project_has_no_data_paths(self):
        self.run_cmd("git", "switch", "-q", "main")
        self.write("agent-workspace/turng-flow.json", json.dumps({"check": "true"}))
        self.save("old settings")
        self.run_cmd("git", "push", "-q", "origin", "main")
        self.run_cmd("git", "switch", "-q", "fix-1")
        self.ready()
        self.not_merged("data_paths")


class TaskBranch(Merge):
    def setUp(self):
        super().setUp()
        self.task = "agent-workspace/tasks/TASK-007-example"
        self.branch("task-007-example", {f"{self.task}/TASK_SPEC.md": "UI: no change\n"})

    def test_refused_while_an_issue_is_open(self):
        self.write(f"{self.task}/ISSUES.tsv", "id\traised\tby\tsource\tissue\tstatus\tevidence\n"
                                              "I-01\t2026-01-01\tagent\tx\tdefect\topen\t\n")
        self.save("issue")
        self.ready()
        self.not_merged("I-01 is open")

    def test_refused_while_a_question_is_open(self):
        self.script("questions.py", "add", "which rounding?")
        self.save("question")
        self.ready()
        self.not_merged("question Q-01 is open")

    def test_refused_when_the_code_was_not_reviewed(self):
        self.ready()
        self.not_merged("not covered by round-review: app.py")


class Verdict(Merge):
    def verdict(self, agent, commit=None):
        return self.merge("verdict", "pass", "--commit", commit or self.sha(), "--evidence", "x", agent=agent, status=1)

    def test_refused_from_the_main_agent(self):
        self.assertIn("REFUSED", self.verdict(""))

    def test_refused_from_an_agent_that_had_a_brief(self):
        self.agent("c1", "BRIEF: briefs/r1.md\nbuild it")
        self.assertIn("BRIEF", self.verdict("c1"))

    def test_refused_from_an_unknown_agent(self):
        self.assertIn("transcript", self.verdict("nobody"))

    def test_refused_for_another_commit(self):
        self.assertIn("current commit", self.verdict("v1", self.sha("main")))

    def test_a_pass_after_a_fail_on_the_same_commit_is_refused(self):
        self.merge("verdict", "fail", "--commit", self.sha(), "--evidence", "wrong total", agent="v1")
        self.agent("v2", "verify this")
        self.assertIn("already has the verdict fail", self.verdict("v2"))

    def test_a_subagent_cannot_merge(self):
        self.ready()
        self.assertIn("REFUSED", self.merge("merge", agent="v1", status=1))


class AfterTheMerge(Merge):
    def break_main(self, **files):
        self.branch("fix-2", {"broken.flag": "x\n", "db/2.sql": "add\n", "agent-workspace/note.md": "n\n", **files})
        self.ready("--data", "additive")

    def test_a_broken_default_branch_gets_its_code_back(self):
        self.break_main()
        self.assertIn("INCIDENT HANDLED", self.go(status=3))
        self.assertEqual((self.remote_file("app.py"), self.remote_file("broken.flag")), ("one\n", None))

    def test_the_revert_keeps_records_and_database_files(self):
        self.break_main()
        self.go(status=3)
        self.assertEqual((self.remote_file("db/2.sql"), self.remote_file("agent-workspace/note.md")), ("add\n", "n\n"))

    def test_an_incident_turns_the_switch_off(self):
        self.break_main()
        self.go(status=3)
        self.assertIn("is: off (set by incident", self.switch())

    def test_the_revert_waits_for_ci_and_continues_later(self):
        self.break_main()
        fake = self.root / "bin/gh"  # CI turns to "running" right after the first merge
        fake.write_text(FAKE_GH.replace('p["state"] = "MERGED"; save()',
                                        'p["state"] = "MERGED"; s["checks"] = [{"name": "check", "status": "queued", '
                                        '"conclusion": None}]; save()'))
        self.assertIn("waits for CI", self.go(status=2))
        fake.write_text(FAKE_GH)
        self.gh_state(checks=GREEN)
        self.go(status=3)
        self.assertEqual(self.remote_file("app.py"), "one\n")

    def test_the_revert_is_left_to_the_owner_who_turned_the_switch_off(self):
        self.break_main()
        fake = self.root / "bin/gh"
        fake.write_text(FAKE_GH.replace('p["state"] = "MERGED"; save()',
                                        'p["state"] = "MERGED"; s["checks"] = []; save()'))
        self.go(status=2)
        self.merge("switch", "off")
        self.gh_state(checks=GREEN)
        self.assertIn("the owner merges", self.go(status=3))
        self.assertEqual(self.remote_file("app.py"), "two\n")

    def test_different_content_on_the_default_branch_is_an_incident(self):
        self.ready()
        self.gh_state(wrong_tree="main")
        self.assertIn("does not hold exactly the verified content", self.go(status=3))

    def test_an_unconfirmed_merge_turns_the_switch_off(self):
        self.ready()
        self.gh_state(view_fails=True)
        self.assertIn("cannot be confirmed", self.go(status=3))
        self.assertIn("is: off (set by incident", self.switch())

    def test_an_unconfirmed_merge_is_confirmed_by_the_next_run(self):
        self.ready()
        self.gh_state(view_fails=True)
        self.go(status=3)
        self.gh_state(view_fails=False)
        self.assertIn("merged pull request 1", self.go())

    def test_a_merge_that_github_refuses_is_not_an_incident(self):
        self.ready()
        self.gh_state(refuse=True)
        self.not_merged("GitHub did not merge")
        self.assertIn("is: on", self.switch())

    def lag(self, reads):
        """GitHub shows a merged pull request as open for this many reads."""
        old = '    p = s["prs"][a[2]]\n    print('
        self.assertIn(old, FAKE_GH)
        (self.root / "bin/gh").write_text(FAKE_GH.replace(
            old, '    p = s["prs"][a[2]]\n    if s.get("lag"): s["lag"] -= 1; save(); p = p | {"state": "OPEN", "commit": None}\n'
                 '    print('))
        self.gh_state(lag=reads)

    def test_a_merge_that_github_shows_late_is_confirmed(self):
        self.ready()
        self.lag(1)
        self.assertIn("merged pull request 1", self.go())

    def test_an_accepted_merge_that_stays_open_is_unconfirmed(self):
        self.ready()
        self.lag(99)
        self.assertIn("cannot be confirmed", self.go(status=3))
        self.gh_state(lag=0)
        self.assertIn("merged pull request 1", self.go())

    def test_a_refused_revert_stays_an_incident_and_can_be_continued(self):
        self.break_main()
        fake = self.root / "bin/gh"
        fake.write_text(FAKE_GH.replace('or s.get("refuse")', 'or a[2] == "2"'))
        self.assertIn("main is still broken", self.go(status=3))
        fake.write_text(FAKE_GH)
        self.assertIn("INCIDENT HANDLED", self.go(status=3))
        self.assertEqual(self.remote_file("app.py"), "one\n")

    def test_a_pull_request_cannot_change_the_check_or_the_revert_of_itself(self):
        self.break_main(**{"agent-workspace/turng-flow.json": json.dumps(
            {"check": "true", "data_paths": [], "revert_keep": ["*"]})})
        self.assertIn("INCIDENT HANDLED", self.go(status=3))
        self.assertEqual(self.remote_file("app.py"), "one\n")

    def test_refused_when_the_default_branch_moves_and_is_fetched_during_the_check(self):
        self.run_cmd("git", "switch", "-q", "main")
        move = ('if test -e "$HOME/race"; then rm "$HOME/race"; c=$(git -c user.name=T -c user.email=t@example.invalid '
                'commit-tree "origin/main^{tree}" -p origin/main -m other); git push -q origin "$c:refs/heads/main"; '
                'git fetch -q origin +main:refs/remotes/origin/main; fi')
        self.write("agent-workspace/turng-flow.json", json.dumps({"check": move, "data_paths": []}))
        self.save("check that moves main")
        self.run_cmd("git", "push", "-q", "origin", "main")
        self.run_cmd("git", "switch", "-q", "fix-1")
        self.ready()
        (self.root / "race").write_text("")
        self.not_merged("main moved")
        self.assertIn("is: on", self.switch())


class Revert(Merge):
    def setUp(self):
        super().setUp()
        self.ready()
        self.go()

    def test_opens_a_pull_request_and_does_not_merge_it(self):
        self.merge("revert", "1")
        self.assertEqual((self.remote_file("app.py"), self.remote_file("app.py", "revert-pr-1")), ("two\n", "one\n"))

    def test_stops_and_names_the_later_change_of_the_same_code(self):
        self.branch("fix-2", {"app.py": "three\n"})
        self.ready()
        self.go()
        out = self.merge("revert", "1", status=1)
        self.assertIn("app.py", out)
        self.assertIn("Merge pull request #2", out)

    def test_leaves_the_working_copy_and_worktrees_as_they_were(self):
        self.merge("revert", "1")
        self.assertEqual(len(self.run_cmd("git", "worktree", "list").splitlines()), 1)
        self.assertEqual(self.run_cmd("git", "branch", "--show-current").strip(), "main")


class Guard(Merge):
    def guard(self, command, tool="Bash", agent=""):
        tool_input = {"command": command} if tool == "Bash" else {"skill": command}
        out = self.run_cmd(sys.executable, SCRIPTS / "guard.py", stdin=json.dumps(
            {"tool_name": tool, "tool_input": tool_input, "agent_id": agent}))
        return json.loads(out)["hookSpecificOutput"] if out.strip() else {}

    def denied(self, command, tool="Bash"):
        self.assertEqual(self.guard(command, tool).get("permissionDecision"), "deny", command)

    def test_the_agent_cannot_turn_the_switch_on(self):
        self.denied(f'python3 "{SCRIPTS}/merge.py" switch on')

    def test_a_quoted_switch_is_denied(self):
        self.denied(f'python3 "{SCRIPTS}/merge.py" s"wit"ch on')

    def test_writing_the_switch_file_is_denied(self):
        self.denied("python3 -c \"open('.turng-flow/auto-merge.json','w').write('{}')\"")

    def test_the_owner_command_as_a_skill_is_denied(self):
        self.denied("turng-flow:auto-merge", "Skill")

    def test_a_merge_through_the_github_api_is_denied(self):
        self.denied('gh api -X PUT "repos/a/b/pulls/12/merge"')

    def test_reading_a_pull_request_passes(self):
        self.assertEqual(self.guard("gh api repos/a/b/pulls/12"), {})

    def test_the_merge_script_passes(self):
        self.assertEqual(self.guard(f'python3 "{SCRIPTS}/merge.py" merge'), {})

    def test_the_id_of_a_subagent_reaches_the_script(self):
        out = self.guard(f'python3 "{SCRIPTS}/merge.py" verdict pass --commit x --evidence y', agent="v1")
        self.assertIn("TURNG_FLOW_AGENT=v1", out["updatedInput"]["command"])


if __name__ == "__main__":
    unittest.main()
