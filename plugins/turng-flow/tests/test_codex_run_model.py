from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from codex_run import codex_command  # noqa: E402

OUT = Path("out.md")


class CodexCommandTest(unittest.TestCase):
    def test_fresh_run_passes_model_and_effort(self):
        cmd = codex_command("workspace-write", OUT, "brief", model="gpt-x", effort="high")
        self.assertIn(["-m", "gpt-x"], [cmd[i:i + 2] for i in range(len(cmd))])
        self.assertIn('model_reasoning_effort="high"', cmd)

    def test_resume_passes_model_and_effort(self):
        cmd = codex_command("workspace-write", OUT, "brief", session="s-1", model="gpt-x", effort="low")
        self.assertEqual(cmd[:4], ["codex", "exec", "resume", "s-1"])
        self.assertIn("gpt-x", cmd)
        self.assertIn('model_reasoning_effort="low"', cmd)

    def test_without_options_uses_codex_defaults(self):
        cmd = codex_command("read-only", OUT, "brief")
        self.assertNotIn("-m", cmd)
        self.assertFalse(any("model_reasoning_effort" in part for part in cmd))


if __name__ == "__main__":
    unittest.main()
