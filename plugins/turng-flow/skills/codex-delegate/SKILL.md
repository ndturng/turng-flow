---
name: codex-delegate
description: Hand work to Codex to save Claude tokens, control it from Claude, and keep a log that improves each hand-off. Use when work mode needs a coding agent, or when a job is mostly reading (long logs, many files) and the main agent only needs the conclusion.
---

# codex-delegate

Codex does the token-heavy work. Claude keeps what needs the owner or the
project's checks. Every hand-off is logged, and the log's lessons shape the next brief.

## Who does what

| Codex | Claude (main agent) |
|---|---|
| Writing code for an approved spec or approved approach | Plan mode, questions to the owner, decision logs, `docs-audit`, `verify-audit` |
| Reading long logs or many files and returning a short ranked conclusion | Running tests and the project's `verify` skill when Codex cannot reach them |
| Small fixes right after its own round | Reading every diff Codex made, and deciding whether it is right |

## 1. Check before each hand-off

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_run.py" check`. It passes only when the Codex CLI is installed, `codex login status` reports a login, and a minimal call answers (an expired plan or used-up quota fails here even when the login looks fine).
If it fails: tell the owner in one line what failed, log it with `codex_run.py skip --reason "<what failed>"`, and do the work with Claude as the turng-flow rules say (`pstack:poteto-agent` for code).

## 2. Write the brief

Before writing, run `codex_run.py lessons` and apply what they say.
A brief always states:
- the goal, and the files or folders in scope; files outside it are not touched;
- the project rules that apply (Codex reads `AGENTS.md` and the turng-flow rules itself; name any rule the job is likely to hit);
- "Use pstack: follow `poteto-mode`" (Codex has the pstack plugin);
- what Codex cannot do on this machine (for example reach docker), and that Claude will run those steps;
- for a task: read `HANDOFF.md` first, and update it before reporting the round done;
- do not commit, do not switch branches;
- what to report back: files changed, and risks it sees.

## 3. Run

- Reading job: `codex_run.py run --kind read --brief <file>`. Read-only sandbox, allowed in both modes.
- Code: `codex_run.py run --kind write --brief <file>`. Refused unless turng-flow is in work mode.
- A small fix right after a round: add `--resume` (same Codex session). A new round of work (new spec, changed decision) starts a fresh run.
Each run appends one row to `agent-workspace/codex-log.tsv` and prints its id.

## 4. Check the result

Codex is not trusted on its own word. After each write run:
- `git status` and the full diff: only files in scope changed, nothing committed;
- read the diff against the brief and the project rules;
- run the tests and checks the task needs.
Send each defect back with `--resume`.

## 5. Close the row

After checking, run `codex_run.py note <id> --caught "<defects Claude found, or none>" --lesson "<what the next brief should say, or none>"`.
A lesson is written as an instruction for a future brief, not as a story.

## Improving over sessions

`codex_run.py lessons` prints the lessons of all rows, newest first, with how often each kind of defect was caught. When the same lesson appears twice, propose to the owner to move it into this skill (via `turng-flow:update-plugin`) instead of repeating it in briefs.
