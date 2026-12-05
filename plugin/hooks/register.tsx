import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { LogEventJson, LogFilter, SessionJson, View } from '../types'
import { parseArgs } from './args'
import { DetailView, HelpView, ListView, LogsView, footerText } from './view'

const PANE = 'sessions'
const view = atom({ plugin: 'tmux-sessions', key: 'view' } as const, { kind: 'none' } as View, { shape: 'view-1' })
const expanded = atom({ plugin: 'tmux-sessions', key: 'expanded' } as const, [] as string[], { shape: 'expanded-1' })
const logFilter = atom({ plugin: 'tmux-sessions', key: 'logFilter' } as const, { user: true, assistant: true, system: true, tools: true } as LogFilter, {
  shape: 'logfilter-1',
})

const HELP_TEXT = [
  'Claude Code sessions (read-only)',
  '  /sessions (alias /ss)          list all sessions',
  '  /sessions <filter>             filter by part of the name (accepts *)',
  '  /sessions <name>               session detail',
  '  /sessions logs <name> [opts]   colored conversation (--tail N, --only user,claude,system,tools, --tools expanded, --search TEXT, --errors, --thinking, --page P)',
  '  Run roots: TMUX_SESSIONS_RUN_ROOTS (path-separator separated, default ~/projects)',
].join('\n')

async function cli($: any, args: string[]): Promise<string> {
  const run = (python: string) => $.process.run([python, `${$.plugin.root}/bin/tmux-sessions`, ...args], { timeoutMs: 15000 })
  // Native Windows usually has `python` rather than `python3`. 9009 and 127 mean the command was not found.
  let r: any
  try {
    r = await run('python3')
  } catch {
    r = undefined
  }
  if (!r || r.exitCode === 9009 || r.exitCode === 127) r = await run('python')
  if (r.exitCode !== 0) throw new Error((r.stderr || r.stdout || `exited with ${r.exitCode}`).split('\n')[0].slice(0, 200))
  return r.stdout
}

async function loadList($: any, filter: string | null): Promise<View> {
  const out = JSON.parse(await cli($, ['list', ...(filter ? [filter] : []), '--json']))
  return { kind: 'list', sessions: out.sessions as SessionJson[], filter }
}

async function loadDetail($: any, name: string): Promise<View> {
  return { kind: 'detail', info: JSON.parse(await cli($, ['show', name, '--json'])) as SessionJson }
}

async function loadLogs($: any, name: string, opts: string[], page: number): Promise<View> {
  const hasTail = opts.includes('--tail')
  const args = ['logs', name, '--json', ...opts, ...(hasTail ? [] : ['--tail', '200']), '--page', String(page)]
  const lines = (await cli($, args)).split('\n').filter(Boolean)
  const events: LogEventJson[] = []
  let source = 'transcript'
  for (const l of lines) {
    const o = JSON.parse(l)
    if (o.type === 'header') source = o.source
    else if (o.type === 'event') events.push(o as LogEventJson)
  }
  const tail = Number(opts[opts.indexOf('--tail') + 1]) || 200
  return { kind: 'logs', name, events, page, tail, source, opts }
}

const show = ($: any, v: View) => update($, view, () => v)
const fail = ($: any, e: unknown) => show($, { kind: 'error', message: String((e as Error)?.message ?? e) })

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const spec = {
      name: 'sessions',
      description: 'Claude Code sessions: state, reason, cost, context and logs',
      argumentHint: '[filter | name | logs <name>]',
      immediate: true,
    } as const
    try {
      await $.command.register({ ...spec, aliases: ['ss'] })
    } catch {
      await $.command.register(spec)
    }
    return next(e)
  })

  on('command.run', { command: 'sessions' }, async ($, e) => {
    try {
      const names = (JSON.parse(await cli($, ['list', '--json'])).sessions as SessionJson[]).map(s => s.name)
      const parsed = parseArgs(e.args ?? '', names)
      if (parsed.view === 'logs' && parsed.opts.some(o => o === '--follow' || o === '-f')) {
        throw new Error('--follow only exists in the CLI: tmux-sessions logs NAME --follow')
      }
      let v: View
      let textArgv: string[]
      if (parsed.view === 'help') {
        v = { kind: 'help' }
        textArgv = []
      } else if (parsed.view === 'detail') {
        v = await loadDetail($, parsed.name)
        textArgv = ['show', parsed.name]
      } else if (parsed.view === 'logs') {
        v = await loadLogs($, parsed.name, parsed.opts, 1)
        textArgv = ['logs', parsed.name, ...parsed.opts, '--no-pager']
      } else {
        v = await loadList($, parsed.filter ?? null)
        textArgv = ['list', ...(parsed.filter ? [parsed.filter] : [])]
      }
      await show($, v)
      const opened = await $.ui.open({ id: PANE, title: 'Tmux sessions' })
      if (!opened.isPlaced) {
        const text = textArgv.length ? (await cli($, [...textArgv, '--color', 'never'])).trimEnd() : HELP_TEXT
        return { text, isTextDisplayOnly: true }
      }
      if (v.kind === 'logs') await $.ui.scroll({ in: PANE, to: 'end' }).catch(() => undefined)
      const summary = v.kind === 'list' ? footerText(v.sessions) : v.kind === 'detail' ? v.info.name : v.kind === 'logs' ? `logs for ${v.name}` : 'help'
      return { text: `Tmux sessions panel opened · ${summary}`, isTextDisplayOnly: true }
    } catch (err) {
      return { text: `tmux-sessions failed: ${String((err as Error)?.message ?? err).slice(0, 200)}`, isTextDisplayOnly: true }
    }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const { Box, Text } = ui
    const v = await read($, view)
    const nowSec = Math.floor(Date.now() / 1000)
    const run = (p: Promise<View>) => p.then(x => show($, x)).catch(err => fail($, err))
    const back = () => run(loadList($, null))

    if (v.kind === 'list') {
      return ListView(ui, { sessions: v.sessions, filter: v.filter, nowSec, cols: e.props?.bodyColumns ?? 100 }, {
        onOpen: name => run(loadDetail($, name)),
        onRefresh: () => run(loadList($, v.filter)),
        onClose: () => void $.ui.close({ id: PANE }),
      })
    }
    if (v.kind === 'detail') {
      return DetailView(ui, { info: v.info, nowSec }, {
        onLogs: name => run(loadLogs($, name, [], 1)),
        onBack: back,
        onRefresh: name => run(loadDetail($, name)),
      })
    }
    if (v.kind === 'logs') {
      const exp = await read($, expanded)
      const filter = await read($, logFilter)
      return LogsView(ui, { name: v.name, events: v.events, expanded: exp, filter, page: v.page, source: v.source }, {
        onToggleTool: id => void update($, expanded, l => (l.includes(id) ? l.filter(x => x !== id) : [...l, id])),
        onToggleFilter: k => void update($, logFilter, f => ({ ...f, [k]: !f[k] })),
        onOlder: () => run(loadLogs($, v.name, v.opts, v.page + 1)),
        onBack: () => run(loadDetail($, v.name)),
        onRefresh: () => run(loadLogs($, v.name, v.opts, v.page)),
        onExpandAll: (ids, open) => void update($, expanded, () => (open ? ids : [])),
      })
    }
    if (v.kind === 'help') return HelpView(ui)
    if (v.kind === 'error') {
      return (
        <Box flexDirection="column">
          <Text color="#D55E00" bold>tmux-sessions failed</Text>
          <Text>{v.message}</Text>
        </Box>
      )
    }
    return <Text dimColor>Use /sessions to list tmux sessions.</Text>
  })
}
