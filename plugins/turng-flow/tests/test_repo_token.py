"""repo_token.py: one GitHub token for one repository, in two disposable repositories with a fake `gh`."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import repo_token  # noqa: E402

TOKEN = "github_pat_abc123"


class RepoToken(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = mock.patch.dict("os.environ", {"HOME": tmp.name, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                                             "GIT_ASKPASS": "true"})
        env.start()
        self.addCleanup(env.stop)
        self.one, self.two = self.repo("one"), self.repo("two")

    def repo(self, name):
        path = self.home / name
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        repo_token.git(path, "remote", "add", "origin", f"https://github.com/me/{name}.git")
        return path

    def password(self, cwd):
        out = subprocess.run(["git", "credential", "fill"], cwd=cwd, input="protocol=https\nhost=github.com\n\n",
                             capture_output=True, text=True).stdout
        return next((x[9:] for x in out.splitlines() if x.startswith("password=")), "")

    def test_git_uses_the_token_in_its_repository(self):
        repo_token.save(self.one, "me/one", TOKEN)
        self.assertEqual(self.password(self.one), TOKEN)

    def test_git_does_not_use_the_token_in_another_repository(self):
        repo_token.save(self.one, "me/one", TOKEN)
        self.assertEqual(self.password(self.two), "")

    def test_another_repository_has_no_token_for_gh(self):
        repo_token.save(self.one, "me/one", TOKEN)
        with self.assertRaises(repo_token.NoToken):
            repo_token.gh_env(self.two)

    def test_the_login_of_the_machine_is_not_used(self):
        subprocess.run(["git", "config", "--global", "credential.helper",
                        "!f() { echo username=u; echo password=machine; }; f"], check=True)
        repo_token.save(self.one, "me/one", TOKEN)
        self.assertEqual(self.password(self.one), TOKEN)

    def test_a_new_token_replaces_the_old_one(self):
        repo_token.save(self.one, "me/one", TOKEN)
        repo_token.save(self.one, "me/one", TOKEN + "new")
        self.assertEqual(self.password(self.one), TOKEN + "new")

    def test_the_file_is_private(self):
        path = repo_token.save(self.one, "me/one", TOKEN)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_a_classic_token_is_refused(self):
        with self.assertRaises(SystemExit):
            repo_token.save(self.one, "me/one", "ghp_abc123")
        self.assertFalse((self.home / ".config/turng-flow").exists())


if __name__ == "__main__":
    unittest.main()
