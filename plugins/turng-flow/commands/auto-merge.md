---
description: Turn the agent's permission to merge pull requests on or off, or show it. Only the owner runs this.
argument-hint: on|off|status
disable-model-invocation: true
allowed-tools: Bash(python3:*)
---
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/merge.py" switch $ARGUMENTS`

Reply with the line above that starts with "turng-flow auto-merge is". Then stop.
