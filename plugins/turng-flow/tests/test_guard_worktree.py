from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import guard  # noqa: E402


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class GuardWorktreeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo"
        self.root.mkdir()
        git("init", cwd=self.root)
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "init",
            cwd=self.root)

    def test_same_repo_worktree_maps_from_its_root(self):
        worktree = self.root / ".verify" / "wt-task-064"
        worktree.parent.mkdir()
        git("worktree", "add", "--detach", str(worktree), cwd=self.root)
        target = worktree / "agent-workspace" / "BACKLOG.md"
        with patch.object(guard, "project_root", return_value=self.root):
            self.assertEqual(guard.relative(str(target)), "agent-workspace/BACKLOG.md")

    def test_nested_separate_repo_keeps_project_relative_path(self):
        nested = self.root / "other"
        nested.mkdir()
        git("init", cwd=nested)
        target = nested / "agent-workspace" / "BACKLOG.md"
        with patch.object(guard, "project_root", return_value=self.root):
            self.assertEqual(guard.relative(str(target)), "other/agent-workspace/BACKLOG.md")


if __name__ == "__main__":
    unittest.main()
