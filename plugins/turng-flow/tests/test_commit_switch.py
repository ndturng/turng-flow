"""commit.py, switch.py, and the guard's block on direct commits, in a disposable repo with a bare remote."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
GIT_ID = ["-c", "user.name=Test", "-c", "user.email=t@example.invalid"]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "checkout"
        remote = self.root / "remote.git"
        self.env = dict(os.environ, HOME=tmp.name, CODEX_HOME=str(self.root / "codex"),
                        CLAUDE_PROJECT_DIR=str(self.repo), PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="t@example.invalid")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True, env=self.env)
        self.repo.mkdir()
        self.run_cmd("git", "init", "-q", "-b", "main")
        self.run_cmd("git", "remote", "add", "origin", str(remote))
        self.write("agent-workspace/turng-flow.json", json.dumps({"check": "test ! -e fail.flag"}))
        self.run_cmd("git", *GIT_ID, "add", ".")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", "base")
        self.run_cmd("git", "push", "-q", "-u", "origin", "main")
        self.run_cmd("git", "remote", "set-head", "origin", "main")

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_cmd(self, *args, status=0, stdin=None):
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, input=stdin)
        if status is not None:
            self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def script(self, name, *args, status=0):
        return self.run_cmd(sys.executable, SCRIPTS / name, *args, status=status)

    def head(self):
        return self.run_cmd("git", "log", "-1", "--format=%s").strip()


class Commit(Base):
    def test_refuses_the_default_branch_without_branch_option(self):
        self.write("app.py", "x = 1\n")
        out = self.script("commit.py", "code", "-m", "add app", "app.py", status=1)
        self.assertIn("default branch", out)
        self.assertEqual(self.head(), "base")

    def test_failing_check_commits_nothing(self):
        self.write("fail.flag", "")
        self.write("app.py", "x = 1\n")
        out = self.script("commit.py", "code", "-m", "add app", "--branch", "fix-1", "app.py", status=1)
        self.assertIn("nothing was committed", out)
        self.assertEqual(self.head(), "base")

    def test_passing_check_commits_and_pushes(self):
        self.write("app.py", "x = 1\n")
        self.script("commit.py", "code", "-m", "add app", "--branch", "fix-1", "app.py")
        self.assertEqual(self.head(), "add app")
        self.assertIn("add app", self.run_cmd("git", "log", "-1", "--format=%s", "origin/fix-1"))

    def test_code_commit_refuses_a_decision_log(self):
        self.write("agent-workspace/BACKLOG.md", "# Backlog\n")
        out = self.script("commit.py", "code", "-m", "x", "--branch", "fix-1", "agent-workspace/BACKLOG.md", status=1)
        self.assertIn("commit.py docs", out)

    def test_commits_only_the_named_paths(self):
        self.write("app.py", "x = 1\n")
        self.write("other.py", "y = 1\n")
        self.run_cmd("git", "add", "other.py")
        self.script("commit.py", "code", "-m", "add app", "--branch", "fix-1", "app.py")
        changed = self.run_cmd("git", "show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(changed, ["app.py"])


class Switch(Base):
    def setUp(self):
        super().setUp()
        self.run_cmd("git", "switch", "-q", "-c", "task-007-example")
        self.task = "agent-workspace/tasks/TASK-007-example"

    def mode(self):
        return json.loads((self.repo / ".turng-flow/mode.json").read_text())["mode"]

    def commit_all(self):
        self.run_cmd("git", *GIT_ID, "add", ".")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", "docs")

    def test_work_refused_while_the_spec_is_uncommitted(self):
        self.write(f"{self.task}/TASK_SPEC.md", "UI: no change\n")
        out = self.script("switch.py", "work", status=1)
        self.assertIn("uncommitted", out)

    def test_work_refused_without_the_ui_line(self):
        self.write(f"{self.task}/TASK_SPEC.md", "spec\n")
        self.commit_all()
        out = self.script("switch.py", "work", status=1)
        self.assertIn("UI: no change", out)

    def test_work_refused_while_an_issue_is_open(self):
        self.write(f"{self.task}/TASK_SPEC.md", "UI: no change\n")
        self.write(f"{self.task}/ISSUES.tsv", "id\traised\tby\tsource\tissue\tstatus\tevidence\n"
                                              "I-01\t2026-01-01\tagent\tx\tdefect\topen\t\n")
        self.commit_all()
        out = self.script("switch.py", "work", status=1)
        self.assertIn("I-01", out)

    def test_work_switches_when_every_condition_is_met(self):
        self.write(f"{self.task}/TASK_SPEC.md", "UI: no change\n")
        self.commit_all()
        self.script("switch.py", "work")
        self.assertEqual(self.mode(), "work")
        self.assertIn("TASK_SPEC.md at commit", (self.repo / ".turng-flow/approved-scope.md").read_text())

    def test_plan_refused_while_code_is_uncommitted(self):
        self.write(f"{self.task}/TASK_SPEC.md", "UI: no change\n")
        self.commit_all()
        self.script("switch.py", "work")
        self.write("app.py", "x = 1\n")
        self.write(f"{self.task}/HANDOFF.md", "round done\n")
        out = self.script("switch.py", "plan", status=1)
        self.assertIn("uncommitted code: app.py", out)

    def test_blocked_return_is_logged_with_its_reason(self):
        self.write(f"{self.task}/TASK_SPEC.md", "UI: no change\n")
        self.commit_all()
        self.script("switch.py", "work")
        self.write("app.py", "x = 1\n")
        self.script("switch.py", "plan", "--blocked", "owner must pick the rounding")
        self.assertEqual(self.mode(), "plan")
        self.assertIn("agent blocked: owner must pick the rounding", (self.repo / ".turng-flow/mode-log.tsv").read_text())


class Guard(Base):
    def guard(self, command):
        return self.run_cmd(sys.executable, SCRIPTS / "guard.py",
                            stdin=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}))

    def test_direct_commit_is_denied(self):
        self.assertIn("deny", self.guard("git commit -m x"))

    def test_direct_push_is_denied(self):
        self.assertIn("deny", self.guard("cd /x && git push origin b"))

    def test_commit_script_call_passes_with_rm_in_its_message(self):
        self.assertEqual(self.guard(f'cd {self.repo} && python3 "{SCRIPTS}/commit.py" code -m "rm old file" a.py'), "")

    def test_switch_script_call_passes(self):
        self.assertEqual(self.guard(f'python3 "{SCRIPTS}/switch.py" work'), "")

    def test_command_substitution_in_a_script_call_is_checked(self):
        self.assertIn("deny", self.guard(f'python3 "{SCRIPTS}/commit.py" code -m "$(git push)" a.py'))

    def test_calling_mode_py_is_denied(self):
        self.assertIn("deny", self.guard(f'python3 "{SCRIPTS}/mode.py" set work'))

    def test_a_project_script_named_commit_py_is_not_trusted(self):
        self.assertIn("deny", self.guard("python3 commit.py code -m x a.py"))

    def test_a_piped_script_call_is_denied(self):
        self.assertIn("deny", self.guard(f'python3 "{SCRIPTS}/commit.py" docs -m x f | tail -5'))

    def test_a_background_command_after_a_script_call_is_denied(self):
        self.assertIn("deny", self.guard(f'python3 "{SCRIPTS}/commit.py" code -m x a.py & git commit -am y'))

    def test_stderr_to_stdout_in_a_script_call_passes(self):
        self.assertEqual(self.guard(f'python3 "{SCRIPTS}/switch.py" work 2>&1'), "")

    def test_mode_py_in_a_commit_message_passes(self):
        self.assertEqual(self.guard(f'python3 "{SCRIPTS}/commit.py" code -m "fix mode.py set path" a.py'), "")

    def test_merging_a_pull_request_is_denied(self):
        self.assertIn("deny", self.guard("gh pr merge 12 --squash"))

    def test_docs_commit_in_any_shell_spelling_needs_docs_audit(self):
        transcript = self.root / "t.jsonl"
        transcript.write_text(json.dumps({"type": "user", "origin": {"kind": "human"}}) + "\n")
        out = self.run_cmd(sys.executable, SCRIPTS / "guard.py", stdin=json.dumps({
            "tool_name": "Bash", "transcript_path": str(transcript),
            "tool_input": {"command": f'python3 "{SCRIPTS}/commit.py" d"oc"s -m x f # don\'t'}}))
        self.assertIn("turng-flow:docs-audit", out)


class CommitPaths(Base):
    def test_default_branch_given_as_new_branch_is_refused(self):
        self.write("app.py", "x = 1\n")
        out = self.script("commit.py", "code", "-m", "add app", "--branch", "main", "app.py", status=1)
        self.assertIn("default branch", out)
        self.assertEqual(self.head(), "base")

    def test_project_root_as_path_finishes(self):
        self.write("app.py", "x = 1\n")
        self.run_cmd("git", "switch", "-q", "-c", "fix-1")
        self.script("commit.py", "code", "-m", "add app", ".")
        self.assertEqual(self.head(), "add app")

    def test_folder_with_a_decision_log_is_refused_as_code(self):
        self.write("agent-workspace/BACKLOG.md", "# Backlog\n")
        out = self.script("commit.py", "code", "-m", "x", "--branch", "fix-1", "agent-workspace", status=1)
        self.assertIn("decision log", out)

    def test_verify_files_need_the_audit_flag(self):
        self.write(".claude/skills/verify/drive.sh", "echo\n")
        out = self.script("commit.py", "code", "-m", "x", "--branch", "fix-1", ".claude/skills/verify", status=1)
        self.assertIn("--verify-audited", out)

    def track_old_py(self):
        self.write("old.py", "x = 1\n")
        self.run_cmd("git", *GIT_ID, "add", "old.py")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", "track old.py")

    def test_edited_tracked_file_is_committed(self):
        self.track_old_py()
        self.write("old.py", "x = 2\n")
        self.script("commit.py", "code", "-m", "edit", "--branch", "fix-1", "agent-workspace/../old.py")
        self.assertEqual(self.head(), "edit")
        self.assertEqual(self.run_cmd("git", "status", "--porcelain"), "")

    def test_deleted_tracked_file_is_committed(self):
        self.track_old_py()
        (self.repo / "old.py").unlink()
        self.script("commit.py", "code", "-m", "remove", "--branch", "fix-1", "old.py")
        self.assertEqual(self.run_cmd("git", "show", "--name-status", "--format=", "HEAD").split(), ["D", "old.py"])

    def test_renamed_file_is_committed(self):
        self.track_old_py()
        self.run_cmd("git", "mv", "old.py", "new.py")
        self.script("commit.py", "code", "-m", "rename", "--branch", "fix-1", "old.py", "new.py")
        self.assertEqual(self.run_cmd("git", "status", "--porcelain"), "")

    def test_file_name_is_not_a_pattern(self):
        self.write("b*.py", "x = 1\n")
        self.write("bx.py", "x = 1\n")
        self.script("commit.py", "code", "-m", "star", "--branch", "fix-1", "b*.py")
        self.assertEqual(self.run_cmd("git", "show", "--name-only", "--format=", "HEAD").split(), ["b*.py"])

    def test_non_ascii_file_name_is_committed(self):
        self.write("tài liệu.py", "x = 1\n")
        self.script("commit.py", "code", "-m", "add", "--branch", "fix-1", "tài liệu.py")
        self.assertEqual(self.head(), "add")

    def test_push_retries_the_current_branch(self):
        self.run_cmd("git", "switch", "-q", "-c", "fix-1")
        self.write("app.py", "x = 1\n")
        self.run_cmd("git", *GIT_ID, "add", "app.py")
        self.run_cmd("git", *GIT_ID, "commit", "-qm", "local only")
        self.script("commit.py", "push")
        self.assertIn("local only", self.run_cmd("git", "log", "-1", "--format=%s", "origin/fix-1"))


if __name__ == "__main__":
    unittest.main()
