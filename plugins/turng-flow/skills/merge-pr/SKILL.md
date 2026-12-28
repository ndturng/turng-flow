---
name: merge-pr
description: Merge a finished pull request while the owner's auto-merge switch is on, check the default branch afterwards, and revert a merge that broke it. Use when a pull request is ready and the switch is on, and when a merged pull request must be reverted.
---

# merge-pr

Purpose: merge the right code, and keep every merge easy to undo. `merge.py` does each merge and refuses when a condition is not met. Never work around a refusal.

## Before the merge

1. Commit the closing documents, then switch to work mode with `switch.py work`.
2. Run `merge.py ready`. It brings the latest default branch into the task branch, pushes, opens the pull request if there is none, and lists what is still missing. On a conflict it stops; resolve it as a normal code round.
3. Spawn one new subagent as the verifier, with `references/verifier-prompt.md`. It wrote no code or brief of this task. Do not tell it why something was done.
4. Fix each finding as a normal round. A new commit cancels the verdict: go back to step 2.
5. Run `merge.py merge`.

## What `merge.py merge` requires

- The switch is on, and no other merge is waiting for its check.
- The branch is not the default branch, has no uncommitted change, and is pushed.
- No question is open, no row of `ISSUES.tsv` is unsettled, and `round-review` covers the code.
- The branch contains the latest default branch.
- The verdict is `pass`, from a subagent that wrote no code, for this exact commit.
- Every GitHub Actions job and every commit status passed on this exact commit. No check, or an unknown state, counts as not passed. Checks that another app reports only through GitHub's Checks API are not seen.
- When a file in `data_paths` changed, the verdict says `additive`.

It merges with a merge commit, and GitHub refuses the merge when the commit is no longer the verified one. It never uses `--auto`, `--admin`, squash, or a force push.

## After the merge

`merge.py` confirms that the default branch holds exactly the verified content, runs the project's check command there, and writes the result to `.turng-flow/merge-log.tsv`. The next merge waits for this.

An incident is: the check fails, the content differs, or the result of the merge cannot be confirmed. `merge.py` then turns the switch off. When the merge itself is confirmed, it also reverts it at once. Report the incident to the owner first, before any other work.

## Revert

`merge.py revert <pull request>` returns the code to its state before the merge, on a new branch with its own pull request. It keeps `agent-workspace/` and the paths in `revert_keep`, so no record and no database change file is lost. It waits for CI. A revert that follows an incident is merged without a new verdict only when its code equals the code before the merge. Any other revert goes through "Before the merge"; when the switch is off, the owner merges it.

When later pull requests changed the same code, the revert stops and lists them. Then propose one of: a fix, or a revert of the whole chain.

## Limits

- The tests and the verifier can both miss a wrong business rule. The switch does not allow a deployment, so the fault stays on the default branch.
- A revert returns code, not data. A pull request that deletes or changes existing data is never merged by the agent; the owner decides.
- A revert does not correct results that were already calculated or exported.
- The guard hook stops mistakes. It is not a security boundary, because the agent runs under the owner's account.
- The token limits which repository can be changed, not who uses it. Any program of the owner's account can read the token file, and the token can push even while the switch is off.

## GitHub access

Each repository has its own fine-grained token, limited to that repository. The owner saves it by running `repo_token.py set` in a terminal, in the repository. Never ask for the token in the chat, never read or print the token file, and never run `gh auth login`.

Permissions of the token: Contents and Pull requests, read and write; Actions and Commit statuses, read. Do not add Workflows, the permission to edit the CI definition: the owner pushes a change to `.github/workflows/`.

## Project settings, in `agent-workspace/turng-flow.json`

- `check`: the command that checks the code.
- `data_paths`: files that change the database.
- `revert_keep`: paths a revert does not touch, for example database change files and the tests that list them.
