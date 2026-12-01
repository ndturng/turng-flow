"""Read main-thread owner messages from local Codex rollouts for a checkout."""
import json
import os
from pathlib import Path

from transcripts import parse_time


def owner_text(block):
    text = block.get("text", "").strip()
    if text.startswith(("# AGENTS.md instructions for ", "<environment_context>",
                        "<permissions instructions>", "<external_codex_apps_",
                        "<turn_aborted>", "<subagent_notification>")):
        return ""
    if text.startswith("# Context from my IDE setup:"):
        # Some clients wrap a human request after the open-file list.
        return text.partition("## My request for Codex:")[2].strip()
    return text


def rollout(path, checkouts):
    with path.open(encoding="utf-8") as stream:
        first = json.loads(next(stream, "{}"))
        meta = first.get("payload", {})
        if (first.get("type") != "session_meta" or not meta.get("id")
                or not meta.get("cwd") or Path(meta["cwd"]).resolve() not in checkouts
                or meta.get("thread_source") not in (None, "user")
                or isinstance(meta.get("source"), dict)):
            return
        for line in stream:
            try:
                rec = json.loads(line)
                if rec.get("type") != "response_item":
                    continue
                msg = rec["payload"]
                if msg.get("type") != "message" or msg.get("role") not in ("assistant", "user"):
                    continue
                owner = msg["role"] == "user"
                pieces = [owner_text(b) if owner else b.get("text", "") for b in msg["content"]
                          if b.get("type") == ("input_text" if owner else "output_text")]
                text = "\n".join(p for p in pieces if p).strip()
                if text:
                    yield {"time": parse_time(rec["timestamp"]), "source": "codex",
                           "session": meta["id"], "kind": "owner" if owner else "agent", "text": text}
            except (ValueError, KeyError, TypeError):
                continue


def events(checkouts):
    roots = {p.resolve() for p in checkouts}
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    for folder in ("sessions", "archived_sessions"):
        for path in (home / folder).rglob("rollout-*.jsonl"):
            try:
                yield from rollout(path, roots)
            except (FileNotFoundError, ValueError):
                continue
