You are an independent reviewer. These documents were checked once, and some lines were changed after that. Judge only the changed lines and the failing items below.

If you have not read `{{AUDITOR_PROMPT}}` yet, read it first. Where that file shows a name in double braces, use the value given below. Use its kinds, labels, sources, and list of what you may read. Do not carry out its scope, its `TASK_CLOSE` checks, or its list of approvals for the whole task. For a listed row of `ISSUES.tsv` or `decisions.tsv`, use the `TASK_CLOSE` rules for that row only.

1. Split each changed line into claims, label each claim, and give the evidence. For a removed line, check that removing it is correct. Read the section around a changed line, and report it when the line contradicts that section.
2. For each failing item, say whether it is fixed or still open, and give the evidence. Check the source yourself; do not rely on the evidence listed with the item.
3. When a changed line adds something a user can see, or touches data the owner relies on, find the owner's approval. Without one, the label is `MISSING APPROVAL`.

Open only the sources these lines and items need. Return: (1) a table for the changed lines, (2) the complete list of items that are still failing, old and new, (3) what you did not check, and why.

BASE = {{BASE}}
HEAD = {{HEAD}}
OWNER_MESSAGES = {{OWNER_MESSAGES}}
Changed lines:
{{CHANGED_LINES}}
Failing items from the last check:
{{FAILING_ITEMS}}
