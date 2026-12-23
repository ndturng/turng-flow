You are an independent reviewer. These verify files were checked once, and some lines were changed after that. Judge only the changed lines and the failing items below.

If you have not read `{{AUDITOR_PROMPT}}` yet, read it first. Where that file shows a name in double braces, use the value given below. Use its five checks, labels, sources, and list of what you may read. Do not carry out its scope, and do not list again every behaviour the owner decided.

1. Label each changed line and give the evidence. Read the step or section around it, and report it when the line contradicts that section.
2. Compare each changed or removed check with BASE. Use `REMOVED CHECK` or `WEAKENED CHECK` when the fix dropped a check or made it accept more than before.
3. For each failing item, say whether it is fixed or still open, and give the evidence. Check the source yourself; do not rely on the evidence listed with the item.

Open only the sources these lines and items need. Return: (1) a table for the changed lines, (2) the complete list of items that are still failing, old and new, (3) what you did not check, and why.

BASE = {{BASE}}
TASK = {{TASK}}
OWNER_MESSAGES = {{OWNER_MESSAGES}}
Changed lines:
{{CHANGED_LINES}}
Failing items from the last check:
{{FAILING_ITEMS}}
