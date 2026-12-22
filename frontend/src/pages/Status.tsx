import { api } from '../api'
import { usePolling } from '../hooks'

interface StatusData {
  status: string
  uptimeSec: number
  instance: string
  fans: number
  matches: { id: string; running: boolean; lastSeq: number; runNo: number; fans: number; intervalMs: number;
    ballsLastMinute: number; avgGapMs: number | null; maxGapMs: number | null; secondsSinceLastBall: number | null }[]
  delivery: { samples: number; p50Ms: number | null; p95Ms: number | null; p99Ms: number | null; maxMs: number | null;
    under1sPct: number | null; dbSaveP95Ms: number | null }
  replay: { reconnects: number; ballsReplayed: number; resets: number; dedupSkipped: number; slowClientsDropped: number }
  sequence: { clientReports: number; gapsDetected: number; gapsUnrepaired: number; duplicatesIgnored: number }
  ai: {
    configured: boolean
    commentary: { ai: number; fallback: number; rejectedByValidator: number; fallbackRatePct: number | null }
    ask: { answered: number; refused: number; routedByAI: number; routedByRules: number }
    moderation: Record<string, number>
    today: { text: { used: number; cap: number }; decision: { used: number; cap: number } }
  }
  db: { ok: boolean; pingMs: number }
}

interface Verify { consistent: boolean; innings: { innings: number; match: boolean; sql: { runs: number; wickets: number } }[];
  storedSeqs: { from: number; to: number; count: number; contiguous: boolean } }

function fmt(n: number | null | undefined, unit = '') {
  return n === null || n === undefined ? '–' : `${n}${unit}`
}

function Stat({ label, value, good, hint }: { label: string; value: string; good?: boolean; hint?: string }) {
  return (
    <div className={`stat${good === true ? ' stat--good' : good === false ? ' stat--bad' : ''}`}>
      <div className="stat__value num">{value}</div>
      <div className="stat__label">{label}</div>
      {hint && <div className="stat__hint xsmall muted">{hint}</div>}
    </div>
  )
}

export default function Status() {
  const { data, error } = usePolling(() => api<StatusData>('/api/status'), 2000)
  const verify = usePolling(() => api<Verify>('/api/matches/demo/verify'), 10000)
  const demo = data?.matches.find((m) => m.id === 'demo')
  const up = data ? `${Math.floor(data.uptimeSec / 3600)}h ${Math.floor((data.uptimeSec % 3600) / 60)}m` : '–'
  return (
    <div className="page">
      <h1 className="page__title">Live status</h1>
      <p className="muted">Measured on this server right now, refreshed every 2 seconds. Nothing here is estimated.</p>
      {error && !data && <p className="note note--err" role="alert">Status unavailable: {error}</p>}
      {!data && !error && <div className="card skeleton" aria-busy="true">Loading…</div>}
      {data && (
        <>
          <section className="card">
            <h2>Realtime delivery</h2>
            <div className="stats">
              <Stat label="Fans connected" value={String(data.fans)} />
              <Stat label="Last seq (demo)" value={fmt(demo?.lastSeq)} />
              <Stat label="p95 delivery" value={fmt(data.delivery.p95Ms, ' ms')} good={data.delivery.p95Ms === null ? undefined : data.delivery.p95Ms < 1000}
                hint="ball created → written to each fan's socket" />
              <Stat label="Slowest delivery" value={fmt(data.delivery.maxMs, ' ms')} good={data.delivery.maxMs === null ? undefined : data.delivery.maxMs < 1000}
                hint={`${data.delivery.samples} recent sends`} />
              <Stat label="Under 1 s" value={fmt(data.delivery.under1sPct, '%')} />
              <Stat label="Ball every" value={fmt(demo?.avgGapMs, ' ms')} good={demo?.maxGapMs ? demo.maxGapMs <= 3000 : undefined}
                hint={`max gap ${fmt(demo?.maxGapMs, ' ms')} (must be ≤ 3000)`} />
            </div>
          </section>
          <section className="card">
            <h2>No ball missed</h2>
            <div className="stats">
              <Stat label="Reconnect replays" value={String(data.replay.reconnects)} />
              <Stat label="Balls replayed" value={String(data.replay.ballsReplayed)} />
              <Stat label="Gaps seen by clients" value={String(data.sequence.gapsDetected)} hint="each repaired over REST" />
              <Stat label="Gaps left unrepaired" value={String(data.sequence.gapsUnrepaired)} good={data.sequence.gapsUnrepaired === 0} />
              <Stat label="Duplicates skipped" value={String(data.replay.dedupSkipped + data.sequence.duplicatesIgnored)} />
              <Stat label="Scoreboard = SQL" value={verify.data ? (verify.data.consistent ? 'Yes' : 'NO') : '…'}
                good={verify.data?.consistent} hint={verify.data ? `stored seqs ${verify.data.storedSeqs.from}–${verify.data.storedSeqs.to}, contiguous: ${verify.data.storedSeqs.contiguous ? 'yes' : 'no'}` : undefined} />
            </div>
          </section>
          <section className="card">
            <h2>AI health</h2>
            {!data.ai.configured && <p className="note">No AI key set: commentary uses the line bank and questions use keyword rules. Everything still works.</p>}
            <div className="stats">
              <Stat label="Commentary from AI" value={String(data.ai.commentary.ai)} />
              <Stat label="Fallback lines" value={String(data.ai.commentary.fallback)} hint={`fallback rate ${fmt(data.ai.commentary.fallbackRatePct, '%')}`} />
              <Stat label="AI lines rejected" value={String(data.ai.commentary.rejectedByValidator)} hint="contained a fact not in the ball" />
              <Stat label="Questions answered" value={String(data.ai.ask.answered)} hint={`${data.ai.ask.refused} refused`} />
              <Stat label="AI text calls today" value={`${data.ai.today.text.used}/${data.ai.today.text.cap}`} />
              <Stat label="AI decisions today" value={`${data.ai.today.decision.used}/${data.ai.today.decision.cap}`} />
            </div>
          </section>
          <p className="muted small">Server {data.status} · {data.instance} instance · up {up} · DB ping {data.db.pingMs} ms</p>
        </>
      )}
    </div>
  )
}
