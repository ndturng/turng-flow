"""issues.py, the SubagentStop hook, and the gates in guard.py, commit.py, switch.py and codex_run.py."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import codex_run  # noqa: E402
import issues  # noqa: E402
from test_commit_switch import GIT_ID, SCRIPTS, Base  # noqa: E402

STAMP = "2026-01-02T03:04"
WORDS = ("--source", f"owner:{STAMP}", "--quote", "fix it now")
BRIEF = "agent-workspace/tasks/TASK-007-example/briefs/r1.md"


class Task(Base):
    def setUp(self):
        super().setUp()
        self.run_cmd("git", "switch", "-q", "-c", "task-007-example")
        self.task = "agent-workspace/tasks/TASK-007-example"
        self.write(f"{self.task}/TASK_SPEC.md", "UI: no change\n")
        self.write(f"{self.task}/HANDOFF.md", "handoff\n")
        self.write(BRIEF, "build it\n")
        self.write(".gitignore", ".turng-flow/\nlogs/\n")
        self.run_cmd("git", *GIT_ID, "add", ".")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", "docs")
        self.sessions = self.root / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo.resolve()))
        (self.sessions / "s1/subagents").mkdir(parents=True)
        (self.sessions / "s1.jsonl").write_text(json.dumps({
            "timestamp": STAMP + ":10Z", "type": "user", "origin": {"kind": "human"},
            "message": {"content": "ok, fix it now"}}) + "\n")

    def agent(self, name, prompt):
        (self.sessions / f"s1/subagents/agent-{name}.jsonl").write_text(
            json.dumps({"type": "attachment"}) + "\n"
            + json.dumps({"type": "user", "message": {"content": prompt}}) + "\n")

    def issues(self, *args, agent="", status=0):
        self.env["TURNG_FLOW_AGENT"] = agent
        return self.script("issues.py", *args, status=status)

    def rows(self):
        return issues.read_rows(self.repo / self.task / "ISSUES.tsv")

    def hook(self, script, **data):
        out = self.run_cmd(sys.executable, SCRIPTS / script, stdin=json.dumps(data))
        return json.loads(out) if out.strip() else {}

    def guard(self, tool, agent="", **tool_input):
        out = self.hook("guard.py", tool_name=tool, tool_input=tool_input, agent_id=agent,
                        transcript_path=str(self.sessions / "s1.jsonl"))
        return out.get("hookSpecificOutput", {})

    def stop(self, agent="a1", message="done"):
        return self.hook("subagent_stop.py", agent_id=agent, agent_type="general-purpose",
                         last_assistant_message=message)

    def work_mode(self):
        self.write(".turng-flow/mode.json", json.dumps({"mode": "work", "set_at": "2026-01-01T00:00:00+00:00"}))

    def commit_code(self, status=0):
        return self.script("commit.py", "code", "-m", "add app", "app.py", status=status)


class Log(Task):
    def test_row_carries_the_id_of_the_calling_agent(self):
        self.issues("add", "slow query", "--size", "large", agent="a1")
        self.assertEqual(self.rows()[0]["agent"], "a1")

    def test_small_needs_a_reason(self):
        self.assertIn("--reason", self.issues("add", "typo", "--size", "small", status=1))

    def test_parallel_writers_lose_no_row(self):
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda n: self.issues("add", f"issue {n}", "--size", "large"), range(16)))
        self.assertEqual(len({r["id"] for r in self.rows()}), 16)

    def test_old_file_keeps_its_rows_and_gains_the_columns(self):
        self.write(f"{self.task}/ISSUES.tsv", "\t".join(issues.OLD_COLUMNS) + "\nI-07\td\tagent\ts\told\tfixed\tabc\n")
        self.issues("add", "new", "--size", "large")
        self.assertEqual([(r["id"], r["issue"]) for r in self.rows()], [("I-07", "old"), ("I-08", "new")])

    def test_old_closed_row_does_not_stop_a_commit(self):
        self.write(f"{self.task}/ISSUES.tsv", "\t".join(issues.OLD_COLUMNS) + "\nI-07\td\tagent\ts\told\tfixed\tabc\n")
        self.issues("check")

    def test_large_row_needs_the_owners_words_before_a_fix(self):
        self.issues("add", "x", "--size", "large")
        self.assertIn("owner's words", self.issues("to-fix", "I-01", status=1))

    def test_invented_owner_words_are_refused(self):
        self.issues("add", "x", "--size", "large")
        out = self.issues("to-fix", "I-01", "--source", f"owner:{STAMP}", "--quote", "leave it for later", status=1)
        self.assertIn("NOT WRITTEN", out)

    def test_fixed_needs_an_existing_test(self):
        self.issues("add", "x", "--size", "small", "--reason", "wording")
        self.assertIn("evidence must", self.issues("fixed", "I-01", "--evidence", "test:nope.py", status=1))

    def test_fixed_small_row_still_waits_for_the_owner(self):
        self.write("test_app.py", "")
        self.issues("add", "x", "--size", "small", "--reason", "wording")
        self.issues("fixed", "I-01", "--evidence", "test:test_app.py")
        self.assertIn("not confirmed", self.issues("check", status=1))

    def test_confirmed_small_row_is_settled(self):
        self.write("test_app.py", "")
        self.issues("add", "x", "--size", "small", "--reason", "wording")
        self.issues("fixed", "I-01", "--evidence", "test:test_app.py")
        self.issues("confirm", "I-01", *WORDS)
        self.issues("check")

    def test_large_row_cannot_be_confirmed_in_a_list(self):
        self.issues("add", "x", "--size", "large")
        self.assertIn("is large", self.issues("confirm", "I-01", *WORDS, status=1))


class Stop(Task):
    def test_subagent_that_recorded_nothing_is_blocked(self):
        self.assertEqual(self.stop()["decision"], "block")

    def test_subagent_that_recorded_none_finishes(self):
        self.issues("none", agent="a1")
        self.assertEqual(self.stop(), {})

    def test_record_of_one_subagent_does_not_release_another(self):
        self.issues("none", agent="a1")
        self.assertEqual(self.stop("a2")["decision"], "block")

    def test_resumed_subagent_must_record_again(self):
        self.issues("none", agent="a1")
        self.stop()
        self.assertEqual(self.stop()["decision"], "block")

    def test_issues_section_is_written_to_the_log(self):
        self.stop(message="Report.\n\n## ISSUES\n- slow query\n- no test for x\n")
        self.assertEqual([r["issue"] for r in self.rows()], ["slow query", "no test for x"])

    def test_fourth_stop_is_allowed_and_leaves_a_large_row(self):
        for _ in range(3):
            self.assertEqual(self.stop()["decision"], "block")
        self.assertEqual(self.stop(), {})
        self.assertEqual([(r["size"], r["status"]) for r in self.rows()], [("large", "open")])

    def test_report_written_before_the_block_is_kept(self):
        self.stop(message="full report")
        self.assertIn("full report", (self.repo / ".turng-flow/issue-gate/reports/a1.md").read_text())

    def test_no_gate_outside_a_task_branch(self):
        self.run_cmd("git", "switch", "-q", "main")
        self.assertEqual(self.stop(), {})


class Hooks(Task):
    def test_agent_id_reaches_the_script(self):
        out = self.guard("Bash", agent="a1", command=f'python3 "{SCRIPTS}/issues.py" add "a; b" --size large')
        self.env.pop("TURNG_FLOW_AGENT", None)
        self.run_cmd("bash", "-c", out["updatedInput"]["command"])
        self.assertEqual(self.rows()[0]["agent"], "a1")

    def test_second_command_beside_the_script_is_denied(self):
        out = self.guard("Bash", agent="a1", command=f'python3 "{SCRIPTS}/issues.py" none; echo x')
        self.assertEqual(out["permissionDecision"], "deny")

    def test_agent_id_cannot_be_set_by_the_command(self):
        out = self.guard("Bash", command=f'TURNG_FLOW_AGENT=a1 python3 "{SCRIPTS}/issues.py" reviewed code')
        self.assertEqual(out["permissionDecision"], "deny")

    def test_editing_the_log_by_hand_is_denied(self):
        out = self.guard("Edit", file_path=str(self.repo / self.task / "ISSUES.tsv"))
        self.assertEqual(out["permissionDecision"], "deny")

    def test_subagent_without_a_brief_cannot_edit_code(self):
        self.work_mode()
        self.agent("a1", "write app.py")
        out = self.guard("Edit", agent="a1", file_path=str(self.repo / "app.py"))
        self.assertIn("no brief", out["permissionDecisionReason"])

    def test_subagent_without_a_brief_cannot_redirect_into_code(self):
        self.work_mode()
        self.agent("a1", "write app.py")
        self.assertIn("no brief", self.guard("Bash", agent="a1", command="echo 1 > app.py")["permissionDecisionReason"])

    def test_subagent_without_a_brief_can_write_an_ignored_file(self):
        self.work_mode()
        self.agent("a1", "run the tests")
        self.assertEqual(self.guard("Bash", agent="a1", command="pytest > logs/out.txt"), {})

    def test_unreviewed_brief_does_not_allow_code(self):
        self.work_mode()
        self.agent("a1", f"BRIEF: {BRIEF}\nwrite it")
        out = self.guard("Edit", agent="a1", file_path=str(self.repo / "app.py"))
        self.assertIn("has not been reviewed", out["permissionDecisionReason"])

    def test_reviewed_brief_allows_code(self):
        self.work_mode()
        self.agent("r1", "review")
        self.issues("reviewed", "brief", BRIEF, agent="r1")
        self.agent("a1", f"BRIEF: {BRIEF}\nwrite it")
        self.assertEqual(self.guard("Edit", agent="a1", file_path=str(self.repo / "app.py")), {})

    def test_brief_changed_after_its_review_does_not_allow_code(self):
        self.work_mode()
        self.agent("r1", "review")
        self.issues("reviewed", "brief", BRIEF, agent="r1")
        self.write(BRIEF, "build it another way\n")
        self.agent("a1", f"BRIEF: {BRIEF}\nwrite it")
        out = self.guard("Edit", agent="a1", file_path=str(self.repo / "app.py"))
        self.assertIn("has not been reviewed", out["permissionDecisionReason"])


class Gates(Task):
    def test_commit_refused_without_a_code_review(self):
        self.write("app.py", "x = 1\n")
        self.assertIn("not reviewed", self.commit_code(status=1))

    def test_reviewed_code_is_committed(self):
        self.write("app.py", "x = 1\n")
        self.agent("r1", "review")
        self.issues("reviewed", "code", agent="r1")
        self.commit_code()
        self.assertEqual(self.head(), "add app")

    def test_code_changed_after_the_review_is_refused(self):
        self.write("app.py", "x = 1\n")
        self.agent("r1", "review")
        self.issues("reviewed", "code", agent="r1")
        self.write("app.py", "x = 2\n")
        self.assertIn("not reviewed", self.commit_code(status=1))

    def test_commit_refused_while_a_row_is_open(self):
        self.write("app.py", "x = 1\n")
        self.agent("r1", "review")
        self.issues("reviewed", "code", agent="r1")
        self.issues("add", "x", "--size", "large")
        self.assertIn("I-01 is open", self.commit_code(status=1))

    def test_main_agent_cannot_record_a_review(self):
        self.assertIn("REFUSED", self.issues("reviewed", "code", status=1))

    def test_coding_agent_cannot_review(self):
        self.agent("a1", f"BRIEF: {BRIEF}\nwrite it")
        self.assertIn("REFUSED", self.issues("reviewed", "code", agent="a1", status=1))

    def test_to_fix_row_does_not_stop_the_switch_to_work(self):
        self.issues("add", "x", "--size", "large")
        self.issues("to-fix", "I-01", *WORDS)
        self.run_cmd("git", *GIT_ID, "add", ".")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", "docs")
        self.script("switch.py", "work")

    def test_plan_allowed_with_uncommitted_code_when_a_row_waits_for_the_owner(self):
        self.work_mode()
        self.write("app.py", "x = 1\n")
        self.issues("add", "x", "--size", "large")
        self.script("switch.py", "plan")


class Codex(unittest.TestCase):
    def run_codex(self, report, brief="fix I-01", resume="1", reviewed=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "brief.md").write_text(brief, encoding="utf-8")
        codex_run.write_rows(root, [{"id": "1", "session": "s-1", "codex_tokens": "1"}])
        args = Namespace(kind="write", runner=None, worktree=None, resume=resume, brief=str(root / "brief.md"),
                         task="TASK-007", model=None, effort=None)
        with (patch.object(codex_run, "current_mode", return_value="work"),
              patch.object(codex_run, "snapshot", return_value={}),
              patch.object(codex_run.issues, "task_folder", return_value=root),
              patch.object(codex_run.issues, "brief_reviewed", return_value=reviewed),
              patch.object(codex_run.issues, "record_items", return_value=["I-02"]) as record,
              patch.object(codex_run.subprocess, "run",
                           return_value=Namespace(returncode=0, stdout=report, stderr=""))):
            return codex_run.run(args, root), record

    def test_report_items_go_to_the_log(self):
        _, record = self.run_codex("done\n\nISSUES\n- slow query\n")
        self.assertEqual(record.call_args.args[1:], (["slow query"], "codex-2"))

    def test_report_without_the_section_fails_the_run(self):
        self.assertEqual(self.run_codex("done")[0], 1)

    def test_unreviewed_brief_is_refused(self):
        self.assertEqual(self.run_codex("", brief="build it", resume=None)[0], 2)


if __name__ == "__main__":
    unittest.main()
