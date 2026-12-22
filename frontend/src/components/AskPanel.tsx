import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../api'
import { useAuth } from '../auth'
import type { AskAnswer } from '../types'

const SUGGESTIONS = [
  'Who is the top scorer?',
  'How many runs in over 5?',
  'Who has taken the most wickets?',
  'How many sixes so far?',
  'What do they need to win?',
  'Who will win the toss tomorrow?',
]

// Minimal Web Speech API types (Chrome/Edge/Safari expose it with a webkit prefix).
interface SpeechRec {
  lang: string
  interimResults: boolean
  maxAlternatives: number
  start: () => void
  stop: () => void
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
}
type SpeechCtor = new () => SpeechRec
const SpeechRecognition: SpeechCtor | undefined =
  (window as unknown as { SpeechRecognition?: SpeechCtor; webkitSpeechRecognition?: SpeechCtor }).SpeechRecognition ??
  (window as unknown as { webkitSpeechRecognition?: SpeechCtor }).webkitSpeechRecognition

export function AskPanel({ matchId, onSeq }: { matchId: string; onSeq: (seq: number) => void }) {
  const { user } = useAuth()
  const [q, setQ] = useState('')
  const [history, setHistory] = useState<AskAnswer[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [listening, setListening] = useState(false)
  const recRef = useRef<SpeechRec | null>(null)

  async function ask(question: string) {
    if (!question.trim() || busy) return
    setBusy(true)
    setErr(null)
    try {
      const r = await api<AskAnswer>(`/api/matches/${matchId}/ask`, { body: { question } })
      setHistory((h) => [r, ...h].slice(0, 20))
      setQ('')
    } catch (e) {
      setErr((e as ApiError).message)
    } finally {
      setBusy(false)
    }
  }

  function voice() {
    if (!SpeechRecognition) return
    if (listening) {
      recRef.current?.stop()
      return
    }
    const rec = new SpeechRecognition()
    rec.lang = 'en-IN'
    rec.interimResults = false
    rec.maxAlternatives = 1
    rec.onresult = (e) => {
      const text = e.results[0][0].transcript
      setQ(text)
      ask(text)       // same endpoint as typed questions
    }
    rec.onerror = (e) => setErr(e.error === 'not-allowed' ? 'Microphone permission was denied.' : `Voice error: ${e.error}`)
    rec.onend = () => setListening(false)
    recRef.current = rec
    setListening(true)
    rec.start()
  }

  if (!user) {
    return (
      <div className="panel">
        <h2 className="panel__title">Ask the match</h2>
        <p className="small"><Link to={`/login?next=/match/${matchId}`}>Log in</Link> to ask questions. Every answer is
          computed from the stored balls and shows the balls it used.</p>
      </div>
    )
  }

  return (
    <div className="panel">
      <h2 className="panel__title">Ask the match</h2>
      <p className="muted small">Answers come from SQL over this match's balls, never from the AI's memory. Tap a receipt to see the ball.</p>
      <form className="ask__form" onSubmit={(e) => { e.preventDefault(); ask(q) }}>
        <label htmlFor="ask-input" className="sr-only">Your question</label>
        <input id="ask-input" value={q} maxLength={300} placeholder="e.g. who is the top scorer?"
          onChange={(e) => setQ(e.target.value)} autoComplete="off" />
        {SpeechRecognition && (
          <button type="button" className={`btn btn--icon${listening ? ' btn--rec' : ''}`} onClick={voice}
            aria-pressed={listening} aria-label={listening ? 'Stop listening' : 'Ask by voice'}>
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
              <path fill="currentColor" d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12h-2Z" />
            </svg>
          </button>
        )}
        <button className="btn" disabled={!q.trim() || busy}>{busy ? 'Thinking…' : 'Ask'}</button>
      </form>
      {listening && <p className="note" role="status">Listening… ask your question.</p>}
      <div className="suggest" aria-label="Suggested questions">
        {SUGGESTIONS.map((s) => (
          <button key={s} className="pill" onClick={() => ask(s)} disabled={busy}>{s}</button>
        ))}
      </div>
      {err && <p className="note note--err" role="alert">{err}</p>}
      <ol className="answers" aria-live="polite">
        {history.map((a, i) => (
          <li key={`${a.question}-${i}`} className={`answer${a.answerable ? '' : ' answer--refused'}`}>
            <p className="answer__q">{a.question}</p>
            <p className="answer__a">{a.answer}</p>
            <p className="answer__meta xsmall muted">
              {a.answerable
                ? <>Computed by SQL · question routed by {a.router === 'ai' ? 'AI' : 'rules'} · intent <code>{a.intent}</code></>
                : <>Refused: outside what this match's data can answer</>}
            </p>
            {a.evidence.length > 0 && (
              <div className="receipts">
                <span className="xsmall muted">
                  Receipts{a.evidenceCount > a.evidence.length ? ` (latest ${a.evidence.length} of ${a.evidenceCount})` : ''}:
                </span>
                {a.evidence.map((e) => (
                  <button key={e.seq} className="receipt" onClick={() => onSeq(e.seq)}>
                    <span className="num">#{e.seq}</span> {e.label}
                  </button>
                ))}
              </div>
            )}
          </li>
        ))}
      </ol>
    </div>
  )
}
