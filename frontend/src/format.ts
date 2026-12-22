import type { Ball } from './types'

export function chipLabel(b: Ball): string {
  if (b.wicket) return 'W'
  const t = b.extras.type
  if (t === 'wide') return b.extras.runs > 1 ? `${b.extras.runs}wd` : 'wd'
  if (t === 'noball') return b.runs ? `nb+${b.runs}` : 'nb'
  if (t === 'bye') return `${b.extras.runs}b`
  if (t === 'legbye') return `${b.extras.runs}lb`
  return b.runs === 0 ? '•' : String(b.runs)
}

export function chipKind(b: Ball): string {
  if (b.wicket) return 'wicket'
  if (b.extras.type) return 'extra'
  if (b.runs === 6) return 'six'
  if (b.runs === 4) return 'four'
  if (b.runs === 0) return 'dot'
  return 'run'
}

export function outcome(b: Ball): string {
  if (b.wicket) {
    const w = b.wicket
    if (w.kind === 'caught') return w.fielder === b.bowler ? 'OUT, caught and bowled' : `OUT, caught by ${w.fielder}`
    if (w.kind === 'run out') return `${w.playerOut} RUN OUT${w.fielder ? ` (${w.fielder})` : ''}`
    if (w.kind === 'stumped') return `OUT, stumped by ${w.fielder}`
    return `OUT, ${w.kind}`
  }
  const t = b.extras.type
  if (t === 'wide') return b.extras.runs > 1 ? `${b.extras.runs} wides` : 'wide'
  if (t === 'noball') return b.runs ? `no-ball, ${b.runs} off the bat` : 'no-ball'
  if (t === 'bye') return `${b.extras.runs} bye${b.extras.runs > 1 ? 's' : ''}`
  if (t === 'legbye') return `${b.extras.runs} leg bye${b.extras.runs > 1 ? 's' : ''}`
  if (b.runs === 4) return 'FOUR'
  if (b.runs === 6) return 'SIX'
  if (b.runs === 0) return 'no run'
  return `${b.runs} run${b.runs > 1 ? 's' : ''}`
}

export function surname(name: string): string {
  const parts = name.split(' ')
  return parts[parts.length - 1]
}

export function announce(b: Ball): string {
  return `${b.display}: ${surname(b.bowler)} to ${surname(b.batter)}, ${outcome(b)}. ` +
    `${b.board.battingTeam} ${b.score.runs} for ${b.score.wickets} after ${b.score.overs} overs.`
}

export function timeAgo(iso: string, now: number): string {
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  if (s < 10) return 'now'
  if (s < 60) return `${s}s`
  const m = Math.round(s / 60)
  return m < 60 ? `${m}m` : `${Math.round(m / 60)}h`
}
