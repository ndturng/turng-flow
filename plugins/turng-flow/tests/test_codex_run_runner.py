from pathlib import Path
import sys
import tempfile
import unittest
from argparse import Namespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import codex_run  # noqa: E402


class CodexRunnerTest(unittest.TestCase):
    def test_fresh_without_runner(self):
        command = codex_run.codex_command("workspace-write", Path("out.md"), "brief")
        self.assertEqual(command, ["codex", "exec", "--sandbox", "workspace-write", "-o", "out.md", "brief"])

    def test_resume_without_runner(self):
        command = codex_run.codex_command("workspace-write", Path("out.md"), "brief", session="s-1")
        self.assertEqual(command, ["codex", "exec", "resume", "s-1", "-c", 'sandbox_mode="workspace-write"',
                                   "-o", "out.md", "brief"])

    def test_fresh_with_runner(self):
        command = codex_run.codex_command("workspace-write", Path("out.md"), "brief", model="gpt-x",
                                          runner=Path("script.sh"), worktree=Path("/worktree"))
        self.assertEqual(command, ["script.sh", "/worktree", "exec", "--dangerously-bypass-approvals-and-sandbox",
                                   "-m", "gpt-x", "-o", "out.md", "brief"])

    def test_resume_with_runner(self):
        command = codex_run.codex_command("workspace-write", Path("out.md"), "brief", session="s-1",
                                          effort="high", runner=Path("script.sh"), worktree=Path("/worktree"))
        self.assertEqual(command, ["script.sh", "/worktree", "exec", "resume", "s-1",
                                   "--dangerously-bypass-approvals-and-sandbox", "-c",
                                   'model_reasoning_effort="high"', "-o", "out.md", "brief"])

    def test_runner_refuses_read(self):
        args = Namespace(kind="read", runner="script.sh")
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(codex_run.run(args, Path(temp)), 2)

    def test_resume_refuses_above_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            codex_run.write_rows(root, [self.row("1", "s-1", "1"),
                                        self.row("2", "s-1", str(codex_run.RESUME_TOKEN_LIMIT + 1))])
            with patch.object(codex_run, "current_mode", return_value="work"):
                self.assertEqual(codex_run.run(self.args(root, "1"), root), 2)
            self.assertEqual(len(codex_run.read_rows(root)), 2)

    def test_resume_allows_at_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            codex_run.write_rows(root, [self.row("1", "s-1", str(codex_run.RESUME_TOKEN_LIMIT))])
            completed = Namespace(returncode=0, stdout="session id: s-1", stderr="")
            with (patch.object(codex_run, "current_mode", return_value="work"),
                  patch.object(codex_run, "snapshot", return_value={}),
                  patch.object(codex_run.subprocess, "run", return_value=completed) as call):
                self.assertEqual(codex_run.run(self.args(root, "1"), root), 0)
            self.assertEqual(call.call_args.args[0][:4], ["codex", "exec", "resume", "s-1"])

    def test_resume_allows_below_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            codex_run.write_rows(root, [self.row("1", "s-1", str(codex_run.RESUME_TOKEN_LIMIT - 1))])
            completed = Namespace(returncode=0, stdout="session id: s-1", stderr="")
            with (patch.object(codex_run, "current_mode", return_value="work"),
                  patch.object(codex_run, "snapshot", return_value={}),
                  patch.object(codex_run.subprocess, "run", return_value=completed)):
                self.assertEqual(codex_run.run(self.args(root, "1"), root), 0)

    def test_run_uses_worktree_for_command_and_snapshots(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            worktree = root / "wt"
            worktree.mkdir()
            args = self.args(root, None)
            args.runner = "scripts/runner.sh"
            args.worktree = "wt"
            completed = Namespace(returncode=0, stdout="session id: s-1", stderr="")
            with (patch.object(codex_run, "current_mode", return_value="work"),
                  patch.object(codex_run, "snapshot", return_value={}) as snapshot,
                  patch.object(codex_run.subprocess, "run", return_value=completed) as call):
                self.assertEqual(codex_run.run(args, root), 0)
            command = call.call_args.args[0]
            self.assertEqual(command[:3], [str(root / "scripts/runner.sh"), str(worktree), "exec"])
            self.assertEqual(call.call_args.kwargs["cwd"], worktree)
            self.assertEqual(command[-2], str(worktree / "agent-workspace/codex-runs/pending.md"))
            self.assertEqual(snapshot.call_args_list[0].args[0], worktree)
            self.assertEqual(snapshot.call_args_list[1].args[0], worktree)
            self.assertTrue((root / "agent-workspace/codex-runs/1.md").exists())

    def test_old_log_columns_read(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = codex_run.log_path(root)
            path.parent.mkdir(parents=True)
            path.write_text("id\tdate\tsession\n1\t2026-12-14\ts-1\n", encoding="utf-8")
            row = codex_run.read_rows(root)[0]
            self.assertEqual((row["session"], row["runner"], row["worktree"]), ("s-1", "", ""))

    @staticmethod
    def row(row_id, session, tokens):
        return {"id": row_id, "session": session, "codex_tokens": tokens}

    @staticmethod
    def args(root, resume):
        brief = root / "brief.md"
        brief.write_text("brief", encoding="utf-8")
        return Namespace(kind="write", runner=None, worktree=None, resume=resume, brief=str(brief),
                         task="TASK-064", model=None, effort=None)


if __name__ == "__main__":
    unittest.main()
