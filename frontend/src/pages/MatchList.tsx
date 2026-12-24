import { Link } from 'react-router-dom'
import { api } from '../api'
import { usePolling } from '../hooks'
import type { MatchListItem } from '../types'

interface StatusMatch { running: boolean; lastSeq: number }
interface StatusData { fans: number; matches: StatusMatch[] }

export default function MatchList() {
  const { data, error } = usePolling(() => api<MatchListItem[]>('/api/matches'), 5000)
  const { data: status } = usePolling(() => api<StatusData>('/api/status'), 15000)

  const totalBalls = status?.matches.reduce((s, m) => s + m.lastSeq, 0) ?? 0
  const liveCount = status?.matches.filter(m => m.running).length ?? 0
  const watching = status?.fans ?? 0

  return (
    <div className="page">
      <h1 className="page__title">Live matches</h1>
      <p className="muted">Every ball reaches every fan within a second, and a fan who drops out catches up without missing one.</p>
      {status && (
        <div className="hero-stats">
          <div><div className="hero-stat__val">{liveCount}</div><div className="hero-stat__label">Live now</div></div>
          <div><div className="hero-stat__val">{totalBalls.toLocaleString()}</div><div className="hero-stat__label">Balls bowled</div></div>
          <div><div className="hero-stat__val">{watching}</div><div className="hero-stat__label">Watching</div></div>
        </div>
      )}
      {error && !data && <p className="note note--err" role="alert">Couldn't load matches: {error}. Retrying…</p>}
      {!data && !error && <div className="card skeleton" aria-busy="true">Loading matches…</div>}
      {data && data.length === 0 && <div className="card empty">No matches right now.</div>}
      <ul className="matchlist">
        {data?.map((m) => {
          const [teamA, teamB] = m.teams ?? []
          return (
          <li key={m.id}>
            <Link to={`/match/${m.id}`} className="card matchcard">
              <div className="matchcard__top">
                <span className={`badge badge--${m.status}`}>{m.status === 'live' ? '● LIVE' : m.status.toUpperCase()}</span>
                {m.isDemo && <span className="tag">always live</span>}
                <span className="muted small">{m.watching} watching</span>
              </div>
              {teamA && teamB && (
                <div className="matchcard__teams">
                  <span>{teamA.name}</span>
                  <span className="matchcard__vs">vs</span>
                  <span>{teamB.name}</span>
                </div>
              )}
              {m.score ? (
                <div className="matchcard__scores">
                  {m.innings === 2 && m.innings1 && (
                    <p className="matchcard__innings1">
                      <span className="muted">{m.innings1.team}</span>{' '}
                      <strong className="num">{m.innings1.runs}/{m.innings1.wickets}</strong>{' '}
                      <span className="muted num">({m.innings1.overs} ov)</span>
                    </p>
                  )}
                  <p className="matchcard__score">
                    <span>{m.score.team}</span>{' '}
                    <strong className="num">{m.score.runs}/{m.score.wickets}</strong>{' '}
                    <span className="muted num">({m.score.overs} ov)</span>
                    {m.innings === 2 && m.innings1 && (
                      <span className="matchcard__chase"> · need {Math.max(0, m.innings1.runs + 1 - m.score.runs)} more</span>
                    )}
                  </p>
                </div>
              ) : <p className="muted">Starting…</p>}
              {m.result && <p className="matchcard__result">{m.result}</p>}
              <span className="matchcard__cta">Open match centre →</span>
            </Link>
          </li>
          )
        })}
      </ul>
    </div>
  )
}
