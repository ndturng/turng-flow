"""questions.py and the guard's block on open questions, in a disposable repo on a task branch."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
STAMP = "2026-01-02T03:04"


class Questions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=tmp.name, CODEX_HOME=str(self.root / "codex"), CLAUDE_PROJECT_DIR=str(self.repo),
                        PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1")
        self.run_cmd("git", "init", "-q", "-b", "task-007-example")
        self.run_cmd("git", "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                     "commit", "--allow-empty", "-qm", "base")
        self.task = self.repo / "agent-workspace/tasks/TASK-007-example"
        self.task.mkdir(parents=True)
        directory = self.root / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo))
        directory.mkdir(parents=True)
        (directory / "session.jsonl").write_text(json.dumps({
            "timestamp": STAMP + ":10Z", "type": "user", "origin": {"kind": "human"},
            "message": {"content": "Round the pay to the nearest dong"}}))

    def run_cmd(self, *args, status=0, stdin=None):
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, input=stdin)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout

    def questions(self, *args, status=0):
        return self.run_cmd(sys.executable, SCRIPTS / "questions.py", *args, status=status)

    def guard(self, tool, tool_input):
        return self.run_cmd(sys.executable, SCRIPTS / "guard.py",
                            stdin=json.dumps({"tool_name": tool, "tool_input": tool_input}))

    def test_check_fails_while_a_question_is_open(self):
        self.questions("add", "How to round the pay?")
        self.questions("asked", "Q-01")
        self.assertIn("Q-01\tasked", self.questions("check", status=1))

    def test_answer_rejects_a_quote_the_owner_did_not_write(self):
        self.questions("add", "How to round the pay?")
        out = self.questions("answer", "Q-01", "--source", f"owner:{STAMP}", "--quote", "Round to thousands", status=1)
        self.assertIn("NOT WRITTEN", out)
        self.assertIn("todo", (self.task / "QUESTIONS.tsv").read_text())

    def test_verbatim_answer_closes_the_question(self):
        self.questions("add", "How to round the pay?")
        self.questions("answer", "Q-01", "--source", f"owner:{STAMP}", "--quote", "nearest dong")
        self.questions("check")

    def test_guard_blocks_agent_while_a_question_is_open(self):
        self.questions("add", "How to round the pay?")
        out = json.loads(self.guard("Agent", {"prompt": "x"}))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("Q-01", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_guard_blocks_code_and_spec_edits_but_not_files_outside_the_project(self):
        self.questions("add", "How to round the pay?")
        state = self.repo / ".turng-flow"
        state.mkdir()
        (state / "mode.json").write_text(json.dumps({"mode": "work"}))
        out = json.loads(self.guard("Edit", {"file_path": str(self.repo / "backend/pay.py")}))
        self.assertIn("Q-01", out["hookSpecificOutput"]["permissionDecisionReason"])
        (state / "mode.json").write_text(json.dumps({"mode": "plan"}))
        out = json.loads(self.guard("Edit", {"file_path": str(self.task / "TASK_SPEC.md")}))
        self.assertIn("Q-01", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(self.guard("Edit", {"file_path": str(self.root / "scratch/note.md")}), "")

    def test_guard_allows_agent_without_questions_file(self):
        self.assertEqual(self.guard("Agent", {"prompt": "x"}), "")


if __name__ == "__main__":
    unittest.main()
