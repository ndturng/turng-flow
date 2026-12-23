"""Say whether to resume a reviewer or start a new one (skills turng-flow:docs-audit and turng-flow:verify-audit, step 4).

  reviewer_age.py <agent id>

A subagent's prompt cache lasts 5 minutes. After that, a resumed reviewer loads its whole context again at
full price, which costs more than a new reviewer. The script reads the time of the reviewer's last record in
its transcript and prints RESUME or NEW with the reason. It prints NEW when it cannot tell.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mode import project_root  # noqa: E402
from transcripts import now, parse_time, transcript_dir  # noqa: E402

RESUME_WITHIN_MINUTES = 3  # below the 5-minute cache: resumes after 3.9 minutes already missed it


def last_record(path: Path):
    last = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            last = json.loads(line).get("timestamp") or last
        except (ValueError, AttributeError):
            continue
    return parse_time(last) if last else None


def main() -> None:
    if len(sys.argv) != 2 or not re.fullmatch(r"[A-Za-z0-9_-]+", sys.argv[1]):
        sys.exit(__doc__)
    found = list(transcript_dir(project_root()).glob(f"*/subagents/agent-{sys.argv[1]}.jsonl"))
    last = last_record(found[0]) if len(found) == 1 else None
    if last is None:
        print("NEW: the reviewer's transcript was not found or has no time")
        return
    minutes = (now() - last).total_seconds() / 60
    answer = "RESUME" if minutes <= RESUME_WITHIN_MINUTES else "NEW"
    print(f"{answer}: the reviewer's last record is {minutes:.1f} minutes old (limit {RESUME_WITHIN_MINUTES})")


if __name__ == "__main__":
    main()
