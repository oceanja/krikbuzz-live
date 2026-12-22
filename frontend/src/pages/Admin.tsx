import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import type { ApiError } from '../api'
import { useAuth } from '../auth'
import { usePolling } from '../hooks'
import type { MatchListItem } from '../types'

const TEAMS = [['tigers', 'Thar Tigers'], ['kites', 'Konkan Kites'], ['bolts', 'Bengal Bolts'], ['monsoons', 'Malabar Monsoons']]

export default function Admin() {
  const { user } = useAuth()
  const [tick, setTick] = useState(0)
  const { data } = usePolling(() => api<MatchListItem[]>('/api/matches'), 3000, [tick])
  const [id, setId] = useState('final')
  const [a, setA] = useState('tigers')
  const [b, setB] = useState('kites')
  const [intervalMs, setIntervalMs] = useState(2500)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  if (!user) return <div className="page"><p><Link to="/login?next=/admin">Log in</Link> as an admin.</p></div>
  if (user.role !== 'admin') {
    return <div className="page"><p className="note note--err" role="alert">Admins only. (The server checks this too: a fan token gets 403.)</p></div>
  }

  async function act(matchId: string, body: Record<string, unknown>) {
    setMsg(null)
    try {
      const r = await api<{ action: string; status: string }>(`/api/matches/${matchId}/simulate`, { body })
      setMsg({ ok: true, text: `${matchId}: ${r.action} → ${r.status}` })
      setTick((t) => t + 1)
    } catch (e) {
      setMsg({ ok: false, text: (e as ApiError).message })
    }
  }

  return (
    <div className="page">
      <h1 className="page__title">Admin: simulator</h1>
      <form className="card form form--row" onSubmit={(e) => { e.preventDefault(); act(id, { action: 'start', teams: [a, b], intervalMs }) }}>
        <div className="field"><label htmlFor="mid">Match id</label>
          <input id="mid" value={id} onChange={(e) => setId(e.target.value.toLowerCase())} pattern="[a-z0-9-]{2,32}" /></div>
        <div className="field"><label htmlFor="ta">Team A</label>
          <select id="ta" value={a} onChange={(e) => setA(e.target.value)}>{TEAMS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></div>
        <div className="field"><label htmlFor="tb">Team B</label>
          <select id="tb" value={b} onChange={(e) => setB(e.target.value)}>{TEAMS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></div>
        <div className="field"><label htmlFor="iv">Ball every (ms)</label>
          <input id="iv" type="number" min={300} max={3000} step={100} value={intervalMs} onChange={(e) => setIntervalMs(Number(e.target.value))} /></div>
        <button className="btn btn--primary">Start match</button>
      </form>
      {msg && <p className={`note ${msg.ok ? 'note--ok' : 'note--err'}`} role="status">{msg.text}</p>}
      <ul className="matchlist">
        {data?.map((m) => (
          <li key={m.id} className="card">
            <h2 className="matchcard__title">{m.title} <span className="muted small">({m.id})</span></h2>
            <p className="small">Status: {m.status} · seq {m.lastSeq} · match #{m.runNo}</p>
            <div className="row">
              <button className="btn" onClick={() => act(m.id, { action: 'start' })}>Start</button>
              <button className="btn" onClick={() => act(m.id, { action: 'stop' })} disabled={m.isDemo}
                title={m.isDemo ? 'The demo match is always live' : undefined}>Stop</button>
              <button className="btn btn--ghost" onClick={() => act(m.id, { action: 'status' })}>Status</button>
              <Link className="btn btn--ghost" to={`/match/${m.id}`}>Open</Link>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
