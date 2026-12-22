import type { StreamView } from '../stream'
import { teamColor } from '../teamColors'

/** Stand-out #4: we own the simulator, so we replay the rest of the match 300 times
 *  after every over and show the real share of wins. No AI guess involved. */
export function WinProbability({ view }: { view: StreamView }) {
  const snap = view.snapshot
  const wp = view.winProb
  if (!snap || !wp || wp.runNo !== snap.runNo || snap.result) return null
  const order = [snap.battingFirst, snap.battingSecond].filter(Boolean) as { key: string; name: string; short: string }[]
  if (order.length !== 2) return null
  const [a, b] = order
  const pa = wp.teams[a.key] ?? 50
  const pb = wp.teams[b.key] ?? 50
  const hist = view.winHistory.filter((h) => typeof h[a.key] === 'number')
  const w = 120
  const h = 28
  const pts = hist.map((p, i) => `${(i / Math.max(1, hist.length - 1)) * w},${h - ((p[a.key] as number) / 100) * h}`)
  return (
    <div className="winprob">
      <div className="winprob__head">
        <span className="small">Win probability</span>
        <span className="muted xsmall">{wp.sims} simulated finishes after {wp.after} ov</span>
      </div>
      <div className="winprob__bar" role="img" aria-label={`${a.name} ${pa}%, ${b.name} ${pb}%`}>
        <span className="winprob__a" style={{ width: `${pa}%`, background: teamColor(a.key) }}>{a.short} {Math.round(pa)}%</span>
        <span className="winprob__b" style={{ width: `${pb}%`, background: teamColor(b.key) }}>{Math.round(pb)}% {b.short}</span>
      </div>
      {hist.length > 2 && (
        <svg className="winprob__spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
          <line x1="0" x2={w} y1={h / 2} y2={h / 2} className="winprob__mid" />
          <polyline points={pts.join(' ')} className="winprob__line" />
        </svg>
      )}
    </div>
  )
}
