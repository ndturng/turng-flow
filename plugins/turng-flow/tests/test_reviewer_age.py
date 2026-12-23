"""reviewer_age.py: resume a reviewer only while its cache is still warm."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reviewer_age.py"


class ReviewerAge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.folder = (self.root / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo.resolve()))
                       / "session-1/subagents")
        self.folder.mkdir(parents=True)

    def answer(self, agent="a1"):
        env = dict(os.environ, HOME=str(self.root), CLAUDE_PROJECT_DIR=str(self.repo), PYTHONDONTWRITEBYTECODE="1")
        out = subprocess.run([sys.executable, str(SCRIPT), agent], env=env, capture_output=True, text=True, check=True)
        return out.stdout.split(":")[0]

    def record(self, minutes, tail=""):
        stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        (self.folder / "agent-a1.jsonl").write_text(json.dumps({"timestamp": stamp}) + "\n" + tail, encoding="utf-8")

    def test_recent_reviewer_is_resumed(self):
        self.record(2)
        self.assertEqual(self.answer(), "RESUME")

    def test_old_reviewer_is_replaced(self):
        self.record(4)
        self.assertEqual(self.answer(), "NEW")

    def test_missing_transcript_means_new(self):
        self.assertEqual(self.answer(), "NEW")

    def test_broken_last_line_is_skipped(self):
        self.record(2, tail='{"timestamp": ')
        self.assertEqual(self.answer(), "RESUME")


if __name__ == "__main__":
    unittest.main()
