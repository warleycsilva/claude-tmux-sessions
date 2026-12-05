export type ClaudeJson = { pid: number; sessionId: string; name: string | null; status: string | null; statusUpdatedAt: number | null; etimeSec: number | null; rc: boolean }
export type SessionJson = {
  name: string
  createdAt: number
  state: 'active' | 'waiting' | 'idle' | 'no-claude'
  stateDetail: string | null
  summary: string
  claude: ClaudeJson | null
  runDir: string | null
  startScript: string | null
  taskFile: string | null
  statusFiles: { name: string; mtime: number; firstLine: string | null }[]
  branch: string | null
  cwd: string | null
  transcript: { path: string; sizeBytes: number; mtime: number } | null
  screenTail?: string[]
}
export type LogEventJson = {
  seq: number
  ts: string
  kind: 'user' | 'assistant' | 'system' | 'meta' | 'thinking' | 'tool_call' | 'tool_result'
  text: string
  sub: string | null
  tool: string | null
  toolId: string | null
  isError: boolean | null
  msgId: string | null
  model: string | null
  extraLines: number
  detail: string | null
}
export type LogFilter = { user: boolean; assistant: boolean; system: boolean; tools: boolean }
export type View =
  | { kind: 'none' }
  | { kind: 'list'; sessions: SessionJson[]; filter: string | null }
  | { kind: 'detail'; info: SessionJson }
  | { kind: 'logs'; name: string; events: LogEventJson[]; page: number; tail: number; source: string; opts: string[] }
  | { kind: 'help' }
  | { kind: 'error'; message: string }

declare module 'claude-code' {
  interface PluginState {
    'tmux-sessions': { view: Shaped<View>; expanded: Shaped<string[]>; logFilter: Shaped<LogFilter> }
  }
}
