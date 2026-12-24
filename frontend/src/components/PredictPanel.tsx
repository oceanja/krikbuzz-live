import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../api'
import { useAuth } from '../auth'
import type { StreamView } from '../stream'
import type { LeaderRow, Prediction } from '../types'

const BUCKETS = [
  { id: '0-5', label: '0–5', hint: 'quiet over' },
  { id: '6-10', label: '6–10', hint: 'steady' },
  { id: '11+', label: '11+', hint: 'big over' },
]

export function LeaderboardList({ rows, me, compact }: { rows: LeaderRow[]; me: LeaderRow | null; compact?: boolean }) {
  const meInList = me && rows.some((r) => r.userId === me.userId)
  if (rows.length === 0) {
    return <p className="muted small">No points yet. Predictions are scored when each over ends.</p>
  }
  return (
    <ol className={`board${compact ? ' board--compact' : ''}`}>
      {rows.map((r) => (
        <li key={r.userId} className={me?.userId === r.userId ? 'board__me' : undefined}>
          <span className="board__rank num">{r.rank}</span>
          <span className="board__name">{r.name}{me?.userId === r.userId && <span className="muted"> (you)</span>}</span>
          {!compact && <span className="muted small num">{r.exact} exact / {r.predictions}</span>}
          <span className="board__pts num">{r.points}</span>
        </li>
      ))}
      {me && !meInList && (
        <li className="board__me board__me--outside">
          <span className="board__rank num">{me.rank ?? '–'}</span>
          <span className="board__name">You</span>
          {!compact && <span className="muted small num">{me.exact} exact / {me.predictions}</span>}
          <span className="board__pts num">{me.points}</span>
        </li>
      )}
    </ol>
  )
}

export function PredictPanel({ view, matchId }: { view: StreamView; matchId: string }) {
  const { user } = useAuth()
  const [mine, setMine] = useState<Prediction[]>([])
  const [total, setTotal] = useState(0)
  const [board, setBoard] = useState<{ leaderboard: LeaderRow[]; me: LeaderRow | null } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)
  const w = view.window
  const last = view.balls[view.balls.length - 1]

  const refresh = useCallback(() => {
    api<{ leaderboard: LeaderRow[]; me: LeaderRow | null }>(`/api/matches/${matchId}/leaderboard?limit=5`)
      .then(setBoard).catch(() => undefined)
    if (user) {
      api<{ predictions: Prediction[]; totalPoints: number }>(`/api/matches/${matchId}/predictions`)
        .then((r) => { setMine(r.predictions); setTotal(r.totalPoints) }).catch(() => undefined)
    }
  }, [matchId, user])

  // Refresh after every scored over (over_result / leaderboard messages).
  const tick = view.overResults.length + (view.leaderboard ? view.leaderboard.length : 0)
  useEffect(() => { refresh() }, [refresh, tick])

  const picked = w ? mine.find((p) => p.runNo === w.runNo && p.innings === w.innings && p.over === w.over) : undefined
  const lastResult = view.overResults[view.overResults.length - 1]
  const lastMine = lastResult && mine.find((p) => p.runNo === lastResult.runNo && p.innings === lastResult.innings &&
    p.over === lastResult.over)

  // Countdown: the window locks when the next over's first ball is bowled.
  const legalInOver = last ? view.balls.filter((b) => b.innings === last.innings && b.over === last.over && b.isLegal).length : 0
  const ballsLeft = last && w && w.innings === last.innings && w.over === last.over + 1 ? 6 - legalInOver : null
  const secs = ballsLeft !== null && view.snapshot ? Math.round((ballsLeft * view.snapshot.intervalMs) / 1000) : null

  async function submit(bucket: string) {
    if (!w) return
    setBusy(bucket)
    setMsg(null)
    try {
      await api(`/api/matches/${matchId}/predictions`, { body: { innings: w.innings, over: w.over, bucket } })
      setMsg({ kind: 'ok', text: `Locked in ${bucket} for over ${w.over}. Scored when the over ends.` })
      refresh()
    } catch (e) {
      setMsg({ kind: 'err', text: (e as ApiError).message })
      refresh()
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="panel">
      <h2 className="panel__title">Predict the next over</h2>
      {!w && <p className="muted">Predictions open for the next over in a moment…</p>}
      {w && (
        <div className="predict" aria-live="polite">
          <p className="predict__over">
            Runs in <strong>over {w.over}</strong> of innings {w.innings}
            {w.runNo !== view.snapshot?.runNo && <span className="tag">next match</span>}
          </p>
          <p className="muted small">
            Locks when over {w.over} starts
            {ballsLeft !== null && ballsLeft > 0 && <> · about <strong className="num">{ballsLeft}</strong> ball{ballsLeft === 1 ? '' : 's'} (~{secs}s) left</>}
            {ballsLeft === 0 && <> · <strong>locks with the next ball</strong></>}
          </p>
          {ballsLeft !== null && (
            <div className="countdown" aria-hidden="true">
              <span style={{ width: `${((6 - ballsLeft) / 6) * 100}%` }} />
            </div>
          )}
          {!user ? (
            <p><Link to={`/login?next=/match/${matchId}`}>Log in</Link> to predict and climb the leaderboard.</p>
          ) : picked ? (
            <div className="predict__picked">
              <span>Your pick: <strong className="num">{picked.bucket} runs</strong></span>
              <span className="predict__picked-badge">✓ locked</span>
            </div>
          ) : (
            <div className="buckets" role="group" aria-label={`Runs in over ${w.over}`}>
              {BUCKETS.map((b) => (
                <button key={b.id} className="bucket" onClick={() => submit(b.id)} disabled={busy !== null}
                  aria-label={`${b.label} runs — 10 points if correct`}>
                  <span className="bucket__pts">+10 pts</span>
                  <span className="bucket__label num">{b.label}</span>
                  <span className="bucket__hint">{busy === b.id ? 'Saving…' : b.hint}</span>
                </button>
              ))}
            </div>
          )}
          <p className="muted xsmall">Exact bucket → 10 pts · adjacent → 3 pts · two away → 0. Wides, no-balls and byes count.</p>
        </div>
      )}
      {msg && <p className={msg.kind === 'ok' ? 'note note--ok' : 'note note--err'} role="alert">{msg.text}</p>}

      {lastResult && (
        <div className={`note over-result${lastMine?.points ? ' note--ok' : ''}`} role="status">
          <span>Over {lastResult.over} · <strong className="num">{lastResult.runs} runs</strong> <span className="muted">({lastResult.bucket})</span></span>
          {lastMine && lastMine.points !== null && (
            <span className={`over-result__pts${lastMine.points > 0 ? ' over-result__pts--won' : ''}`}>
              {lastMine.points > 0 ? `+${lastMine.points} pts` : 'No points'}
            </span>
          )}
        </div>
      )}

      <h3 className="panel__sub">Leaderboard <Link className="small" to={`/match/${matchId}/leaderboard`}>see all</Link></h3>
      {board ? <LeaderboardList rows={board.leaderboard} me={board.me} compact /> : <p className="muted small">Loading…</p>}

      {user && mine.length > 0 && (
        <>
          <h3 className="panel__sub">Your predictions <span className="muted small num">{total} pts</span></h3>
          <ul className="mypreds">
            {mine.slice(0, 8).map((p) => (
              <li key={p.id}>
                <span>Inn {p.innings} · over {p.over}</span>
                <span className="num">{p.bucket}</span>
                <span className="num muted">{p.overRuns !== null ? `${p.overRuns} runs` : p.status === 'void' ? 'void' : 'pending'}</span>
                <span className={`num pts${p.points ? ' pts--won' : ''}`}>{p.points !== null ? `+${p.points}` : '…'}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}
