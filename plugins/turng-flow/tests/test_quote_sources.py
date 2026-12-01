"""Exercise the plugin's CLI in a disposable repo, with both history formats."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
DATE = "2026-01-02T03:04:"


class QuoteSources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=tmp.name, CODEX_HOME=str(self.root / "codex"),
                        PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1")
        self.run_cmd("git", "init", "-q")
        self.run_cmd("git", "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                     "commit", "--allow-empty", "-qm", "base")
        self.path = self.repo / "agent-workspace/tasks/test/TASK_SPEC.md"
        self.path.parent.mkdir(parents=True)
        self.sessions = self.root / "codex/sessions"
        self.sessions.mkdir(parents=True)
        self.codex("first", self.repo, ["A question one?", "A", "Q two?", "A"])
        self.codex("overlap", self.repo, ["Other session", "other answer"], start=1)
        self.codex("foreign", self.root, ["X?", "foreign words"])
        self.codex("guardian", self.repo, ["X?", "subagent words"], source={"subagent": {}})
        directory = self.root / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo))
        directory.mkdir(parents=True)
        (directory / "example.jsonl").write_text(json.dumps({
            "timestamp": DATE+"10Z", "type": "user", "origin": {"kind": "human"},
            "message": {"content": "unique Claude answer"}}))
        self.path.write_text('Owner *"A"*\n')

    def codex(self, sid, cwd, words, start=0, source="vscode"):
        records = [{"type": "session_meta", "payload": {"source": source,"id": sid, "cwd": str(cwd)}}]
        for i, word in enumerate(words):
            owner = i % 2 == 1
            records.append({"timestamp": DATE+f"{start+i:02}Z", "type": "response_item", "payload": {
                "type": "message", "role": "user" if owner else "assistant",
                "content": [{"type": "input_text" if owner else "output_text", "text": word}]}})
        (self.sessions / f"rollout-{sid}.jsonl").write_text("\n".join(map(json.dumps, records)))

    def run_cmd(self, *args, status=0):
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stdout+result.stderr)
        return result.stdout

    def check(self, text, status=0):
        self.path.write_text(text)
        return self.run_cmd(sys.executable, SCRIPTS / "check_quotes.py", "--base", "HEAD",
                            str(self.path.relative_to(self.repo)), status=status)

    def messages(self):
        return [json.loads(line) for line in self.run_cmd(sys.executable,
                SCRIPTS / "owner_messages.py").splitlines()]

    def test_both_sources(self):
        self.assertIn("2/2", self.check('*"unique Claude answer"*\n*"other answer"*'))

    def test_ambiguous_and_anchored(self):
        out = self.check('*"A"*', 1)
        self.assertIn("AMBIGUOUS", out)
        refs = re.findall(r"owner-ref=codex/first/[^\s]+", out)
        self.assertEqual(len(refs), 2)
        self.assertIn("2/2", self.check("\n".join(f'*"A"* {ref}' for ref in refs)))
        ctx = self.run_cmd(sys.executable, SCRIPTS / "owner_messages.py", "--before", refs[0])
        self.assertIn("A question one?", ctx)
        self.assertNotIn("Other session", ctx)

    def test_wrong_anchor_and_substring(self):
        self.assertIn("MISSING", self.check('*"A"* owner-ref=codex/foreign/2026-01-02T03:04:01+00:00', 1))
        self.assertIn("MISSING", self.check('*"Clau"*', 1))

    def test_scope_and_injected_text(self):
        self.codex("agent-instructions", self.repo, ["x", "# AGENTS.md instructions for /tmp"])
        self.codex("ide", self.repo, ["x", "# Context from my IDE setup:\nOpen tabs: private\n## My request for Codex:\nActual request"])
        words = [m["text"] for m in self.messages()]
        self.assertIn("Actual request", words)
        self.assertFalse(any(x in " ".join(words) for x in ("foreign words","subagent words","AGENTS.md","private")))

    def test_legacy_consumers_read_only_claude_after_mixed_archive(self):
        self.messages()
        code = ("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                "from owner_messages import owner_messages; "
                "print([m['text'] for m in owner_messages(Path.cwd())])")
        self.assertEqual(self.run_cmd(sys.executable, "-c", code, SCRIPTS).strip(),
                         "['unique Claude answer']")

    def test_archive_dedup(self):
        original = self.messages()
        archived = self.sessions.parent / "archived_sessions"
        archived.mkdir()
        (self.sessions / "rollout-first.jsonl").rename(archived / "rollout-first.jsonl")
        self.assertEqual(original, self.messages())
        (archived / "rollout-first.jsonl").unlink()
        self.assertEqual(original, self.messages())


if __name__ == "__main__":
    unittest.main()
