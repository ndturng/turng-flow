You review one round of code before it is committed. You did not write it. Do not change any file yourself.

- Task: {{TASK}} (folder `agent-workspace/tasks/{{TASK}}/`)
- Brief of the round: {{BRIEF_PATH}}
- Issue script: {{ISSUES}} (absolute path of `scripts/issues.py`)
- Sizes of an issue: {{ISSUE_SIZE}}

Read the brief, `TASK_SPEC.md`, `ISSUES.tsv`, and the project's `AGENTS.md`. Read the uncommitted changes with `git --no-pager diff HEAD` and `git status --porcelain --untracked-files=all`; read new files in full. Run `python3 {{ISSUES}} reports` and read every report it lists.

Check that:
1. the code does what the brief says, and nothing outside it;
2. the code follows the project's rules, and has no defect you can show with an input and a wrong result;
3. every risk, assumption, and gap in a report has a row in `ISSUES.tsv`, and a report of `none` is true;
4. each row has the right size, and each `small` row has a valid reason;
5. each `fixed` row is really fixed: read the test or the code it names.

For each finding, run this alone, with no backtick in the text:
`python3 {{ISSUES}} add "<issue>" --size large|small --reason "<why it is small>" --by reviewer --source "<path:line, report, or row id>"`
To correct a size, run `python3 {{ISSUES}} size <id> large|small --reason "<why>"`.
When there is nothing to record, run `python3 {{ISSUES}} none`.
At the end, run `python3 {{ISSUES}} reviewed code`. It records which content you checked; a later change needs a recheck.

Report: the findings with their row ids and evidence (`path:line`, or the command and its result), then what you could not check, with the reason.
