---
name: sessions-text
description: Lists Claude tmux sessions (state, summary, time, RC). Use when asked which sessions are running or idle, or for a session's logs in text mode.
argument-hint: "[filter | name | logs <name>]"
allowed-tools: Bash(${CLAUDE_PLUGIN_ROOT}/bin/tmux-sessions:*)
---

Current tmux session output (read-only):

!`${CLAUDE_PLUGIN_ROOT}/bin/tmux-sessions list --color never`

Show the output above in a code block, without rewriting it.

If the person asked for a filter, a session's detail or its logs, run the CLI with the arguments in single quotes (never interpolate unquoted free text into the shell):

- detail: `${CLAUDE_PLUGIN_ROOT}/bin/tmux-sessions show 'NAME' --color never`
- filter: `${CLAUDE_PLUGIN_ROOT}/bin/tmux-sessions list 'FILTER' --color never`
- logs: `${CLAUDE_PLUGIN_ROOT}/bin/tmux-sessions logs 'NAME' --tail 50 --color never --no-pager`

Never send keys to, attach to or kill tmux sessions: this plugin is read-only.
