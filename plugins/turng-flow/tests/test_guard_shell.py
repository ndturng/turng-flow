from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import guard  # noqa: E402

# Read-only commands that 0.1.19 blocked by mistake.
OLD_FALSE_BLOCKS_FIXED = [
    "cat reports/pkg/changes.patch",
    "ls my-cp.sh",
    "cat rm.log",
    "grep -n 'rm -rf' scripts/cleanup.sh",
    "grep -rn 'cp ' Makefile",
    "git log --oneline | grep 'git commit'",
    "grep 'a > b' f",
    "grep 'foo|rm bar' file.txt",
    "rg \"touch|mkdir\" backend",
    "cat f | grep 'rm'",
    "cat <<'EOF'\nrm x\nEOF",
    "ls tests 2>/dev/null; ls",
    "ls 2>\"/dev/null\"",
]

READS = [
    "cat f 2>&1 | head",
    "ls -la 2>/dev/null",
    "echo x >&2",
    "git --no-pager show --stat abc | head -30",
    "grep -e \"--output\" README.md",
]

WRITES = [
    "echo hi > /tmp/x",
    "grep x f > out",
    "cat a >> b",
    "ls >out",
    "cat /dev/null >&audit.txt",
    "touch /tmp/x",
    "/bin/rm file.txt",
    "/usr/bin/touch file.txt",
    "ls && rm -rf build",
    "find . -name '*.pyc' | xargs rm",
    "sed -i 's/a/b/' f",
    "sed -i.bak 's/a/b/' f",
    "sed -Ei 's/a/b/' file.txt",
    "sed --in-place 's/a/b/' file.txt",
    "git commit -m x",
    "git -c user.name=x commit -m y",
    "git diff --output=audit.txt",
    "bash -c 'rm -rf build'",
    "sh -c \"git commit -m x\"",
    "cat f | tee out",
    "timeout 30 rm x",
    "for f in a; do rm $f; done",
    "(cd a && rm x)",
    "cat $(rm x)",
    "cat f & rm x",
    "rg --pre 'rm' x",
    "cat <<EOF\n$(touch audit.txt)\nEOF",
    "cat > notes.txt <<'EOF'\ntext\nEOF",
    "cat <<'EOF' > notes.txt\ntext\nEOF",
    "cat <<'EOF'\ntext\nEOF\nrm x",
]

# Known false blocks this version keeps: a write word inside quotes after a command that is not grep or rg,
# and a heredoc without a quoted delimiter, whose body the shell expands.
REMAINING_FALSE_BLOCKS = [
    "cat 'a;rm x'",
    "cat <<EOF\nrm x\nEOF",
]

# Writes the check does not see. The owner accepted them: the hook is a reminder, not a security check.
ACCEPTED_MISSES = [
    "python3 -c \"open('x', 'w')\"",
    "cat $(python3 w.py)",
]


class WriteSignTest(unittest.TestCase):
    def test_old_false_blocks_are_fixed(self):
        for command in OLD_FALSE_BLOCKS_FIXED:
            with self.subTest(command=command):
                self.assertIsNone(guard.write_sign(command))

    def test_read_only_commands_show_no_write(self):
        for command in READS:
            with self.subTest(command=command):
                self.assertIsNone(guard.write_sign(command))

    def test_writing_commands_show_a_write(self):
        for command in WRITES:
            with self.subTest(command=command):
                self.assertIsNotNone(guard.write_sign(command))

    def test_known_false_blocks_remain(self):
        for command in REMAINING_FALSE_BLOCKS:
            with self.subTest(command=command):
                self.assertIsNotNone(guard.write_sign(command))

    def test_accepted_misses_pass(self):
        for command in ACCEPTED_MISSES:
            with self.subTest(command=command):
                self.assertIsNone(guard.write_sign(command))

    def test_sign_names_the_matched_text(self):
        self.assertEqual(guard.write_sign("ls && rm -rf build"), "`rm`")


def run_main(command: str, mode: str) -> str:
    out = io.StringIO()
    stdin = io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}))
    with patch.object(guard, "current_mode", return_value=mode), patch.object(sys, "stdin", stdin), \
            redirect_stdout(out):
        try:
            guard.main()
        except SystemExit:
            pass
    return out.getvalue()


class HeredocTextInWorkModeTest(unittest.TestCase):
    def test_names_in_a_quoted_heredoc_body_are_not_checked(self):
        command = "cat > /tmp/n.txt <<'EOF'\nsee .turng-flow/mode.json and AGENTS.md\nEOF"
        self.assertEqual(run_main(command, "work"), "")

    def test_the_heredoc_target_is_still_checked(self):
        self.assertIn("deny", run_main("cat > AGENTS.md <<'EOF'\ntext\nEOF", "work"))


if __name__ == "__main__":
    unittest.main()
