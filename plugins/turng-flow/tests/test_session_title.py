import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/session_title.py"


class SessionTitleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def git(self, cwd, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=cwd, check=True, capture_output=True)

    def repo(self, name, branch="task-1-demo"):
        path = self.root / name
        path.mkdir()
        self.git(path, "init", "-b", branch)
        self.git(path, "commit", "--allow-empty", "-m", "first")
        return path

    def run_hook(self, stdin):
        run = subprocess.run([sys.executable, "-B", str(SCRIPT)], input=stdin, cwd=self.root,
                             capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return run.stdout

    def title(self, cwd, **fields):
        out = self.run_hook(json.dumps({"source": "startup", "cwd": str(cwd), **fields}))
        return json.loads(out)["hookSpecificOutput"]["sessionTitle"]

    def test_stream_prefix(self):
        self.assertEqual(self.title(self.repo("stream-companion-backend", "task-066-lineup-timeout")),
                         "[stream] task-066-lineup-timeout")

    def test_corp_prefix(self):
        self.assertEqual(self.title(self.repo("corp_accountant")), "[corp] task-1-demo")

    def test_other_repo_uses_folder_name(self):
        self.assertEqual(self.title(self.repo("trader-bot")), "[trader-bot] task-1-demo")

    def test_subfolder_uses_repo_root(self):
        sub = self.repo("corp_accountant") / "backend"
        sub.mkdir()
        self.assertEqual(self.title(sub), "[corp] task-1-demo")

    def test_worktree_uses_main_repo_name_and_own_branch(self):
        repo = self.repo("corp_accountant")
        self.git(repo, "worktree", "add", "-b", "side", str(self.root / "wt"))
        self.assertEqual(self.title(self.root / "wt"), "[corp] side")

    def test_detached_head_gives_prefix_only(self):
        repo = self.repo("corp_accountant")
        self.git(repo, "checkout", "--detach")
        self.assertEqual(self.title(repo), "[corp]")

    def test_no_repo_gives_prefix_only(self):
        folder = self.root / "notes"
        folder.mkdir()
        self.assertEqual(self.title(folder), "[notes]")

    def test_other_sources_are_not_renamed(self):
        repo = self.repo("corp_accountant")
        for source in ("resume", "fork", "clear", "compact"):
            with self.subTest(source=source):
                self.assertEqual(self.run_hook(json.dumps({"source": source, "cwd": str(repo)})), "")

    def test_title_set_by_owner_is_kept(self):
        event = {"source": "startup", "cwd": str(self.repo("corp_accountant")), "session_title": "mine"}
        self.assertEqual(self.run_hook(json.dumps(event)), "")

    def test_bad_input_is_silent(self):
        self.assertEqual(self.run_hook("not json"), "")


if __name__ == "__main__":
    unittest.main()
