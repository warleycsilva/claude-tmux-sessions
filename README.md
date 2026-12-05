# claude-tmux-sessions

A Claude Code plugin that shows every tmux session running Claude Code, from any window, read-only.

## Why it exists

Running many Claude Code sessions in parallel inside tmux gets hard to follow. Which ones are working? Which one is waiting for your answer? Which are idle? `claude-tmux-sessions` answers that from any Claude Code window or shell, without attaching to each session.

## Screenshots

![Session list](screenshots/list.png)

*The session list: state, time, Remote Control flag and a short summary for each session.*

![Session detail](screenshots/detail.png)

*Session detail: state, run directory, worktree, status files, transcript and the tail of the screen.*

![Session logs](screenshots/logs.png)

*Conversation logs: color-coded messages and collapsible tool calls.*

## Features

- **One list of all tmux sessions**, sorted by state and then by most recent activity.
- **Four states:**

  | State | Icon | Meaning |
  |---|---|---|
  | `active` | `●` | Claude is busy |
  | `waiting` | `◐` | A dialog or permission prompt needs you |
  | `idle` | `○` | Claude is at the prompt, possibly with an unsent draft |
  | `no claude` | `✕` | No Claude Code process was found in the session |

- **Remote Control flag** for sessions whose Claude process was started with `--remote-control`.
- **Detail view** with times, run directory, start script, task file, git branch, status files, transcript size and the last 15 non-blank screen lines.
- **Conversation logs** read from the Claude Code transcript, with filters, search, paging, subagent transcripts and a follow mode in the CLI. If no transcript is found, the tmux scrollback (up to 2000 lines of history) is shown instead.
- **Color-blind safe palette** (Okabe-Ito). State is always carried by an icon and a word as well as color.

## Safety

The tool observes. It does not control.

- **tmux allowlist.** The tmux client refuses any subcommand other than `list-sessions`, `list-panes`, `capture-pane` and `display-message`.
- **No interaction with sessions.** It never sends keys, attaches or kills anything.
- **Key files stay closed.** It reads `~/.claude/sessions/*.json` and never opens `~/.claude/sessions/*.key`.
- **No process arguments in output.** Command lines are read to find Claude processes and the `--remote-control` flag. They are never printed.
- **Secret redaction.** Screen contents, conversation text, tool inputs and results, task headings, summaries and the first line of `DONE` files pass through a redactor. It covers private keys, common API token formats (Anthropic, OpenAI, GitHub, AWS, Google, Slack), JWTs, bearer headers, credentials in URLs and connection strings, secret-looking assignments and some high-entropy strings.

**Limits of redaction.** It is pattern based, so it can miss secrets. Some metadata is displayed without passing through it: session names, file paths, branch names, the dialog title shown next to `waiting`, and subagent descriptions in logs. Review output before you share it.

Besides tmux, the tool runs `ps` (Claude process uptime), `git branch --show-current` (branch name) and, for long logs in a terminal, your pager (`$PAGER`, default `less`).

## Install

Requirements:

- Linux or WSL (see [Platform support](#platform-support))
- tmux
- Python 3 (standard library only)
- Claude Code, in a version that supports plugin hook modules
- `ps`, and optionally `git` for branch names

```bash
claude plugin marketplace add warleycsilva/claude-tmux-sessions
claude plugin install tmux-sessions@claude-tmux-sessions
```

Then open a new Claude Code window and type `/sessions` or `/ss`.

To uninstall:

```bash
claude plugin uninstall tmux-sessions@claude-tmux-sessions
claude plugin marketplace remove claude-tmux-sessions
```

## Usage

`/ss` is an alias for `/sessions`. If the alias cannot be registered, `/sessions` still works.

| Command | Result |
|---|---|
| `/sessions` | List all sessions |
| `/sessions <filter>` | Filter by part of the session name, case-insensitive. `*` and `?` switch to wildcard matching on the whole name |
| `/sessions <name>` | Detail view for an exact session name |
| `/sessions logs <name> [flags]` | Conversation logs. `/sessions <name> --logs [flags]` also works |
| `/sessions help` | Help |

### Log flags

| Flag | Meaning |
|---|---|
| `--tail N` | Number of events to show (default 200) |
| `--page P` | Older pages (default 1, the newest) |
| `--only LIST` | Comma-separated: `user`, `claude` (or `assistant`), `system`, `tools` |
| `--tools MODE` | `collapsed` (default), `expanded` or `hidden` |
| `--expand ID[,ID]` | Expand specific tool calls, using the ID shown in brackets |
| `--tool-lines N` | Result lines shown for an expanded tool call (default 20) |
| `--search TEXT` | Only events containing the text, case-insensitive |
| `--errors` | Only failed tool results |
| `--thinking` | Include thinking blocks |
| `--meta` | Include meta records |
| `--all` | Include thinking, meta, attachments and hidden system records |
| `--subagents` | Show subagent messages under the call that started them |
| `--since TIME`, `--until TIME` | Time window, as `HH:MM` (today) or an ISO date and time. Shows the last `--tail` matches and ignores `--page` |
| `--follow` | Keep printing new events. CLI only |
| `--json` | One JSON object per line |
| `--color MODE` | `auto` (default), `always` or `never`. `NO_COLOR` is honored |
| `--no-pager` | Do not use a pager |

### Three ways to run it

**1. Interactive panel.** In an interactive Claude Code window, `/sessions` opens a panel. Click a session to open its detail, then **Logs**. The logs view has filter toggles, **Older**, **Expand all**, **Collapse all** and **Refresh**. The panel has its own rendering, so use these controls instead of display flags such as `--tools expanded`, `--expand`, `--subagents` or `--color`.

**2. Text output.** When a panel cannot be placed, for example under `claude -p` or through Remote Control, the same command returns plain text.

```bash
claude -p "/sessions"
```

The plugin also ships a `sessions-text` skill, so you can ask Claude which sessions are running or idle.

**3. Plain shell.** Run the `tmux-sessions` binary from a clone of this repository.

```bash
./plugin/bin/tmux-sessions                       # list
./plugin/bin/tmux-sessions list 'api*'           # filter
./plugin/bin/tmux-sessions show my-session       # detail
./plugin/bin/tmux-sessions logs my-session --follow
./plugin/bin/tmux-sessions --help                # help (also: logs --help)
```

As a shortcut, `tmux-sessions <text>` shows the detail of a session with that exact name, and otherwise filters the list.

`list` and `show` accept `--json` and `--color`. `list --json` currently prints one object with `generatedAt` and `sessions`. Each session has camelCase fields: `name`, `createdAt`, `activityAt`, `attached`, `pane`, `claude`, `state`, `stateDetail`, `summary`, `runDir`, `startScript`, `taskFile`, `statusFiles`, `branch`, `transcript`, `cwd` and `lastActivity`. `show --json` prints one such object plus `screenTail`. This format is not a stable contract and may change.

Exit codes: `0` success, `2` session not found (or invalid arguments), `3` tmux unavailable.

## How it works

1. **tmux** provides sessions, panes and the visible screen.
2. **The Claude Code session registry** (`~/.claude/sessions/*.json`) is matched to panes. Entries whose process is gone, or whose process start time no longer matches, are ignored. If a pane has no registry match, its process tree is searched for a `claude` process.
3. **State** combines the registry status with the screen: a `waiting` status, a busy indicator (`esc to interrupt`), an open dialog or an unsent draft.
4. **Run information** is optional. A `start*.sh` script is taken from the pane's start command, or found under the run roots (up to three directory levels deep) by a matching `--name`. From it the tool derives the task file (`$(cat FILE)` in the script). The summary is the first line of the task file, falling back to the directory and git branch, then the session name.
5. **Status files** in the run directory are listed if present: `DONE` and `REPORT.md`, or, for a `task-<role>.md` task file, `DONE-<role>`, `REPORT-<role>.md` and `critic-output-<role>.md`.
6. **Logs** come from the transcript under `~/.claude/projects/`, matched by session ID, then by conversation title, with the tmux scrollback as the last resort.

The plugin's panel is a thin front end: it calls the Python CLI with `--json` and renders the result. Data refreshes when you open a view or press **Refresh**.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `TMUX_SESSIONS_RUN_ROOTS` | `~/projects` | Colon-separated directories searched for `start*.sh` run scripts |
| `TMUX_SESSIONS_CLAUDE_HOME` | `~/.claude` | Claude Code data directory |
| `TMUX_SESSIONS_PROC` | `/proc` | Process filesystem location |
| `TMUX_SESSIONS_TMUX` | `tmux` | tmux binary to run |

## Platform support

| Platform | Status |
|---|---|
| Linux | Fully supported |
| WSL | Fully supported |
| macOS | Not fully supported. There is no `/proc`, which the tool uses to validate registry entries, find Claude processes and detect Remote Control. With the default settings, listing can fail with an error |
| Native Windows | Not supported. On the roadmap for v0.2 |

## Roadmap

Everything in this section is **planned and not implemented**.

### v0.2 (planned)

A cross-platform core built on `~/.claude/sessions` and the transcripts, with tmux as an optional backend for the live screen and `psutil` for process inspection. This brings native Windows support.

### Later ideas (planned, not implemented)

- Per-session cost estimate from token usage
- Subagent count and status
- Session duration and time since the last activity
- A "why it's active" explanation: the current tool call, a pending permission prompt or a long-running command
- Stable JSON output and an optional MCP server, so other agents and orchestrators can monitor many sessions
- An opt-in control module, kept separate from the read-only core

## Development and tests

```bash
pytest -q                            # Python tests (requires pytest)
claude plugin validate ./plugin      # validate the plugin
python3 scripts/verify_real.py       # read-only end-to-end checks
```

`scripts/verify_real.py` runs against your live tmux server and Claude Code data. It checks the session listing, Remote Control detection, states, log sources and redaction. Its output includes session names, along with counts and flags, so check it before posting it anywhere.

```text
plugin/bin/      CLI entry point
plugin/lib/      Python core
plugin/hooks/    /sessions command and panel
plugin/skills/   text-mode skill
tests/           Python tests and screen fixtures
scripts/         live verification
```

## Contributing

Issues and pull requests are welcome. Keep the core read-only, add tests for behavior changes and use only synthetic data in fixtures. Run `pytest -q` and `claude plugin validate ./plugin` before opening a pull request.

## License

[MIT](LICENSE)
