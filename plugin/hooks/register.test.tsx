import { expect, test } from 'claude-code/testing'

import { parseArgs } from './args'

const NAMES = ['demo-api', 'docs-site']

const session = (name: string, state: string, detail: string | null = null) => ({
  name, createdAt: 0, state, stateDetail: detail, summary: 'summary ' + name,
  claude: { pid: 1, sessionId: 's', name, status: 'idle', statusUpdatedAt: 0, etimeSec: 10, rc: true },
  runDir: null, startScript: null, taskFile: null, statusFiles: [], branch: null, cwd: '/x', transcript: null,
})

const PANE = (surface: 'terminal' | 'desktop' | 'vscode' | 'mobile') =>
  ({
    plugin: 'tmux-sessions', component: 'Pane', requestId: 'sessions', surface,
    props: { title: 'Tmux sessions', isFocused: false, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 30 }, view: {} },
  }) as const

const stored = (v: unknown) => ({ value: { value: { shape: 'view-1', value: v }, version: 1 } })

test('parseArgs: list, detail, filter, logs, help', async () => {
  expect(parseArgs('', NAMES)).toEqual({ view: 'list' })
  expect(parseArgs('demo-api', NAMES)).toEqual({ view: 'detail', name: 'demo-api' })
  expect(parseArgs('demo', NAMES)).toEqual({ view: 'list', filter: 'demo' })
  expect(parseArgs('logs docs-site --tail 50', NAMES)).toEqual({ view: 'logs', name: 'docs-site', opts: ['--tail', '50'] })
  expect(parseArgs('docs-site --logs --errors', NAMES)).toEqual({ view: 'logs', name: 'docs-site', opts: ['--errors'] })
  expect(parseArgs('help', NAMES)).toEqual({ view: 'help' })
})

test('the list shows the icon and state of each session', async ($, on) => {
  on('state.get', () => stored({ kind: 'list', filter: null, sessions: [session('alpha', 'active'), session('beta', 'waiting', 'Rewind')] }))
  const ui = await $.ui.mount(PANE('terminal'))
  const first = await ui.find({ type: 'Text', text: /●/ })
  expect(first?.text).toContain('●')
  expect(await ui.find({ type: 'Text', text: /waiting: Rewind/ })).toBeTruthy()
  await ui.unmount()
})

test('logs: user label, tool call collapsed with ▸', async ($, on) => {
  const ev = (o: object) => ({ seq: 1, ts: '2026-01-01T14:02:00Z', text: '', sub: null, tool: null, toolId: null, isError: null, msgId: null, model: null, extraLines: 0, detail: null, ...o })
  on('state.get', (_, e) => {
    if ((e as any).key === 'view') return stored({ kind: 'logs', name: 'x', page: 1, tail: 200, source: 'transcript', opts: [], events: [
      ev({ kind: 'user', text: 'hi' }), ev({ seq: 2, kind: 'tool_call', tool: 'Bash', toolId: 't1', text: 'ls' }) ] })
    return { value: { value: { shape: 'old', value: null }, version: 1 } }
  })
  const ui = await $.ui.mount(PANE('terminal'))
  expect(await ui.find({ type: 'Text', text: /YOU/ })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /▸ ⚙ Bash/ })).toBeTruthy()
  await ui.unmount()
})

test('command without a pane falls back to text', async ($, on) => {
  on('command.register', () => ({ value: { command: 'sessions' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('process.run', () => ({ value: { exitCode: 0, stderr: '', isStdoutTruncated: false, isStderrTruncated: false, stdout: JSON.stringify({ sessions: [session('alpha', 'active')] }) } }))
  on('ui.open', () => ({ value: { isPlaced: false, reason: 'no surface' } }))
  on('state.get', () => ({ value: { value: { shape: 'old', value: null }, version: 0 } }))
  on('state.set', () => ({ value: { isSet: true, version: 1 } }) as any)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: false })
  const r = await $.command.run({ command: 'sessions', args: '' } as any)
  expect(r.isTextDisplayOnly).toBe(true)
  expect(typeof r.text).toBe('string')
})
