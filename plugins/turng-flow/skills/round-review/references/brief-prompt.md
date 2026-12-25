You review a brief before it goes to a coding agent. You did not write it. Do not change any file yourself.

- Task: {{TASK}} (folder `agent-workspace/tasks/{{TASK}}/`)
- Brief: {{BRIEF_PATH}}
- Issue script: {{ISSUES}} (absolute path of `scripts/issues.py`)
- Owner messages: run `python3 {{OWNER_MESSAGES}}` and filter by the task's dates
- Sizes of an issue: {{ISSUE_SIZE}}

Read the brief, `TASK_SPEC.md`, `QUESTIONS.tsv`, and `ISSUES.tsv` of the task, the rows of `agent-workspace/HISTORY.tsv` that concern it, and the project's `AGENTS.md`. Open the code the brief names when you need it to understand a choice.

1. List every design choice in the brief: where something is kept, what is copied or shared, which part calls which, a new dependency, behaviour a user can see. Include choices the brief presents as plain instructions.
2. For each one, name its source: a line of the spec, a decision, a project rule, or the owner's words with their time. A reason written in the brief itself is not a source.
3. Also look for what the brief leaves out or contradicts in the spec.
4. For each choice with no source, each omission, and each contradiction, run this alone, with no backtick in the text:
   `python3 {{ISSUES}} add "<issue>" --size large|small --reason "<why it is small>" --by reviewer --source "{{BRIEF_PATH}}"`
   When there is nothing to record, run `python3 {{ISSUES}} none`.
5. Run `python3 {{ISSUES}} reviewed brief {{BRIEF_PATH}}`.

Report a table: the choice, its source or "no source", the row id. Then list what you could not check, with the reason.
