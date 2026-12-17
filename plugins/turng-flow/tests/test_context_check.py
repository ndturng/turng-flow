"""context_check.py: one notice per session when the context passes the limit."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "context_check.py"


class ContextCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.transcript = self.root / "session.jsonl"
        self.env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root), PYTHONDONTWRITEBYTECODE="1")
        self.env.pop("TURNG_CONTEXT_LIMIT", None)

    def write(self, *records):
        self.transcript.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")

    def assistant(self, tokens, **extra):
        usage = {"input_tokens": 10, "cache_read_input_tokens": tokens}
        return dict({"type": "assistant", "message": {"usage": usage}}, **extra)

    def run_hook(self, env=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], env=env or self.env, capture_output=True, text=True,
            input=json.dumps({"session_id": "s1", "transcript_path": str(self.transcript)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_below_the_limit_prints_nothing(self):
        self.write(self.assistant(100_000))
        self.assertEqual(self.run_hook(), "")

    def test_above_the_limit_prints_once(self):
        self.write(self.assistant(160_000))
        out = json.loads(self.run_hook())["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "UserPromptSubmit")
        self.assertIn("160k", out["additionalContext"])
        self.assertEqual(self.run_hook(), "")

    def test_a_subagent_message_is_ignored(self):
        self.write(self.assistant(100_000), self.assistant(300_000, isSidechain=True))
        self.assertEqual(self.run_hook(), "")

    def test_a_bad_limit_falls_back_to_the_default(self):
        self.write(self.assistant(160_000))
        self.assertIn("UserPromptSubmit", self.run_hook(dict(self.env, TURNG_CONTEXT_LIMIT="abc")))


if __name__ == "__main__":
    unittest.main()
