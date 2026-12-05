# claude-tmux-sessions

A Claude Code plugin that shows your running Claude Code sessions, in tmux or not, from any window, read-only.

## Why it exists

Running many Claude Code sessions in parallel gets hard to follow. Which ones are working? Which one is waiting for your answer? Which are idle? `claude-tmux-sessions` answers that from any Claude Code window or shell, without attaching to each session.

The core is the Claude Code session registry and the transcripts. tmux is optional: it adds the live screen and the pane to jump to.

## Screenshots

*The screenshots were taken with version 0.1 and do not show the newer columns and blocks.*

![Session list](screenshots/list.png)

*The session list: state, time, Remote Control flag and a short summary for each session.*

![Session detail](screenshots/detail.png)

*Session detail: state, run directory, worktree, status files, transcript and the tail of the screen.*

![Session logs](screenshots/logs.png)

*Conversation logs: color-coded messages and collapsible tool calls.*

## Features

- **One list of your sessions**: every tmux session, plus every live Claude Code session that is not in tmux. Sorted by state and then by most recent activity.
- **States:**

  | State | Icon | Meaning |
  |---|---|---|
  | `active` | `●` | Claude is busy |
  | `waiting` | `◐` | Something needs you |
  | `idle` | `○` | Claude is at the prompt, possibly with an unsent draft |
  | `unknown` | `?` | No tmux screen and no status in the registry |
  | `no claude` | `✕` | No Claude Code process was found in the tmux session |

- **Why a session is active or waiting** (`reason`). See [Reasons](#reasons).
- **Cost per session, including subagents.** See [Cost](#cost).
- **Subagents**: how many, and whether each is running, completed, launched in the background, failed or unknown.
- **Duration and idle time.**
- **Approximate context usage**, as a percentage and a bar.
- **Files touched** (names only) and the **git branch**.
- **Remote Control flag** for sessions whose Claude process was started with `--remote-control`.
- **Detail view** with the above, plus run directory, start script, task file, status files, transcript size and, in tmux, the last 15 non-blank screen lines.
- **Conversation logs** read from the Claude Code transcript, with filters, search, paging, subagent transcripts and a follow mode in the CLI. If no transcript is found in a tmux session, the scrollback (up to 2000 lines of history) is shown instead.
- **Versioned JSON** and an optional **read-only MCP server** for scripts and orchestrators.
- **Color-blind safe palette** (Okabe-Ito). State is always carried by an icon and a word as well as color.

### Reasons

| Reason | Based on |
|---|---|
| `running tool Bash`, `running tools Bash, Read`, `running subagent` | Busy status or busy screen, plus tool calls without a result in the transcript |
| `working, no tool call pending` | Busy status or busy screen |
| `permission prompt on screen`, `dialog on screen: <title>` | Only when the tmux screen actually shows it |
| `permission prompt (reported by registry)` and similar | The `waitingFor` value of the session registry |
| `question waiting for your answer`, `plan waiting for approval` | Waiting status plus a pending question or plan call |
| `waiting for input`, `idle with 2 queued prompts` | Idle status, screen draft and the prompt queue |
| `unknown` | The available data cannot tell the cases apart |

`reasonSource` in the JSON says where each answer came from. **The transcript alone cannot detect a pending permission request**: a tool call without a result looks the same whether it is running or waiting for approval. The registry `waitingFor` value is not a documented interface and may be absent or change between Claude Code versions.

### Cost

- If the transcript has a `cost-state` record, the last one provides the dollar total and the per-model usage. In the transcripts examined, that total **already includes the subagents**, so subagent cost is never added on top of it.
- Subagent transcripts (under the session's `subagents/` folder) provide a breakdown, which is always an estimate and is part of the total.
- Usage is estimated only where data is missing: no `cost-state` at all (common while a session is still on its first run, because the record is written when the process stops), messages newer than the record, or a subagent model that the record does not mention. Estimates use a built-in table of list prices.
- Usage is counted once per `message.id`. Raw transcript lines repeat it and are never summed.
- In the text views, `~` marks a value that is wholly or partly estimated and `+` marks an incomplete one (for example an unknown model). Estimates can be low, mainly with subagents, because transcripts do not hold every billed token. They ignore web search fees and discounts, and they include any history copied into the transcript from an earlier session. This is not a billing statement.

### Subagents

Subagent state is derived from the `Agent` and `Task` calls, their results (`completed` or `async_launched`), completion notices and the child transcript files. **"Running" can lag behind reality.** A background subagent counts as running only if its transcript was written in the last two minutes, so a quiet one shows as `async_launched`, and one that just stopped may still show as running.

### Duration, idle time, context and files

- **Duration** comes from the registry start time, falling back to the process age and then to `cost-state`. **Idle time** is shown only for an `idle` registry status and counts from its last status change.
- **Context usage is approximate.** It is computed from the token counts of the last model message and an assumed window size for the model. The exact figure is shown by the Claude Code status line and is not stored in the transcript. Set `TMUX_SESSIONS_CONTEXT_WINDOW` if your window differs. It is unavailable right after a compaction.
- **Files** are the names (not paths) of recent files from `Read`, `Edit`, `Write`, `Grep` and `Glob` calls in the main conversation, at most eight, passed through the redactor. For `Grep` and `Glob` only a path argument that names a file counts.
- **Branch** is read live with `git`; without it, the branch recorded in the transcript is used.

## Safety

The tool observes. It does not control.

- **tmux allowlist.** The tmux client refuses any subcommand other than `list-sessions`, `list-panes`, `capture-pane` and `display-message`.
- **No interaction with sessions.** It never sends keys, attaches or kills anything.
- **Key files stay closed.** It reads `~/.claude/sessions/*.json` and never opens `~/.claude/sessions/*.key`. Messaging socket paths in the registry are not read into any output.
- **No process arguments in output.** Command lines are read to find Claude processes and the `--remote-control` flag. They are never printed.
- **Secret redaction.** Screen contents, conversation text, tool inputs and results, task headings, summaries and the first line of `DONE` files pass through a redactor. It covers private keys, common API token formats (Anthropic, OpenAI, GitHub, AWS, Google, Slack), JWTs, bearer headers, credentials in URLs and connection strings, secret-looking assignments and some high-entropy strings.

**Limits of redaction.** It is pattern based, so it can miss secrets. Some metadata is displayed without passing through it: session names, full paths in the text views and CLI JSON, branch names in `branch` when read from git, the dialog title shown next to `waiting`, and subagent descriptions in logs. Review output before you share it.

Besides the optional tmux, the tool may run `ps` (only without `psutil`), `git branch --show-current` (branch name) and, for long logs in a terminal, your pager (`$PAGER`, default `less`). It writes no files of its own.

## Install

Requirements:

- Python 3 (standard library only)
- Claude Code, in a version that supports plugin hook modules
- Optional: tmux (live screen and pane), `psutil` (process inspection, recommended on macOS and Windows) and `git` (live branch names)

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

`list` and `show` accept `--json` and `--color`.

Exit codes: `0` success, `2` session not found (or invalid arguments), `3` tmux is installed but did not respond. A missing tmux binary or server is not an error.

### JSON

`list --json` prints one object with `schemaVersion`, `generatedAt` and `sessions`. `show --json` prints one session object plus `schemaVersion` and `screenTail`. The header line of `logs --json` carries `schemaVersion` too. The current version is `1`. Within a version, fields are only added.

| Fields | Content |
|---|---|
| `name`, `createdAt`, `activityAt`, `attached`, `pane`, `claude`, `state`, `stateDetail`, `summary`, `runDir`, `startScript`, `taskFile`, `statusFiles`, `branch`, `transcript`, `cwd`, `lastActivity` | Same as 0.1. `pane` is `null` outside tmux. `claude.rcKnown` is new: when `false`, `claude.rc` could not be determined |
| `source` | `tmux` or `registry` |
| `reason`, `reasonSource`, `pendingTools`, `queuedPrompts` | Why the session is in its state |
| `durationSec`, `durationSource`, `idleSec` | Duration and idle time |
| `cost` | `usd`, `estimated`, `incomplete`, `source`, `recordedUsd`, `estimatedExtraUsd`, `models`, `subagents` |
| `context` | `approximate` (always `true`), `tokens`, `assumedWindow`, `percent`, `model` |
| `subagents` | `total`, `running`, `completed`, `failed`, `asyncLaunched`, `unknown`, `items` (up to 20) |
| `branchSource`, `files`, `filesTotal` | Branch origin and recent file names |

Values that are not available are `null`. `state` can now also be `unknown`.

The CLI JSON is for local use and still contains full paths. Use the MCP server for a view without them.

### MCP server (optional, off by default)

The plugin does not register or start any MCP server. To use it, point an MCP client at the explicit command, for example from a clone of this repository:

```bash
claude mcp add tmux-sessions -- python3 /path/to/claude-tmux-sessions/plugin/bin/tmux-sessions mcp
```

It speaks JSON-RPC over stdio, uses only the standard library and offers four read-only tools: `list_sessions`, `get_session`, `get_logs` and `get_cost`. There are no write tools. Results give directory and file names instead of full paths, and omit process IDs, socket paths, screen contents and key files. Text passes through the redactor and a path shortener. Both are pattern based: an unusual path (for example one with spaces outside the session directory and your home directory) or secret can slip through. Whatever a client reads this way, including conversation text from `get_logs`, goes to that client.

## How it works

1. **The core** is the Claude Code session registry (`~/.claude/sessions/*.json`) and the transcripts (`~/.claude/projects/*/*.jsonl`). Entries whose process is gone, or whose process start does not match, are ignored. The working directory recorded in these files is used; project folder names are never decoded back into paths.
2. **Processes** are inspected with `psutil` when installed, otherwise through `/proc`, otherwise with a basic fallback (`ps` on macOS and other POSIX systems, the Win32 API on Windows). The fallback does not read command lines, so Remote Control shows as unknown.
3. **tmux**, when present, adds sessions, panes and the visible screen. Registry entries are matched to panes; if a pane has no match, its process tree is searched for a `claude` process. Live sessions outside tmux are listed under their registry name.
4. **State** combines the registry status with the screen when there is one: a `waiting` status, a busy indicator (`esc to interrupt`), an open dialog or an unsent draft.
5. **Run information** is optional and applies to tmux sessions. A `start*.sh` script is taken from the pane's start command, or found under the run roots (up to three directory levels deep) by a matching `--name`. From it the tool derives the task file (`$(cat FILE)` in the script). The summary is the first line of the task file, falling back to the directory and git branch, then the session name.
6. **Status files** in the run directory are listed if present: `DONE` and `REPORT.md`, or, for a `task-<role>.md` task file, `DONE-<role>`, `REPORT-<role>.md` and `critic-output-<role>.md`.
7. **Logs** come from the transcript, matched by session ID, then by conversation title, with the tmux scrollback as the last resort.

The plugin's panel is a thin front end: it calls the Python CLI with `--json` and renders the result. Data is polled: it refreshes when you open a view or press **Refresh**.

The transcript and registry formats are internal to Claude Code and can change between versions.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `TMUX_SESSIONS_RUN_ROOTS` | `~/projects` | Directories searched for `start*.sh` run scripts, separated by `:` (`;` on Windows) |
| `TMUX_SESSIONS_CLAUDE_HOME` | `~/.claude` | Claude Code data directory |
| `TMUX_SESSIONS_PROC` | `/proc` | Alternative process filesystem. Setting another location overrides `psutil` |
| `TMUX_SESSIONS_TMUX` | `tmux` | tmux binary to run |
| `TMUX_SESSIONS_CONTEXT_WINDOW` | by model | Context window size, in tokens, for the approximate usage bar |

## Platform support

| Platform | Status |
|---|---|
| Linux | Supported and tested |
| WSL | Supported. It behaves as Linux, and sees the sessions running inside the same WSL distribution |
| macOS | Supported without `/proc`. **Tested only in simulated environments, not on a real Mac.** Installing `psutil` is recommended; without it the tool uses `ps` and Remote Control shows as unknown |
| Native Windows | Supported without tmux. **Tested only in simulated environments, not on a real Windows machine.** Installing `psutil` is recommended |

Notes for native Windows: run the CLI as `python plugin\bin\tmux-sessions`. The panel tries `python3` and then `python`. The `sessions-text` skill runs the script through its shebang line, which needs a shell that supports it. Live screen and pane features require tmux and are therefore unavailable.

## Roadmap

### v0.2 (done)

A cross-platform core with optional tmux and `psutil`, reasons, cost with subagents, subagent state, duration and idle time, approximate context usage, files and branch, versioned JSON and the optional read-only MCP server.

### v0.3 (planned, not implemented)

- Optional hooks (permission, notification, subagent, stop, session end) and, if it makes sense, a local webhook
- A `watch` command that emits JSON
- A cache of the exact context figure obtained through a hook
- Detection of errors and loops
- Optional control, as a separate package that is off by default: send a prompt, approve or deny a permission, stop a session. It would use official paths only, require explicit activation and a list of allowed sessions, log every action and show the tool, with arguments hidden, before approval. Control can run code in your repositories. The core stays read-only even with it installed

## Development and tests

```bash
pytest -q                            # Python tests (requires pytest; psutil is optional)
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
