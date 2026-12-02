"""Handle an explicit Codex mode selection and let the owner's turn continue."""
import contextlib
import io
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from codex_transcripts import rollout
from mode import set_mode, state_dir

PLUGIN = Path(__file__).resolve().parents[1]


def selected_mode(prompt):
    for mode in ("plan", "work"):
        name = f"{mode}-mode"
        path = PLUGIN / ".codex-plugin" / "skills" / name / "SKILL.md"
        if prompt in (f"[${name}]({path})", f"[$turng-flow:{name}]({path})"):
            return mode
    return None


def main():
    event = json.load(sys.stdin)
    mode = selected_mode(event.get("prompt", "").strip())
    if not mode:
        return
    root = Path(event["cwd"]).resolve()
    os.environ["CLAUDE_PROJECT_DIR"] = str(root)
    if mode == "work":
        scope = ""
        path = event.get("transcript_path")
        if path and Path(path).is_file():
            for msg in rollout(Path(path), {root}):
                if msg["session"] == event["session_id"] and msg["kind"] == "agent":
                    scope = msg["text"]
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        entry = f"Approved by the owner's Codex work-mode selection at {stamp}.\n\n{scope}\n"
        directory = state_dir()
        (directory / "approved-scope.md").write_text(entry, encoding="utf-8")
        with (directory / "approvals.md").open("a", encoding="utf-8") as log:
            log.write(f"\n## {stamp}\n\n{entry}")
    with contextlib.redirect_stdout(io.StringIO()) as status:
        set_mode(mode, "owner command")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                            "additionalContext": status.getvalue().strip()}}))


if __name__ == "__main__":
    main()
