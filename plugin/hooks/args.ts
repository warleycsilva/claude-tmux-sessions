export type Parsed =
  | { view: 'list'; filter?: string }
  | { view: 'detail'; name: string }
  | { view: 'logs'; name: string; opts: string[] }
  | { view: 'help' }

const HELP = new Set(['help', '--help', '-h', '?'])

export function parseArgs(raw: string, knownNames: readonly string[]): Parsed {
  const text = raw.trim()
  if (text === '') return { view: 'list' }
  if (HELP.has(text.toLowerCase())) return { view: 'help' }
  if (knownNames.includes(text)) return { view: 'detail', name: text }
  const toks = text.split(/\s+/)
  const flagIdx = toks.findIndex(t => t.startsWith('--'))
  const head = flagIdx === -1 ? toks : toks.slice(0, flagIdx)
  const opts = flagIdx === -1 ? [] : toks.slice(flagIdx)
  if (head[0] === 'logs') {
    const name = head.slice(1).join(' ') || ''
    return { view: 'logs', name, opts }
  }
  const joined = head.join(' ')
  if (opts.includes('--logs')) {
    return { view: 'logs', name: joined, opts: opts.filter(o => o !== '--logs') }
  }
  if (knownNames.includes(joined) && opts.length === 0) return { view: 'detail', name: joined }
  return { view: 'list', filter: joined }
}
