import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { usePolling } from '../hooks'

interface Bat { name: string; runs: number; balls: number; fours: number; sixes: number; howOut: string; strikeRate: number }
interface Bowl { name: string; overs: string; runs: number; wickets: number; dots: number; wides: number; noballs: number; economy: number }
interface Inn {
  innings: number; battingTeam: string; runs: number; wickets: number; overs: string; runRate: number
  batting: Bat[]; bowling: Bowl[]; extras: Record<string, number>
  fallOfWickets: { wicket: number; runs: number; overs: string; player: string }[]
}
interface Card {
  runNo: number; result: string | null; battingFirst: string; battingSecond: string; innings: Inn[]
  summaries: { innings: number; text: string; highlights: { title: string; text: string }[] }[]
  recentResults: { run_no: number; result: string }[]
}

export default function Scorecard() {
  const { id = 'demo' } = useParams()
  const { data, error } = usePolling(() => api<Card>(`/api/matches/${id}/scorecard`), 5000, [id])
  return (
    <div className="page">
      <p><Link to={`/match/${id}`}>← Match centre</Link></p>
      <h1 className="page__title">Scorecard</h1>
      {error && !data && <p className="note note--err" role="alert">{error}</p>}
      {!data && !error && <div className="card skeleton" aria-busy="true">Loading scorecard…</div>}
      {data && (
        <>
          <p className="muted">{data.battingFirst} vs {data.battingSecond} · match #{data.runNo}
            {data.result && <> · <strong>{data.result}</strong></>}</p>
          {data.innings.length === 0 && <div className="card empty">No balls bowled yet.</div>}
          {data.innings.map((inn) => {
            const s = data.summaries.find((x) => x.innings === inn.innings)
            return (
              <section className="card" key={inn.innings} aria-labelledby={`inn-${inn.innings}`}>
                <h2 id={`inn-${inn.innings}`}>
                  {inn.battingTeam} <span className="num">{inn.runs}/{inn.wickets}</span>{' '}
                  <span className="muted num small">({inn.overs} ov, RR {inn.runRate.toFixed(2)})</span>
                </h2>
                {s && <p className="small">{s.text}</p>}
                <div className="tablewrap">
                  <table>
                    <caption className="sr-only">Batting, innings {inn.innings}</caption>
                    <thead><tr><th scope="col">Batter</th><th scope="col"></th><th scope="col">R</th><th scope="col">B</th><th scope="col">4s</th><th scope="col">6s</th><th scope="col">SR</th></tr></thead>
                    <tbody>
                      {inn.batting.map((b) => (
                        <tr key={b.name}>
                          <th scope="row">{b.name}</th><td className="muted small">{b.howOut}</td>
                          <td className="num"><strong>{b.runs}</strong></td><td className="num">{b.balls}</td>
                          <td className="num">{b.fours}</td><td className="num">{b.sixes}</td><td className="num">{b.strikeRate}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="small">Extras <strong className="num">{inn.extras.total}</strong>{' '}
                  <span className="muted">(wd {inn.extras.wide}, nb {inn.extras.noball}, b {inn.extras.bye}, lb {inn.extras.legbye})</span></p>
                <div className="tablewrap">
                  <table>
                    <caption className="sr-only">Bowling, innings {inn.innings}</caption>
                    <thead><tr><th scope="col">Bowler</th><th scope="col">O</th><th scope="col">R</th><th scope="col">W</th><th scope="col">Dots</th><th scope="col">Econ</th></tr></thead>
                    <tbody>
                      {inn.bowling.map((b) => (
                        <tr key={b.name}>
                          <th scope="row">{b.name}</th><td className="num">{b.overs}</td><td className="num">{b.runs}</td>
                          <td className="num"><strong>{b.wickets}</strong></td><td className="num">{b.dots}</td><td className="num">{b.economy}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {inn.fallOfWickets.length > 0 && (
                  <p className="small muted">Fall of wickets: {inn.fallOfWickets.map((f) => `${f.wicket}-${f.runs} (${f.player}, ${f.overs})`).join(', ')}</p>
                )}
              </section>
            )
          })}
          {data.recentResults.length > 0 && (
            <section className="card">
              <h2>Recent results</h2>
              <ul>{data.recentResults.map((r) => <li key={r.run_no}>Match #{r.run_no}: {r.result}</li>)}</ul>
            </section>
          )}
        </>
      )}
    </div>
  )
}
