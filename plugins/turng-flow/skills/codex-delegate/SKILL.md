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
| Small fixes right after its own round | Having the brief and the result reviewed with `turng-flow:round-review` |

## 1. Check before each hand-off

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_run.py" check`. It passes only when the Codex CLI is installed, `codex login status` reports a login, and a minimal call answers (an expired plan or used-up quota fails here even when the login looks fine).
It also fails when the disk holding the project has less than 1 GB free:
a full disk stops Codex mid-run and can cut the log short.
If it fails: tell the owner in one line what failed, log it with `codex_run.py skip --reason "<what failed>"`, and do the work with Claude as the turng-flow rules say (a Claude subagent for code, as the work-mode rule says).

## 2. Write the brief

Before writing, run `codex_run.py lessons` and apply what they say.
A brief always states:
- the goal, and the files or folders in scope; files outside it are not touched;
- the project rules that apply (Codex reads `AGENTS.md` and the turng-flow rules itself; name any rule the job is likely to hit);
- "Use pstack: follow `poteto-mode`" (Codex has the pstack plugin), only when the owner chose pstack for this task (recorded in the task's `decisions.tsv`); otherwise leave this line out;
- where Codex runs: on this machine without a runner, then what it cannot do here (for example reach docker) and that Claude will run those steps; through a runner (section 3), then the checks Codex runs itself before it reports the round done;
- for a task: read `HANDOFF.md` first, and update it before reporting the round done;
- do not commit, do not switch branches;
- what to report back: files changed, then a last section headed `ISSUES` with one line per problem, risk, assumption, or gap, or the single line `none`. `codex_run.py` writes these lines to `ISSUES.tsv`; without the section the run counts as failed.

Every brief for code also carries this checklist:
- In the task folder, Codex changes only `HANDOFF.md`, and it never edits another task's folder.
- Every behaviour the owner decided that a user can see gets an entry in the matching feature file of the project's `verify` skill.
- A new drive script prints its results in the same pass/fail format as the existing scripts in its folder.
- Layout values (spacing, sizes, colours) are copied from the approved mock, not chosen.

If the project has `agent-workspace/codex-brief-checklist.md`, read it and add its items to the brief.

## Model and reasoning effort

Before each hand-off, propose a Codex model and a reasoning effort sized to the job, with a one-line reason, and wait for the owner's approval. Pass the approved values to `run` with `--model <model> --effort <effort>`. Never edit `~/.codex/config.toml`: it is shared by every Codex use on the machine. Without the two options, Codex uses the defaults in that file.

## 3. Run

- Reading job: `codex_run.py run --kind read --brief <file>`. Read-only sandbox, allowed in both modes.
- Code: `codex_run.py run --kind write --brief <file> --model <model> --effort <effort>`. Refused unless turng-flow is in work mode.
- Runner: when the project's `CLAUDE.md` names a script that runs Codex in a container, add `--runner <script>` to every write run. Codex then runs in that container without sandbox limits and can run the project's checks itself. Without a runner, Codex runs on this machine in its sandbox.
- Worktree: when the task is in a git worktree, add `--worktree <path>`. Codex works there, and the files changed are read there.
- A small fix right after a round: add `--resume <id>`, where <id> is the
  run id `run` printed for that round. The script resumes that run's Codex
  session, not the most recent one. It refuses when that session has already used more than 250,000 tokens in one run (`RESUME_TOKEN_LIMIT` in `codex_run.py`): start a fresh run whose brief says to read `HANDOFF.md`. A new round of work (new spec, changed decision) starts a fresh run.
Each run appends one row to `agent-workspace/codex-log.tsv` and prints its id.

## 4. Check the result

Codex is not trusted on its own word. After each write run:
- `git status` and the full diff: only files in scope changed, nothing committed;
- run `turng-flow:round-review`, part B;
- run every test and check the task needs (tests, drive scripts,
  screenshots against the mock) before sending anything back.
Then send all defects in one fix brief with `--resume <id>`. For each defect
give the failing command, its output, and the exact expected value or
string, copied from the spec, the mock, or the test; do not ask Codex
to work it out. Never send defects one per run.

## 5. Close the row

After checking, run `codex_run.py note <id> --caught "<defects Claude found, or none>" --lesson "<what the next brief should say, or none>"`.
A lesson is written as an instruction for a future brief, not as a story.

When a task closes, run `codex_run.py stats --task <TASK-xxx>` and record
its output in the task's decisions.tsv. Without `--task` it prints one
line per task, so the owner can see whether later tasks need fewer runs
and fewer Codex tokens than earlier ones.

## Improving over sessions

`codex_run.py lessons` prints the lessons of all rows, newest first, with how often each kind of defect was caught. When the same lesson appears twice, propose to the owner to move it into this skill (via `turng-flow:update-plugin`) instead of repeating it in briefs.
