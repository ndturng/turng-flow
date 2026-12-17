"""UserPromptSubmit hook: tell the agent once per session when the context passes a limit.

The context of a turn is the input, cache read and cache creation tokens of the last
main-conversation assistant message in the transcript. The limit is 150000 tokens, or the
number in TURNG_CONTEXT_LIMIT. The notice blocks nothing.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mode import state_dir  # noqa: E402

DEFAULT_LIMIT = 150_000
KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def limit() -> int:
    try:
        value = int(os.environ.get("TURNG_CONTEXT_LIMIT", ""))
    except ValueError:
        return DEFAULT_LIMIT
    return value if value > 0 else DEFAULT_LIMIT


def last_context(transcript: str) -> int:
    last = 0
    try:
        with open(transcript, encoding="utf-8") as lines:
            for line in lines:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") != "assistant" or rec.get("isSidechain"):
                    continue
                usage = (rec.get("message") or {}).get("usage") or {}
                total = sum(usage.get(key) or 0 for key in KEYS)
                if total:
                    last = total
    except OSError:
        return 0
    return last


def main() -> None:
    data = json.load(sys.stdin)
    session = str(data.get("session_id") or "")
    transcript = data.get("transcript_path")
    if not session or not transcript:
        return
    size, max_size = last_context(transcript), limit()
    if size < max_size:
        return
    marker = state_dir() / f"context-notified-{session}"
    if marker.exists():
        return
    marker.write_text(str(size), encoding="utf-8")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            f"turng-flow: the context of this session is about {size // 1000}k tokens, above the limit of "
            f"{max_size // 1000}k. Finish the small item in progress, write the handoff, and ask the owner to "
            "open a new session (see \"Sessions\" in the working rules). Do not start a new item in this session."),
    }}))


if __name__ == "__main__":
    main()
