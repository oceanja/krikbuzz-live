import { memo, useEffect, useMemo, useRef } from 'react'
import type { StreamView } from '../stream'
import type { Ball, InningsSummary } from '../types'
import { chipKind, outcome, surname } from '../format'
import { BallChip } from './Scoreboard'

interface OverGroup {
  innings: number
  over: number
  balls: Ball[]
  runs: number
  wickets: number
  bowler: string
}

const BallRow = memo(function BallRow({ b, text, source, highlighted }: {
  b: Ball; text?: string; source?: string; highlighted: boolean
}) {
  const kind = chipKind(b)
  const borderClass = b.wicket ? ' ballrow--w' : kind === 'six' ? ' ballrow--six' : kind === 'four' ? ' ballrow--four' : ''
  return (
    <li id={`ball-${b.seq}`} className={`ballrow${highlighted ? ' ballrow--hl' : ''}${borderClass}`}
      tabIndex={highlighted ? -1 : undefined}>
      <BallChip b={b} />
      <div className="ballrow__body">
        <div className="ballrow__head">
          <span className="num ballrow__ov">{b.display}</span>
          <span>{surname(b.bowler)} to {surname(b.batter)}, <strong>{outcome(b)}</strong></span>
          <span className="ballrow__seq num" title="Sequence number">#{b.seq}</span>
        </div>
        {text ? (
          <p className="ballrow__text">
            {text}
            {source === 'ai' && <span className="tag tag--ai" title="Written by AI from this ball's facts, then checked">AI</span>}
          </p>
        ) : (
          <p className="ballrow__text muted">…</p>
        )}
      </div>
    </li>
  )
})

function SummaryCard({ s, onSeq }: { s: InningsSummary; onSeq: (seq: number) => void }) {
  return (
    <article className="summary">
      <h2 className="summary__title">
        End of innings {s.innings}: {s.totals.team} {s.totals.runs}/{s.totals.wickets}{' '}
        <span className="muted">({s.totals.overs} ov)</span>
      </h2>
      <p>
        {s.text}
        {s.source === 'ai' && <span className="tag tag--ai">AI</span>}
      </p>
      <ul className="summary__hl">
        {s.highlights.map((h) => (
          <li key={h.title}>
            <span className="muted small">{h.title}</span> <strong>{h.text}</strong>
            {h.seqs.length > 0 && (
              <button className="linkbtn small" onClick={() => onSeq(h.seqs[h.seqs.length - 1])}>
                see ball
              </button>
            )}
          </li>
        ))}
      </ul>
      {s.innings === 1 && s.target && <p className="small">Target: <strong className="num">{s.target}</strong></p>}
    </article>
  )
}

export function Feed({ view, highlightSeq, onSeq }: {
  view: StreamView; highlightSeq: number | null; onSeq: (seq: number) => void
}) {
  const groups = useMemo(() => {
    const map = new Map<string, OverGroup>()
    for (const b of view.balls) {
      const k = `${b.innings}-${b.over}`
      let g = map.get(k)
      if (!g) {
        g = { innings: b.innings, over: b.over, balls: [], runs: 0, wickets: 0, bowler: b.bowler }
        map.set(k, g)
      }
      g.balls.push(b)
      g.runs += b.totalRuns
      if (b.wicket) g.wickets++
    }
    return [...map.values()].reverse()
  }, [view.balls])

  const listRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (highlightSeq === null) return
    const el = document.getElementById(`ball-${highlightSeq}`)
    if (el) {
      el.scrollIntoView({ block: 'center', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
      el.focus({ preventScroll: true })
    }
  }, [highlightSeq])

  if (!view.snapshot) return <div className="card"><p className="muted" aria-busy="true">Loading balls…</p></div>
  if (view.balls.length === 0) {
    return (
      <div className="card empty">
        <p>No balls yet in this match.</p>
        <p className="muted small">The next delivery arrives within 3 seconds.</p>
      </div>
    )
  }
  const summaries = view.summaries
  const inningsList = [...new Set(groups.map((g) => g.innings))]
  return (
    <div className="feed" ref={listRef}>
      {inningsList.map((inn) => {
        const s = summaries.find((x) => x.innings === inn)
        return (
          <section key={inn} aria-label={`Innings ${inn}`}>
            {s && <SummaryCard s={s} onSeq={onSeq} />}
            {groups.filter((g) => g.innings === inn).map((g) => (
              <div className="overgroup" key={`${g.innings}-${g.over}`}>
                <h2 className="overgroup__head">
                  <span>Over {g.over}</span>
                  <span className="muted small">{surname(g.bowler)} · {g.runs} run{g.runs === 1 ? '' : 's'}
                    {g.wickets ? ` · ${g.wickets} wkt` : ''}</span>
                </h2>
                <ol className="overgroup__balls" reversed>
                  {[...g.balls].reverse().map((b) => {
                    const c = view.commentary.get(b.seq)
                    return <BallRow key={b.seq} b={b} text={c?.text} source={c?.source} highlighted={b.seq === highlightSeq} />
                  })}
                </ol>
              </div>
            ))}
          </section>
        )
      })}
    </div>
  )
}
