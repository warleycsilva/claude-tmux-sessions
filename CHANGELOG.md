# Changelog

## 0.2.0

### Added

- Live sessions outside tmux are listed, using the session registry and the transcripts.
- Support for systems without `/proc`: `psutil` when installed, otherwise a standard library fallback. macOS and native Windows were tested only in simulated environments.
- A reason for each session state, with its source.
- Cost per session including subagents, with estimates marked.
- Subagent count and state. "Running" can lag.
- Duration and idle time.
- Approximate context usage.
- Recently touched file names and the branch from the transcript when `git` is unavailable.
- `schemaVersion` in JSON output, plus new fields. `claude.rcKnown` says whether the Remote Control flag could be determined.
- An optional read-only MCP server, started only with `tmux-sessions mcp`.
- The `unknown` state, for sessions with no screen and no registry status.

### Changed

- tmux is optional. A missing binary or server no longer ends with exit code 3; a tmux that does not respond still does.
- `TMUX_SESSIONS_RUN_ROOTS` uses the platform path separator.
- Files are read as UTF-8 on every platform.

### Fixed

- Listing no longer fails on systems without `/proc`.
- The log reader no longer depends on `os.pread`, which Windows does not have.

## 0.1.1

- Earlier release: tmux session list, detail view and conversation logs on Linux and WSL.
