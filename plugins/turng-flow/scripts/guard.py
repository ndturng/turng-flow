"""PreToolUse guard for turng-flow modes.

Which files each mode may change:

| Files                                                  | plan mode | work mode |
|--------------------------------------------------------|-----------|-----------|
| decision logs: BACKLOG.md, HISTORY.tsv, TASK_SPEC.md   | yes       | no        |
| rule files and design notes                            | yes       | no        |
| task records: other files in agent-workspace/tasks/    | yes       | yes       |
| .turng-flow/reports/ (trial and review reports)        | yes       | yes       |
| .turng-flow/ (owner's mode state)                      | no        | no        |
| everything else (code)                                 | no        | yes       |
| files outside the project (scratchpad, /tmp)           | yes       | yes       |
| the turng-flow plugin: its repository and the installed | no        | no        |
|   copy (when the project is not the plugin repository)  |           |           |

Shell commands are checked for signs of writing files; that check cannot see every way of writing,
so plan_check.py also compares git status at the end of each turn in plan mode.

In plan mode the agent may invoke only turng-flow skills with the Skill tool; a command the owner types
does not go through this hook. While the current task's QUESTIONS.tsv has a question todo or asked
(questions.py), the hook blocks the Agent tool and edits to TASK_SPEC.md and code. Known limits of the shell
check in work mode: a command that reaches the plugin repository only through a relative path or a quoted
"$HOME" passes; a command that only names the plugin repository (a read with a redirect to /tmp, a commit
message) is denied.

ISSUES.tsv changes only through issues.py; the hook passes it the id of the calling subagent. On a task branch a
subagent changes code only when its prompt names a reviewed brief (require_brief).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mode import current_mode, project_root, state_dir  # noqa: E402
import issues  # noqa: E402
from issues import AGENT_ENV  # noqa: E402
from questions import open_questions, task_folder  # noqa: E402

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
DECISION_LOGS = ["agent-workspace/BACKLOG.md", "agent-workspace/HISTORY.tsv", "agent-workspace/tasks/*/TASK_SPEC.md"]
RULES_AND_DESIGN = ["AGENTS.md", "CLAUDE.md", ".claude/skills/*", ".claude/settings*.json", ".claude/hooks/*",
                    "agent-workspace/design-notes/*", "agent-workspace/turng-flow.json"]
VERIFY_OUTPUT = [".claude/skills/verify/*"]
TASK_RECORDS = ["agent-workspace/tasks/*"]
REPORTS = [".turng-flow/reports/*"]
OWNER_STATE = [".turng-flow/*", ".turng-flow"]

# A redirect target; >&2 and >&- name a file descriptor, >&file names a file.
REDIRECT = re.compile(r"\d*>>?(&?)\s*(\"[^\"]*\"|'[^']*'|[^\s;&|)'\"]+)")
# A write command counts only as a whole word or a path's last part (/bin/rm), so file names such as
# changes.patch or my-cp.sh do not match.
WORD_START = r"(?:^|(?<=[\s;&|(`\"'/]))"
WORD_END = r"(?=[\s;&|)`\"']|$)"
SHELL_WRITES = re.compile(
    WORD_START + r"(?:tee|rm|mv|cp|touch|mkdir|patch)" + WORD_END
    + r"|" + WORD_START + r"sed\b[^;&|\n]*\s(?:-[A-Za-z]*i|--in-place)"
    + r"|" + WORD_START + r"git\s+(?:-[cC]\s+\S+\s+|--\S+\s+)*(?:add|commit|push|checkout|switch|reset|restore"
    r"|stash|merge|rebase|apply|am|cherry-pick|rm|mv)" + WORD_END
    + r"|" + WORD_START + r"git\s+(?:-[cC]\s+\S+\s+|--\S+\s+)*(?:log|show|diff)\b[^;&|\n]*\s--output\b"
)
# Committing and pushing go through commit.py (rule 8); typed directly, they are blocked in both modes.
DIRECT_COMMIT = re.compile(WORD_START + r"git\s+(?:-[cC]\s+\S+\s+|--\S+\s+)*(?:commit|push)" + WORD_END
                           + r"|" + WORD_START + r"gh\s+pr\s+merge" + WORD_END)
# The other ways to merge on GitHub; the address is often quoted, so quoted text is read too.
API_MERGE = re.compile(r"\b(?:gh\s+api|curl|wget)\b[^\n]*(?:/pulls/[^/\s]+/merge\b|/merges\b|mergePullRequest|"
                       r"enablePullRequestAutoMerge|mergeBranch)", re.S)
# The file that holds the switch, and the function that writes it.
SWITCH_WRITE = re.compile(r"auto-merge\.json|\bset_switch\b")
SWITCH_DENIED = ("turng-flow: only the owner turns the auto-merge switch on or off, with /turng-flow:auto-merge. "
                 "To read it, run merge.py status.")
# A call of the plugin's own commit.py or switch.py: group 1 is the script path, group 2 the rest of the call.
FLOW_SCRIPT = re.compile(r"^\s*(?:\w+=\S*\s+)*python3?(?:\s+-[A-Za-z]+)*\s+(\"[^\"]+\"|'[^']+'|\S+)\s*(.*)$", re.S)
# Any run of a script named as in FLOW_SCRIPTS; a run that flow_script_call does not accept is denied.
FLOW_SCRIPTS = ("commit.py", "switch.py", "issues.py", "merge.py")
FLOW_RUN = re.compile(r"python3?\b[^;&|\n]*\b(?:commit|switch|issues|merge)\.py\b")
SCRIPTS_DIR = Path(__file__).resolve().parent
ISSUE_LOG = "agent-workspace/tasks/*/ISSUES.tsv"
ISSUE_LOG_DENIED = (f"turng-flow: ISSUES.tsv changes only through python3 \"{SCRIPTS_DIR / 'issues.py'}\" "
                    "(add, size, to-fix, fixed, answered, deferred, confirm, evidence).")
CODE_EDIT = re.compile(WORD_START + r"(?:sed\b[^;&|\n]*\s(?:-[A-Za-z]*i|--in-place)|patch" + WORD_END
                       + r"|git\s+(?:-[cC]\s+\S+\s+|--\S+\s+)*apply" + WORD_END + r")")
MODE_SCRIPT = re.compile(r"\bmode\.py[\"']?\s+(?:set|reset)\b")
# Pieces of a command: a quoted string or an escaped character stays whole; group 1 is a separator. A lone & runs
# the command before it in the background, so it separates too; the & of 2>&1 and &> does not.
SEGMENT_PART = re.compile(r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"|(;|&&|\|\||\||\n|(?<![<>])&(?!>))|.", re.S)
# In a grep or rg command, quoted text is a search pattern. rg --pre runs a program, so it keeps the full check.
SEARCH_TOOL = re.compile(r"^\s*(?:grep|egrep|fgrep|rg)(?=\s|$)")
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\$`])*\"")
# The body of a heredoc that cat reads, with a quoted delimiter (<<'EOF'), is plain text: the shell runs nothing in
# it. The file cat writes to stays on the first line and is still checked. Without quotes, $(...) in the body runs.
CAT_HEREDOC = re.compile(r"(^|[\s;&|(])(cat\b[^\n]*<<-?\s*(['\"])(\w+)\3[^\n]*\n).*?\n\s*\4[ \t]*(?=\n|$)", re.S)


def relative(path: str) -> str:
    p = Path(path)
    if p.is_absolute():
        try:
            resolved = p.resolve()
            root = project_root().resolve()
            plain = resolved.relative_to(root).as_posix()
        except ValueError:
            return p.as_posix()
        folder = resolved.parent
        while folder != root and folder.is_relative_to(root):
            if (folder / ".git").is_file():
                common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                        cwd=folder, capture_output=True, text=True)
                project_common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                                cwd=root, capture_output=True, text=True)
                if (common.returncode == 0 and project_common.returncode == 0
                        and Path(common.stdout.strip()).resolve() == Path(project_common.stdout.strip()).resolve()):
                    return resolved.relative_to(folder).as_posix()
                break
            folder = folder.parent
        return plain
    return p.as_posix()


def matches(rel: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pat) for pat in patterns)


def kind(rel: str) -> str:
    if matches(rel, REPORTS):
        return "report"
    if matches(rel, OWNER_STATE):
        return "owner-state"
    if matches(rel, DECISION_LOGS):
        return "decision-log"
    if matches(rel, VERIFY_OUTPUT):
        return "code"
    if matches(rel, RULES_AND_DESIGN):
        return "rules-or-design"
    if matches(rel, TASK_RECORDS):
        return "task-record"
    return "code"


def plugin_repo() -> Path | None:
    try:
        return Path(json.loads((Path.home() / ".claude/turng-flow.json").read_text(encoding="utf-8"))["repo"]).expanduser().resolve()
    except (OSError, ValueError, KeyError):
        return None


def in_plugin_repo() -> bool:
    """Whether the project is a checkout of the turng-flow plugin repository."""
    try:
        market = json.loads((project_root() / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return market.get("name") == "turng-flow"


def plugin_roots() -> list[Path]:
    """The installed copy of the plugin, and the plugin repository when ~/.claude/turng-flow.json names it."""
    roots = [Path(__file__).resolve().parent.parent]
    repo = plugin_repo()
    if repo:
        roots.append(repo)
    return [r for r in roots if not same_repo(r, project_root()) and not project_root().is_relative_to(r)]


def plugin_file(path: str) -> bool:
    """An absolute path inside the plugin, seen from another project. The agent never writes there: the skill
    turng-flow:update-plugin hands the owner a change package instead."""
    return Path(path).is_absolute() and any(Path(path).resolve().is_relative_to(r) for r in plugin_roots())


def same_repo(repo: Path, project: Path) -> bool:
    """Whether the project is the plugin repository or one of its git worktrees."""
    out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=project,
                         capture_output=True, text=True)
    return project == repo or (out.returncode == 0 and Path(out.stdout.strip()).resolve() == (repo / ".git").resolve())


def names_plugin_repo(command: str) -> bool:
    """Whether a shell command names the plugin repository, in any of the forms an agent writes it."""
    roots = plugin_roots()
    if not roots:
        return False
    forms = set() if in_plugin_repo() else {"plugins/turng-flow"}
    for root in roots:
        forms.add(str(root))
        if root.is_relative_to(Path.home()):
            rest = root.relative_to(Path.home()).as_posix()
            forms |= {f"~/{rest}", f"$HOME/{rest}", f"${{HOME}}/{rest}"}
    return any(f in command for f in forms)


REQUIRED_SKILLS = [
    ("agent-workspace/BACKLOG.md", "turng-flow:backlog-write"),
    ("agent-workspace/HISTORY.tsv", "turng-flow:project-history"),
    ("agent-workspace/tasks/*/TASK_SPEC.md", "turng-flow:task-record"),
]
HISTORY_SCRIPT_ADD = re.compile(r"\bhistory\.py[\"']?\s+add\b")


def required_skill(rel: str) -> str | None:
    return next((skill for pattern, skill in REQUIRED_SKILLS if fnmatch.fnmatch(rel, pattern)), None)


def skills_since_owner(transcript: str | None) -> set[str] | None:
    """Skills the agent ran since the owner's last message; None when the transcript cannot be read."""
    try:
        lines = open(transcript, encoding="utf-8").readlines() if transcript else None
    except OSError:
        return None
    if lines is None:
        return None
    ran: set[str] = set()
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("isSidechain"):
            continue
        if rec.get("type") == "user" and (rec.get("origin") or {}).get("kind") == "human":
            ran = set()
        elif rec.get("type") == "assistant":
            for block in (rec.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                    ran.add(str((block.get("input") or {}).get("skill", "")))
    return ran


def require_skill(skill: str, target: str, transcript: str | None) -> None:
    ran = skills_since_owner(transcript)
    if ran is not None and skill not in ran:
        deny(f"turng-flow: run the skill {skill} before changing {target}. Run it each time, even if it ran "
             "earlier in the session: its text may have been summarized out of the context.")


def allowed(rel: str, mode: str) -> bool:
    if Path(rel).is_absolute():
        return not plugin_file(rel)
    k = kind(rel)
    if k == "owner-state":
        return False
    if k in ("task-record", "report"):
        return True
    if mode == "plan":
        return k in ("decision-log", "rules-or-design")
    return k == "code"


def first_shell_word(text: str) -> str:
    """The first argument as the shell passes it on: "docs", 'docs', d"oc"s and \\docs all give docs."""
    try:
        words = shlex.split(text, comments=True)  # bash drops "# don't" too; its apostrophe is not a quote
    except ValueError:  # an unclosed quote: bash refuses the command too
        return ""
    return words[0] if words else ""


def strip_cat_heredocs(command: str) -> str:
    return CAT_HEREDOC.sub(lambda m: m.group(1) + m.group(2) + m.group(4), command)


def segments(command: str) -> list[str]:
    """The command split at ; && || | and newlines that are outside quotes."""
    parts, current = [], []
    for m in SEGMENT_PART.finditer(command):
        if m.group(1):
            parts.append("".join(current))
            current = []
        else:
            current.append(m.group(0))
    return [*parts, "".join(current)]


def write_sign(command: str) -> str | None:
    """The first text in a shell command that looks like writing a file, or None.
    A reminder against mistakes, not a security check: it cannot see every way of writing."""
    for segment in segments(strip_cat_heredocs(command)):
        if SEARCH_TOOL.match(segment) and "--pre" not in segment:
            segment = QUOTED.sub('""', segment)
        for to_descriptor, target in REDIRECT.findall(segment):
            target = target.strip("'\"")
            if (to_descriptor and (target.isdigit() or target == "-")) or target == "/dev/null":
                continue
            return f"a redirect to {target}"
        found = SHELL_WRITES.search(segment)
        if found:
            return f"`{found.group(0)}`"
    return None


def flow_script_call(command: str) -> tuple[str, str] | None:
    """(script name, arguments) when the command is only `cd` steps and one call of the plugin's commit.py or
    switch.py with no command substitution or redirect; None otherwise."""
    call = None
    for segment in (s for s in segments(command) if s.strip()):
        if any(sign in segment for sign in ("$(", "`", "<(", ">(")):
            return None
        if re.match(r"^\s*cd(?:\s|$)", segment):
            continue
        found = FLOW_SCRIPT.match(segment)
        if call or not found:
            return None
        script = Path(os.path.expanduser(os.path.expandvars(found.group(1).strip("'\""))))
        rest = found.group(2)
        to_file = [t for d, t in REDIRECT.findall(QUOTED.sub('""', rest)) if not (d and (t.isdigit() or t == "-")) and t != "/dev/null"]
        if (not script.is_absolute() or script.name not in FLOW_SCRIPTS
                or script.resolve() != SCRIPTS_DIR / script.name or to_file):
            return None
        call = (script.name, rest)
    return call


def direct_commit(command: str) -> str | None:
    for segment in segments(strip_cat_heredocs(command)):
        found = DIRECT_COMMIT.search(QUOTED.sub('""', segment))
        if found:
            return found.group(0)
    return None


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}))
    sys.exit(0)


def block_on_open_questions(action: str) -> None:
    ids = open_questions(project_root())
    if ids:
        deny(f"turng-flow: the current task has open questions ({', '.join(ids)}) in QUESTIONS.tsv; {action} waits "
             "until each is closed. Close each with `questions.py answer <id> --source owner:<time> --quote "
             "\"<the owner's words>\"` or `questions.py drop <id> --reason \"<reason>\"`.")


def pass_agent_id(command: str, tool_input: dict, agent: str) -> None:
    """Run issues.py with the id of the calling subagent. The command holds only that call and `cd` steps
    (flow_script_call), so allowing it does not allow anything else."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", agent):
        return
    exports = f"export {AGENT_ENV}={agent} CLAUDE_PROJECT_DIR={shlex.quote(str(project_root()))}; "
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow",
        "updatedInput": tool_input | {"command": exports + command},
    }}))


def shell_code_targets(command: str) -> list[str]:
    """Project paths a shell command writes to, in the forms an agent uses to edit code: a redirect, sed -i, patch,
    git apply. Other ways of writing are not seen."""
    found = []
    for segment in segments(command):
        found += [relative(t.strip("'\"")) for d, t in REDIRECT.findall(segment)
                  if not (d and (t.isdigit() or t == "-"))]
        if CODE_EDIT.search(QUOTED.sub('""', segment)):
            words = [w.strip("'\"") for w in segment.split()]
            named = [relative(w) for w in words if (project_root() / w).is_file()]
            found += named or (["(a patch)"] if "patch" in segment or "apply" in segment else [])
    return found


def require_brief(data: dict, paths: list[str]) -> None:
    """On a task branch, a subagent changes code only under a brief that turng-flow:round-review has checked."""
    agent, root = str(data.get("agent_id") or ""), project_root()
    paths = [p for p in paths if not Path(p).is_absolute() and issues.needs_code_review(p)]
    if not agent or not paths or task_folder(root) is None:
        return
    ignored = subprocess.run(["git", "check-ignore", "--", *paths], cwd=root, capture_output=True, text=True)
    paths = sorted(set(paths) - set(ignored.stdout.splitlines()))
    if not paths:
        return
    own = Path(data.get("transcript_path") or "").with_suffix("") / "subagents" / f"agent-{agent}.jsonl"
    brief = issues.agent_brief(own if own.exists() else issues.agent_transcript(root, agent))
    if brief is None:
        deny(f"turng-flow: this subagent has no brief, so it cannot change code ({', '.join(paths)}). The prompt of a "
             "coding agent, and of every subagent it spawns to write code, starts with the line `BRIEF: <path>`.")
    if not issues.brief_reviewed(root / brief):
        deny(f"turng-flow: the brief {brief} has not been reviewed, or changed after its review. Stop and report "
             "this; the main agent runs turng-flow:round-review, part A.")


def main() -> None:
    data = json.load(sys.stdin)
    tool = data.get("tool_name", "")
    tool_input = data.get("tool_input") or {}
    mode = current_mode(state_dir())

    if tool in EDIT_TOOLS:
        rel = relative(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        if fnmatch.fnmatch(rel, ISSUE_LOG):
            deny(ISSUE_LOG_DENIED)
        if allowed(rel, mode):
            require_brief(data, [rel])
            if not Path(rel).is_absolute() and (kind(rel) == "code" or fnmatch.fnmatch(rel, DECISION_LOGS[2])):
                block_on_open_questions(f"changing {rel}")
            skill = required_skill(rel)
            if skill:
                require_skill(skill, rel, data.get("transcript_path"))
            return
        if plugin_file(rel):
            deny(f"turng-flow: {rel} is inside the turng-flow plugin. The agent does not write to the plugin; "
                 "use the skill turng-flow:update-plugin to hand the owner a change package.")
        k = kind(rel)
        if k == "owner-state":
            deny("turng-flow: .turng-flow/ is written only by the plugin's scripts. "
                 "Change the mode with switch.py plan|work.")
        if mode == "plan":
            deny(f"turng-flow plan mode: {rel} cannot be changed in plan mode. Propose the approach; "
                 "when the owner agrees, switch with switch.py work.")
        deny(f"turng-flow work mode: {rel} is a {k.replace('-', ' ')} file and cannot be changed in work mode. "
             "If it needs to change, finish the round and return with switch.py plan.")

    if tool == "Agent":
        block_on_open_questions("spawning a subagent")
        return

    if tool == "Skill":
        skill = str(tool_input.get("skill", ""))
        if skill == "turng-flow:auto-merge":
            deny(SWITCH_DENIED)
        if mode == "plan" and not skill.startswith("turng-flow:"):
            deny(f"turng-flow plan mode: the agent does not run other plugins' skills ({skill}) in plan mode. "
                 "Continue the discussion with the owner; the owner can still run a skill by typing its command.")
        return

    if tool == "Bash":
        command = tool_input.get("command", "")
        if HISTORY_SCRIPT_ADD.search(command):
            require_skill("turng-flow:project-history", "agent-workspace/HISTORY.tsv", data.get("transcript_path"))
        # Quoted text with a space is a message or a pattern; a quoted word without one may be a script path.
        unquoted = QUOTED.sub(lambda m: '""' if re.search(r"\s", m.group(0)) else m.group(0),
                              strip_cat_heredocs(command))
        if MODE_SCRIPT.search(unquoted):
            deny("turng-flow: the agent changes the mode only with switch.py plan|work, which checks the conditions.")
        if AGENT_ENV in command:
            deny(f"turng-flow: {AGENT_ENV} is set only by this hook; run issues.py without it.")
        if SWITCH_WRITE.search(command) and not in_plugin_repo():
            deny(SWITCH_DENIED)
        call = flow_script_call(command)
        if call:
            name, rest = call
            if name == "merge.py" and first_shell_word(rest) == "switch":
                deny(SWITCH_DENIED)
            if name in ("issues.py", "merge.py"):
                pass_agent_id(command, tool_input, str(data.get("agent_id") or ""))
                return
            if name == "commit.py" and first_shell_word(rest) == "docs":
                require_skill("turng-flow:docs-audit", "committing documents", data.get("transcript_path"))
            if name == "commit.py" and "--verify-audited" in rest:
                require_skill("turng-flow:verify-audit", "committing .claude/skills/verify/",
                              data.get("transcript_path"))
            return
        if FLOW_RUN.search(unquoted):
            deny("turng-flow: run commit.py, switch.py, issues.py and merge.py alone, by their absolute path, with no pipe, "
                 f"redirect to a file, backtick, or command substitution; `cd <dir> &&` before it is fine. Forms: python3 "
                 f"\"{SCRIPTS_DIR / 'commit.py'}\" docs|code -m \"<message>\" <paths...> (or push); python3 "
                 f"\"{SCRIPTS_DIR / 'switch.py'}\" plan|work; python3 \"{SCRIPTS_DIR / 'issues.py'}\" <command> ....")
        api = [s for s in segments(strip_cat_heredocs(command)) if API_MERGE.search(s) and not SEARCH_TOOL.match(s)]
        typed = direct_commit(command) or ("a merge through the GitHub API" if api else None)
        if typed:
            deny(f"turng-flow: `{typed}` typed directly is blocked (rule 8). Commit and push with "
                 f"python3 \"{SCRIPTS_DIR / 'commit.py'}\" docs|code -m \"<message>\" <paths...>; "
                 "a pull request is merged by the owner, or with the skill turng-flow:merge-pr while the owner's "
                 "auto-merge switch is on.")
        sign = write_sign(command)
        if not sign:
            return
        # Every check below reads the command without the text bodies of quoted cat heredocs.
        command = strip_cat_heredocs(command)
        if "ISSUES.tsv" in command:
            deny(ISSUE_LOG_DENIED)
        require_brief(data, shell_code_targets(command))
        if ".turng-flow" in command:
            deny("turng-flow: .turng-flow/ is written only by the plugin's scripts.")
        if mode == "plan":
            deny(f"turng-flow plan mode: shell commands that change files or git state are blocked (seen: {sign}). "
                 "If the command only reads, rewrite it so that this text is not a command word or a redirect. "
                 "Write a scratch file with the Write tool. Use the Edit tool for decision logs; for code, switch to "
                 "work mode with switch.py work when its conditions are met.")
        if names_plugin_repo(command):
            deny("turng-flow: this command seems to change the turng-flow plugin. The agent does not write to the "
                 "plugin; use the skill turng-flow:update-plugin to hand the owner a change package.")
        protected = DECISION_LOGS + RULES_AND_DESIGN
        names = {Path(p).name.replace("*", "") for p in protected}
        # Inside the plugin repository, templates/AGENTS.md and templates/CLAUDE.md are code, as for the Edit tool.
        checked = re.sub(r"(?<!\S)(?:(?!\.\.)\S)*plugins/turng-flow/templates/(?:(?!\.\.)\S)*(?!\S)", "", command)
        named = next((n for n in [*names, "design-notes"] if n and n in checked), None)
        if named:
            deny(f"turng-flow work mode: this command seems to change a decision log, rule file, or design "
                 f"note (seen: {named}, {sign}). Those cannot change in work mode; return to plan mode with "
                 "switch.py plan.")


if __name__ == "__main__":
    main()
