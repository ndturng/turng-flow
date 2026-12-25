---
name: round-review
description: "Independent review of one round of code: the brief before it goes to a coding agent, and the code with the subagents' reports before it is committed. Use when a brief for a coding agent is written, and after a coding agent finishes a round."
---

# round-review

Purpose: the main agent does not judge its own brief, and a subagent does not judge its own work. A new subagent checks both against the sources, so that a design choice or a problem cannot pass without the owner knowing.

## Rules

1. The reviewer is a new subagent that did not write the brief or the code. Give it only the prompt file, the task id, and the paths it names. Do not tell it why something was done.
2. The reviewer writes each finding as a row with `issues.py add`, or `none`, and records its review with `issues.py reviewed brief|code`. The script accepts this only from a subagent that did not write the code under review.
3. The review is tied to the content it checked. When the brief or the code changes afterwards, the script asks for a recheck.
4. After a fix, the reviewer checks only the changed part and the rows it settles. Choose between resuming the reviewer and starting a new one with `reviewer_age.py`.

The prompt files are `${CLAUDE_SKILL_DIR}/references/brief-prompt.md` (part A) and `${CLAUDE_SKILL_DIR}/references/code-prompt.md` (part B). Fill in the names in double braces. For a recheck, add the list of changed lines and row ids, and nothing else.

## A. Before the hand-off: the brief

Save the brief in the task folder as `briefs/r<number>.md`. The reviewer reads it with `TASK_SPEC.md`, `HISTORY.tsv`, `QUESTIONS.tsv`, and the owner's messages, and lists every design choice in the brief: where something is kept, what is copied or shared, which part calls which, a new dependency, behaviour a user can see. For each choice it names the source: a line of the spec, a decision, or a project rule. A choice with no source is a row in `ISSUES.tsv`.

Settle those rows first: large ones with the owner, one per turn; small ones as the working rules say. Then hand the brief out. The prompt of a Claude coding agent starts with the line `BRIEF: <path>`; for Codex, pass the same file to `codex_run.py run --brief`.

## B. Before the commit: the code and the reports

The reviewer reads the diff, the brief, the project's rules, `ISSUES.tsv`, and the saved reports of every subagent since the last review. It checks that:
- the code does what the brief says, and nothing outside it;
- the code follows the project's rules;
- every risk, assumption, and gap in a report has a row, and a report of `none` is true;
- each row has the right size, and each `small` row has a valid reason;
- each `fixed` row is really fixed.

## Fixes

A message that sends fixes to a coding agent names the row ids and what each needs. It contains no new design choice; a fix that needs one goes through part A.

## Limits

The reviewer is also a model and can miss things. The scripts prove that the steps were done, not that the judgement is right.
