import type { LogEventJson, LogFilter, SessionJson } from '../types'

// Palette: Okabe-Ito (color-blind safe). Icon + word always carry the meaning too.
export const COLORS = {
  active: '#009E73',
  waiting: '#E69F00',
  idle: '#999999',
  'no-claude': '#D55E00',
  unknown: '#CC79A7',
  rc: '#56B4E9',
  user: '#0072B2',
  assistant: '#009E73',
  system: '#E69F00',
  tool: '#8A8A8A',
  error: '#D55E00',
} as const

export const ICON = { active: '●', waiting: '◐', idle: '○', 'no-claude': '✕', unknown: '?' } as const

type UI = { Box: any; Text: any; Button: any }
export type ListHandlers = { onOpen: (name: string) => void; onRefresh: () => void; onClose: () => void }
export type DetailHandlers = { onLogs: (name: string) => void; onBack: () => void; onRefresh: (name: string) => void }
export type LogsHandlers = {
  onToggleTool: (id: string) => void
  onToggleFilter: (k: keyof LogFilter) => void
  onOlder: () => void
  onBack: () => void
  onRefresh: () => void
  onExpandAll: (ids: string[], open: boolean) => void
}

export function fmtDuration(s: number): string {
  s = Math.max(0, Math.floor(s))
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  const m = Math.floor((s % 3600) / 60)
  const two = (n: number) => String(n).padStart(2, '0')
  if (d) return `${d}d${two(h)}h`
  if (h) return `${h}h${two(m)}m`
  if (m) return `${m}m`
  return `${s}s`
}

export function stateLabel(s: SessionJson): string {
  const d = s.stateDetail
  if (s.state === 'active') return 'active'
  if (s.state === 'waiting') return d ? `waiting: ${d}` : 'waiting'
  if (s.state === 'idle') return d && d.startsWith('draft') ? 'idle (draft)' : 'idle'
  if (s.state === 'unknown') return 'unknown'
  return d ? `no claude (${d})` : 'no claude'
}

export function costLabel(c: SessionJson['cost']): string {
  if (!c || c.usd == null) return '?'
  return (c.estimated ? '~' : '') + '$' + c.usd.toFixed(2) + (c.incomplete ? '+' : '')
}

export function contextBar(c: SessionJson['context']): string {
  if (!c || c.percent == null) return 'unavailable'
  const full = Math.min(20, Math.round(c.percent / 5))
  return `[${'█'.repeat(full)}${'░'.repeat(20 - full)}] ~${Math.round(c.percent)}% (approximate)`
}

export function footerText(list: SessionJson[]): string {
  const c = (k: string) => list.filter(s => s.state === k).length
  const n = list.length
  const text = `${n} ${n === 1 ? 'session' : 'sessions'} · ${c('active')} active · ${c('waiting')} waiting · ${c('idle')} idle · ${c('no-claude')} no claude`
  return c('unknown') ? `${text} · ${c('unknown')} unknown` : text
}

const home = (p: string | null) => (p ? p.replace(/^(\/home\/[^/]+|\/Users\/[^/]+|[A-Za-z]:\\Users\\[^\\]+)/, '~') : '—')

export function ListView(ui: UI, p: { sessions: SessionJson[]; filter: string | null; nowSec: number; cols: number }, h_: ListHandlers) {
  const { Box, Text, Button } = ui
  const w = Math.min(24, Math.max(7, ...p.sessions.map(s => s.name.length)))
  const sw = Math.max(6, ...p.sessions.map(s => stateLabel(s).length))
  const room = Math.max(8, p.cols - (4 + 2 + w + 2 + sw + 2 + 6 + 2 + 2 + 2 + 9 + 6))
  const cut = (t: string) => (t.length <= room ? t : t.slice(0, room - 1) + '…')
  return (
    <Box flexDirection="column">
      <Text bold>
        Tmux sessions{p.filter ? ` · filter "${p.filter}"` : ''}
      </Text>
      <Text dimColor>{footerText(p.sessions)}</Text>
      <Text dimColor>{'  ' + 'SESSION'.padEnd(w) + '  ' + 'STATE'.padEnd(sw) + '  TIME    RC  COST     CTX   SUMMARY'}</Text>
      {p.sessions.map(s => (
        <Box key={'row-' + s.name}>
          <Text color={COLORS[s.state]}>{ICON[s.state] + ' '}</Text>
          <Button key={s.name} plain label={s.name.slice(0, w).padEnd(w)} onPress={() => h_.onOpen(s.name)} />
          <Text color={COLORS[s.state]} bold={s.state === 'active'}>{'  ' + stateLabel(s).padEnd(sw)}</Text>
          <Text dimColor>{'  ' + fmtDuration(p.nowSec - s.createdAt).padEnd(6)}</Text>
          <Text color={s.claude?.rc ? COLORS.rc : undefined} dimColor={!s.claude?.rc}>
            {'  ' + (s.claude?.rc ? 'RC' : '—') + '  '}
          </Text>
          <Text dimColor>{costLabel(s.cost).padEnd(9)}</Text>
          <Text dimColor>{(s.context?.percent != null ? `~${Math.round(s.context.percent)}%` : '?').padEnd(6)}</Text>
          <Text dimColor>{cut(s.summary)}</Text>
        </Box>
      ))}
      <Box gap={2} marginTop={1}>
        <Button key="refresh" label="Refresh" onPress={h_.onRefresh} />
        <Button key="close" label="Close" role="dismiss" onPress={h_.onClose} />
      </Box>
    </Box>
  )
}

export function DetailView(ui: UI, p: { info: SessionJson; nowSec: number }, hd: DetailHandlers) {
  const { Box, Text, Button } = ui
  const s = p.info
  const block = (title: string, ...lines: string[]) => (
    <Box flexDirection="column" marginTop={1}>
      <Text bold>{title}</Text>
      {lines.map(l => (
        <Text>{'  ' + l}</Text>
      ))}
    </Box>
  )
  const age = (t: number) => fmtDuration(p.nowSec - t) + ' ago'
  return (
    <Box flexDirection="column">
      <Text>
        <Text color={COLORS[s.state]}>{ICON[s.state]} </Text>
        <Text bold>{s.name}</Text>
        <Text color={COLORS[s.state]}>{'  ' + stateLabel(s)}</Text>
      </Text>
      {block('Summary', s.summary)}
      {block('State', stateLabel(s) + (s.claude?.statusUpdatedAt ? ` · updated ${age(s.claude.statusUpdatedAt)}` : ''))}
      {block('Reason', s.reason ?? 'unknown')}
      {block(
        'Time',
        [
          s.pane === null ? '' : `tmux: ${fmtDuration(p.nowSec - s.createdAt)}`,
          s.claude?.etimeSec != null ? `claude: ${fmtDuration(s.claude.etimeSec)}` : '',
          s.durationSec != null ? `session: ${fmtDuration(s.durationSec)}` : '',
          s.idleSec != null ? `idle: ${fmtDuration(s.idleSec)}` : '',
        ].filter(Boolean).join(' · ') || 'unavailable',
      )}
      {block('Cost', s.cost ? `${costLabel(s.cost)} (${s.cost.source})` : 'unavailable')}
      {block('Context (approximate)', contextBar(s.context))}
      {block(
        'Subagents',
        s.subagents?.total ? `${s.subagents.total} total · ${s.subagents.running} running (can lag) · ${s.subagents.completed} completed` : 'none',
        ...(s.subagents?.items ?? []).slice(0, 5).map(a => `${a.state}: ${a.description || a.id || '?'}`),
      )}
      {block('Files', s.files?.length ? s.files.join(', ') : 'none')}
      <Box flexDirection="column" marginTop={1}>
        <Text bold>Remote Control</Text>
        <Text color={s.claude?.rc ? COLORS.rc : undefined}>{'  ' + (s.claude ? (s.claude.rc ? 'on' : s.claude.rcKnown === false ? 'unknown' : 'off') : '—')}</Text>
      </Box>
      {block('Run directory', home(s.runDir), ...(s.startScript ? ['script: ' + home(s.startScript)] : []), ...(s.taskFile ? ['task:   ' + home(s.taskFile)] : []))}
      {block('Worktree', home(s.cwd) + (s.branch ? ` @ ${s.branch}` : ''))}
      {block('Status files', ...(s.statusFiles.length ? s.statusFiles.map(f => `${f.name} · ${age(f.mtime)}${f.firstLine ? ' · ' + f.firstLine : ''}`) : ['—']))}
      {block('Transcript', s.transcript ? `${home(s.transcript.path)} · ${Math.round(s.transcript.sizeBytes / 1024)} KB` : '—')}
      <Box flexDirection="column" marginTop={1}>
        <Text bold>Screen</Text>
        {(s.screenTail ?? []).map(l => (
          <Text dimColor>{'  ' + l}</Text>
        ))}
      </Box>
      <Box gap={2} marginTop={1}>
        <Button key="logs" label="Logs" variant="primary" onPress={() => hd.onLogs(s.name)} />
        <Button key="back" label="Back" onPress={hd.onBack} />
        <Button key="refresh" label="Refresh" onPress={() => hd.onRefresh(s.name)} />
      </Box>
    </Box>
  )
}

const hhmm = (ts: string) => {
  const d = new Date(ts)
  return isNaN(d.getTime()) ? '     ' : d.toTimeString().slice(0, 5)
}

export function visibleEvents(events: LogEventJson[], f: LogFilter): LogEventJson[] {
  return events.filter(e => {
    if (e.kind === 'user') return f.user
    if (e.kind === 'assistant' || e.kind === 'thinking') return f.assistant
    if (e.kind === 'system' || e.kind === 'meta') return f.system
    return f.tools
  })
}

export function LogsView(
  ui: UI,
  p: { name: string; events: LogEventJson[]; expanded: string[]; filter: LogFilter; page: number; source: string },
  hl: LogsHandlers,
) {
  const { Box, Text, Button } = ui
  const evs = visibleEvents(p.events, p.filter)
  const toolIds = evs.filter(e => e.kind === 'tool_call' && e.toolId).map(e => e.toolId as string)
  const results = new Map<string, LogEventJson>()
  for (const e of p.events) if (e.kind === 'tool_result' && e.toolId) results.set(e.toolId, e)
  const rows: any[] = []
  let lastMsg: string | null = null
  const chip = (k: keyof LogFilter, label: string, color: string) => (
    <Button key={'f-' + k} onPress={() => hl.onToggleFilter(k)}>
      <Text color={p.filter[k] ? color : undefined} dimColor={!p.filter[k]} bold={p.filter[k]}>
        {(p.filter[k] ? '[✓ ' : '[ ') + label + ']'}
      </Text>
    </Button>
  )
  for (const e of evs) {
    const t = hhmm(e.ts)
    if (e.kind === 'user') {
      lastMsg = null
      rows.push(
        <Box key={'u' + e.seq} flexDirection="column" marginTop={1}>
          <Text>
            <Text dimColor>{t}  </Text>
            <Text backgroundColor={COLORS.user} color="#FFFFFF" bold>{' ▶ YOU '}</Text>
          </Text>
          <Text>{'         ' + e.text}</Text>
        </Box>,
      )
    } else if (e.kind === 'assistant' || e.kind === 'thinking') {
      const head = e.msgId !== lastMsg || e.msgId == null
      lastMsg = e.msgId
      const model = (e.model ?? '').replace('claude-', '').split('-')[0]
      rows.push(
        <Box key={'a' + e.seq} flexDirection="column" marginTop={head ? 1 : 0}>
          {head && (
            <Text>
              <Text dimColor>{t}  </Text>
              <Text color={COLORS.assistant} bold>{'◆ CLAUDE' + (model ? ' · ' + model : '')}</Text>
            </Text>
          )}
          <Text dimColor={e.kind === 'thinking'} italic={e.kind === 'thinking'}>
            {'         ' + (e.kind === 'thinking' ? '… thinking: ' : '') + e.text}
          </Text>
        </Box>,
      )
    } else if (e.kind === 'system' || e.kind === 'meta') {
      lastMsg = null
      rows.push(
        <Box key={'s' + e.seq} marginTop={1}>
          <Text dimColor>{t + '  '}</Text>
          <Text color={COLORS.system} bold>{'■ SYSTEM  '}</Text>
          <Text color={COLORS.system}>{e.text}</Text>
        </Box>,
      )
    } else if (e.kind === 'tool_call') {
      const id = e.toolId ?? String(e.seq)
      const open = p.expanded.includes(id)
      const res = e.toolId ? results.get(e.toolId) : undefined
      const resTxt = res ? (res.isError ? `↳ error · ${res.extraLines} lines` : '↳ ok') : ''
      rows.push(
        <Box key={'t' + id} flexDirection="column">
          <Button key={'tb' + id} onPress={() => hl.onToggleTool(id)}>
            <Text color={COLORS.tool}>{(open ? '▾ ' : '▸ ') + '⚙ ' + (e.tool ?? '') + '  ' + e.text + '  '}</Text>
            <Text color={res?.isError ? COLORS.error : COLORS.tool} dimColor={!res?.isError}>{resTxt}</Text>
          </Button>
          {open && e.detail && e.detail.split('\n').slice(0, 40).map(l => <Text dimColor>{'         ' + l}</Text>)}
          {open && res && res.text.split('\n').slice(0, 20).map(l => <Text dimColor>{'           ' + l}</Text>)}
        </Box>,
      )
    }
  }
  return (
    <Box flexDirection="column">
      <Text bold>{`Logs · ${p.name} · ${p.source} · page ${p.page}`}</Text>
      <Box gap={1}>
        {chip('user', 'You', COLORS.user)}
        {chip('assistant', 'Claude', COLORS.assistant)}
        {chip('system', 'System', COLORS.system)}
        {chip('tools', 'Tools', COLORS.tool)}
      </Box>
      <Box gap={2}>
        <Button key="older" label="Older" onPress={hl.onOlder} />
        <Button key="expand" label="Expand all" onPress={() => hl.onExpandAll(toolIds, true)} />
        <Button key="collapse" label="Collapse all" onPress={() => hl.onExpandAll(toolIds, false)} />
        <Button key="refresh" label="Refresh" onPress={hl.onRefresh} />
        <Button key="back" label="Back" onPress={hl.onBack} />
      </Box>
      {rows}
    </Box>
  )
}

export function HelpView(ui: UI) {
  const { Box, Text } = ui
  const lines = [
    '/sessions                      list all sessions (alias /ss)',
    '/sessions <filter>             filter by part of the name (accepts *)',
    '/sessions <name>               session detail',
    '/sessions logs <name> [opts]   colored conversation (--tail N, --only user,claude,system,tools,',
    '                               --tools expanded, --search TEXT, --errors, --thinking, --page P)',
    '/sessions help                 this help',
    'Run roots: TMUX_SESSIONS_RUN_ROOTS (path-separator separated, default ~/projects)',
  ]
  return (
    <Box flexDirection="column">
      <Text bold>Claude sessions · help</Text>
      {lines.map(l => (
        <Text>{l}</Text>
      ))}
    </Box>
  )
}
