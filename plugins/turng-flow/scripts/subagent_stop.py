"""SubagentStop hook: on a task branch, a subagent records its problems, or none, before it can finish.

It records with issues.py add / issues.py none, or, when it has no shell, with a last section headed ISSUES in
its report, which this hook writes to ISSUES.tsv. Every final message is saved in .turng-flow/issue-gate/reports/
for the reviewer. After MAX_BLOCKS refusals the subagent may finish, and the hook adds a large row that says so.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import issues  # noqa: E402
from mode import project_root  # noqa: E402

MAX_BLOCKS = 3
SCRIPT = Path(__file__).resolve().parent / "issues.py"
SIZES = SCRIPT.parent.parent / "reference/issue-size.md"
REASON = f"""turng-flow: before you finish, record every problem, risk, assumption, or gap you found or left, including \
ones you think are minor. For each one, run this alone, with no backtick in the text:
python3 "{SCRIPT}" add "<issue>" --size large|small --reason "<why it is small>"
The sizes are defined in {SIZES}; when in doubt, use large. If there is nothing to record, run:
python3 "{SCRIPT}" none
If you have no shell, end your report with a section headed ISSUES, one line per problem, or the single line none.
Then write your full report again as your last message: only that message reaches the agent that called you."""


def main() -> None:
    data = json.load(sys.stdin)
    root = project_root()
    agent = str(data.get("agent_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", agent) or issues.task_folder(root) is None:
        return
    gate = issues.gate_dir()
    message = data.get("last_assistant_message") or ""
    with (gate / "reports" / f"{agent}.md").open("a", encoding="utf-8") as fh:
        fh.write(f"{message}\n\n---\n\n")

    reported, blocks = gate / "reported" / agent, gate / "reported" / f"{agent}.blocks"
    if not reported.exists():
        items = issues.report_items(message)
        if items is None:
            count = int(blocks.read_text()) if blocks.exists() else 0
            if count < MAX_BLOCKS:
                blocks.write_text(str(count + 1))
                print(json.dumps({"decision": "block", "reason": REASON}))
                return
            with issues.locked():
                issues.add_row(issues.issues_file(root), f"Subagent {agent} ({data.get('agent_type', '?')}) finished "
                               "without recording its problems or none", agent, "large")
        else:
            issues.record_items(root, items, agent)
    reported.unlink(missing_ok=True)
    blocks.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
