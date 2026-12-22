import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { LeaderboardList } from '../components/PredictPanel'
import { usePolling } from '../hooks'
import type { LeaderRow } from '../types'

export default function Leaderboard() {
  const { id = 'demo' } = useParams()
  const { data, error } = usePolling(
    () => api<{ leaderboard: LeaderRow[]; me: LeaderRow | null; totalFans: number }>(`/api/matches/${id}/leaderboard?limit=50`),
    5000, [id])
  return (
    <div className="page">
      <p><Link to={`/match/${id}`}>← Match centre</Link></p>
      <h1 className="page__title">Leaderboard</h1>
      <p className="muted">Points across every match played here. Right bucket 10, neighbouring bucket 3.</p>
      {error && !data && <p className="note note--err" role="alert">{error}</p>}
      {!data && !error && <div className="card skeleton" aria-busy="true">Loading…</div>}
      {data && (
        <div className="card">
          <p className="small muted">{data.totalFans} fan{data.totalFans === 1 ? '' : 's'} with points</p>
          <LeaderboardList rows={data.leaderboard} me={data.me} />
        </div>
      )}
    </div>
  )
}
