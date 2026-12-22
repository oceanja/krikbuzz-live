import { useEffect, useState } from 'react'
import type { MatchStream, StreamView } from '../stream'
import type { Ball } from '../types'
import { chipKind, chipLabel, outcome } from '../format'
import { useNow } from '../hooks'
import { WinProbability } from './WinProbability'

export function BallChip({ b, size = 'md' }: { b: Ball; size?: 'sm' | 'md' }) {
  return (
    <span className={`chip chip--${chipKind(b)} chip--${size}`} title={`${b.display}: ${outcome(b)}`}>
      <span aria-hidden="true">{chipLabel(b)}</span>
      <span className="sr-only">{outcome(b)}</span>
    </span>
  )
}

function ConnectionBadge({ view, stream }: { view: StreamView; stream: MatchStream }) {
  const now = useNow(500)
  const left = Math.max(0, Math.ceil((view.offlineUntil - now) / 1000))
  const label = {
    connecting: 'Connecting…',
    live: 'Live',
    'catching-up': 'Catching up…',
    reconnecting: 'Reconnecting…',
    'offline-test': `Offline test · back in ${left}s`,
  }[view.conn]
  return (
    <div className="conn">
      <span className={`conn__dot conn__dot--${view.conn}`} aria-hidden="true" />
      <span className="conn__label">
        {label}
        {view.conn === 'live' && view.latencyMs !== null && (
          <span className="muted"> · {view.latencyMs < 1000 ? `${view.latencyMs} ms` : `${(view.latencyMs / 1000).toFixed(1)} s`}</span>
        )}
      </span>
      <button
        className="btn btn--ghost btn--xs"
        onClick={() => stream.loseNetwork(15)}
        disabled={view.conn !== 'live'}
        aria-describedby="lose-net-help"
      >
        Lose my network
      </button>
      <span id="lose-net-help" className="sr-only">
        Disconnects this page for 15 seconds, then reconnects and checks that no ball was missed.
      </span>
    </div>
  )
}

export function CatchUpToast({ view, stream }: { view: StreamView; stream: MatchStream }) {
  const c = view.catchUp
  useEffect(() => {
    if (!c) return
    const t = window.setTimeout(() => stream.dismissCatchUp(), 9000)
    return () => window.clearTimeout(t)
  }, [c, stream])
  if (!c) return null
  return (
    <div className={`toast ${c.missed ? 'toast--bad' : 'toast--good'}`} role="status">
      <strong>
        Caught up: {c.replayed} ball{c.replayed === 1 ? '' : 's'}, {c.missed} missed
      </strong>
      <span className="muted">
        {' '}· offline {c.offlineSeconds}s · seq {c.fromSeq + 1}–{c.toSeq} replayed in order
      </span>
      <button className="btn btn--ghost btn--xs" onClick={() => stream.dismissCatchUp()} aria-label="Dismiss">
        ✕
      </button>
    </div>
  )
}

function EventBurst({ view }: { view: StreamView }) {
  const [show, setShow] = useState<{ kind: string; seq: number } | null>(null)
  const ev = view.lastEvent
  useEffect(() => {
    if (!ev) return
    setShow(ev)
    const t = window.setTimeout(() => setShow(null), 1600)
    return () => window.clearTimeout(t)
  }, [ev])
  if (!show) return null
  const text = show.kind === 'six' ? 'SIX!' : show.kind === 'four' ? 'FOUR!' : 'WICKET!'
  return (
    <div className={`burst burst--${show.kind}`} aria-hidden="true" key={show.seq}>
      {text}
    </div>
  )
}

export function Scoreboard({ view, stream }: { view: StreamView; stream: MatchStream }) {
  const snap = view.snapshot
  const last = view.balls[view.balls.length - 1]
  if (!snap) return <div className="card scoreboard skeleton" aria-busy="true">Loading the match…</div>

  const board = last?.board ?? snap.board ?? null
  const score = last?.score ?? snap.score
  const innings = last?.innings ?? snap.innings ?? 1
  const team = board?.battingTeam ?? snap.score?.team ?? snap.battingFirst?.name
  const thisOver = last ? view.balls.filter((b) => b.innings === last.innings && b.over === last.over) : []
  const firstInnings = innings === 2
    ? (() => {
        const l1 = [...view.balls].reverse().find((b) => b.innings === 1)
        return l1 ? { team: l1.board.battingTeam, ...l1.score } : snap.innings1
      })()
    : null
  const overDone = last && thisOver.filter((b) => b.isLegal).length === 6

  return (
    <section className="card scoreboard" aria-labelledby="sb-title">
      <EventBurst view={view} />
      <div className="scoreboard__top">
        <h1 id="sb-title" className="scoreboard__title">{snap.title}</h1>
        <ConnectionBadge view={view} stream={stream} />
      </div>

      {score && (
        <div className="scoreboard__main">
          <div>
            <div className="scoreboard__team">{team}</div>
            <div className="scoreboard__score">
              <span className="num">{score.runs}/{score.wickets}</span>
              <span className="scoreboard__overs num">({score.overs})</span>
            </div>
          </div>
          <dl className="scoreboard__stats">
            <div><dt>Run rate</dt><dd className="num">{score.runRate.toFixed(2)}</dd></div>
            {board?.target !== undefined && (
              <>
                <div><dt>Target</dt><dd className="num">{board.target}</dd></div>
                <div><dt>Req. rate</dt><dd className="num">{board.requiredRate ?? '–'}</dd></div>
              </>
            )}
            <div><dt>Innings</dt><dd className="num">{innings}</dd></div>
          </dl>
        </div>
      )}

      {board?.target !== undefined && !snap.result && (board.need ?? 0) > 0 && (
        <p className="scoreboard__need">
          {team} need <strong className="num">{board.need}</strong> from <strong className="num">{board.ballsLeft}</strong> balls
        </p>
      )}
      {firstInnings && (
        <p className="muted small">First innings: {firstInnings.team} {firstInnings.runs}/{firstInnings.wickets} ({firstInnings.overs})</p>
      )}
      {snap.result && <p className="result" role="status">{snap.result}. Next match starts automatically.</p>}

      {board && !board.inningsOver && board.striker && (
        <div className="batters">
          <div className="batter batter--on">
            <span>{board.striker.name}<span aria-label="on strike">*</span></span>
            <span className="num">{board.striker.runs} <span className="muted">({board.striker.balls})</span></span>
          </div>
          {board.nonStriker && (
            <div className="batter">
              <span>{board.nonStriker.name}</span>
              <span className="num">{board.nonStriker.runs} <span className="muted">({board.nonStriker.balls})</span></span>
            </div>
          )}
          <div className="batter batter--bowler">
            <span>{board.bowler.name}</span>
            <span className="num">{board.bowler.wickets}/{board.bowler.runs} <span className="muted">({board.bowler.overs})</span></span>
          </div>
        </div>
      )}

      <div className="thisover">
        <span className="thisover__label">{last ? `Over ${last.over}${overDone ? ' (done)' : ''}` : 'This over'}</span>
        <div className="thisover__chips">
          {thisOver.length === 0 && <span className="muted small">Waiting for the first ball…</span>}
          {thisOver.map((b) => <BallChip key={b.seq} b={b} size="sm" />)}
        </div>
      </div>
      <WinProbability view={view} />
    </section>
  )
}
