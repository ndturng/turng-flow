import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[1]


class CodexModeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.transcript = self.root / "session.jsonl"
        records = [
            {"type": "session_meta", "payload": {"id": "session-1", "cwd": str(self.root)}},
            {"type": "response_item", "timestamp": "2026-12-01T00:00:00Z",
             "payload": {"type": "message", "role": "assistant",
                         "content": [{"type": "output_text", "text": "Create hello.txt"}]}},
        ]
        self.transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
        self.state = self.root / ".turng-flow"

    def select(self, mode):
        return f"[$turng-flow:{mode}-mode]({PLUGIN}/.codex-plugin/skills/{mode}-mode/SKILL.md)"

    def submit(self, prompt, session="session-1"):
        payload = {"prompt": prompt, "cwd": str(self.root), "session_id": session,
                   "transcript_path": str(self.transcript)}
        return subprocess.check_output([sys.executable, "-B", str(PLUGIN / "scripts/codex_mode.py")],
                                       input=json.dumps(payload), cwd=self.root, text=True)

    def test_mention_does_not_switch(self):
        for text in ["What does $work-mode do?", "Explain " + self.select("work")]:
            self.assertEqual(self.submit(text), "")
        self.assertFalse(self.state.exists())

    def test_switches_continue_the_turn(self):
        for mode in ["work", "plan"]:
            response = json.loads(self.submit(self.select(mode)))
            self.assertEqual(response, {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                             "additionalContext": f"turng-flow mode is now: {mode}"}})
            self.assertEqual(json.loads((self.state / "mode.json").read_text())["mode"], mode)

    def test_work_captures_proposal(self):
        self.submit(self.select("work"))
        self.assertIn("Create hello.txt", (self.state / "approved-scope.md").read_text())

    def test_other_session_cannot_supply_proposal(self):
        self.submit(self.select("work"), session="session-2")
        self.assertNotIn("Create hello.txt", (self.state / "approved-scope.md").read_text())
