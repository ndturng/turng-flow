---
name: task-record
description: Keep the record of how a task (TASK-xxx) was done, so a later session can look it up. Use when starting, continuing, or finishing a task ("TASK-039", "task 39", "start task N", "continue task N"), including while pstack:poteto-mode or another playbook leads the work; when asked how a task or an earlier session was done; when asked to record, trace, or review past task work; and when handing over a pull request. Runs alongside pstack:poteto-mode and does not replace it.
---

# Task record

pstack keeps no lasting record inside the repository (transcripts live outside it, and `decisions.tsv` is not committed by default). This skill keeps that record in the repository. Commits and pull requests cover the rest; this skill adds no other files.

## Folder

`agent-workspace/tasks/TASK-<id>-<short-name>/`, created when the task starts:

| File | Content | When |
|---|---|---|
| `TASK_SPEC.md` | The owner's requirements, the questions asked, the owner's answers, the scope limits, the session plan (one row per session: milestone, goal, the file that holds its result, the check that ends it, and the owner's approval) | Before handing out work or writing code, in plan mode. Record exactly what the owner decided, with no added interpretation. If the owner decides something new while in work mode, stop and ask the owner to run `/turng-flow:plan-mode` before updating it. |
| `decisions.tsv` | One decision per row, in the format of the skill `pstack:show-me-your-work` (use `scripts/log.sh` inside that skill's folder, not in this plugin) | As it happens: the approach chosen, work handed out, changes of direction, verification, the agent's own mistakes. When a session ends, a row with `phase` set to `session-done` names the session and the commit. When a row is wrong, add a new row with `phase` set to `correction` whose `decision` names the `ts` of the row it replaces; never edit an old row. |
| `ISSUES.tsv` | One row per issue, written only with `scripts/issues.py`. Columns: `id`, `raised`, `by`, `source`, `issue`, `status` (`open`, `to-fix`, `fixed`, `answered`, `deferred`), `evidence`, `agent` (the id of the agent that reported it, filled in by the script), `size` (`large` or `small`), `size_reason`, `confirmed` (the time and the owner's words). Never delete a row. | As soon as an issue appears: an owner question or request not yet answered, a defect, a debt, anything not covered or not yet checked, a reviewer finding. |
| `briefs/` | The briefs given to coding agents, one file per round | Before each hand-off; checked by `turng-flow:round-review`. |
| `HANDOFF.md` | What a new coding subagent needs so that it does not read code it does not need or repeat a mistake: the files and code that matter (`path:line`, one sentence each); what is done, in which commits; decisions dropped or changed (old, new, `H-xxxx`), so the old one is not followed; defects met and how to avoid them; how to run the checks; work left. Current state only: remove what no longer holds; the history stays in `decisions.tsv`. It also carries the session handoff in the form the working rules give under "Sessions" (milestone done, results with evidence or "not checked", next step, files to read). The first line reads: "Written by the previous session. A result with evidence can be trusted; check what is marked not checked. When something here contradicts what you find, read the spec, the history log and the code again, and correct this file from what you find." | The coding subagent, at the end of each round, before it reports done; the main agent, at the end of each session. The main agent reads the part on dropped or changed decisions and checks it against `HISTORY.tsv`. |
| `QUESTIONS.tsv` | One row per question the agent plans to ask the owner. Columns: `id` (`Q-01`, ...), `added` (date), `question`, `status` (`todo`, `asked`, `answered`, `dropped`), `time` (of the owner's answer), `answer` (the owner's verbatim words, or the reason it was dropped). Questions the owner raises, defects and debts stay in `ISSUES.tsv`. | Before the first question of a series; written only with `scripts/questions.py`. |
| `verify/` | `README.md` (how to run, results, what is not covered) and the scripts that set up this task's test state | When verification is done. Do not leave scripts in a temporary scratchpad. Scripts that the project's `verify` skill keeps in another location stay there; `README.md` gives their paths. |

## Rules

- Before setting up a test environment, or when the owner asks how an earlier task or session was done: first read `agent-workspace/tasks/TASK-<earlier task>-*/verify/README.md` and `decisions.tsv`. Read those folders before searching containers or old transcripts, and do not answer "there is none" before reading them.
- State every claim at the level of its evidence: separate "I ran it" from "an agent reported it". Every test count says who ran it.
- Anything not covered (cannot be checked, not yet checked) is written in `verify/README.md` and as a row in `ISSUES.tsv`.
- The task's verification requirements win over older notes. If a note (in a skill, a CLAUDE.md, or another document) contradicts a clear requirement of the task, follow the task and report that the note is outdated.
- At the end of the task, `turng-flow:docs-audit` with `TASK_CLOSE` set to `yes` checks `decisions.tsv` and `ISSUES.tsv` against the transcripts of the sessions that worked on the task (`~/.claude/projects/<project path with every non-alphanumeric character as "-">/<session>.jsonl`). Do not run a separate check. Record corrections as new rows in `decisions.tsv` and as new or updated rows in `ISSUES.tsv`.
- Commit `TASK_SPEC.md` and task records only with `commit.py docs` (rule 8). Task records go in commits separate from code, on the task's branch (rule 7). In the report, say what was written where and what is still uncommitted.
- **Handing over a pull request:** if a push fails because this machine has no GitHub access (no `gh`, credential helper, or SSH key), stop retrying. Put the push command, the pull request title, and the description directly in the chat as copyable blocks, not in a file. When the owner says it is merged, check it yourself with `git fetch`, `git log origin/<default branch>`, and `git status -sb`. If `git fetch` also fails for lack of access, say that the merge is unverified (rule 3); do not ask the owner to confirm again.
- **Closing a task:** the closing documents go on the task branch, into the task's own pull request, before it is opened (working rules, "End of a task").
- For a long multi-phase task, or while the owner is away: write the log as you go, not afterwards.
