import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../api'
import { useAuth } from '../auth'
import { timeAgo } from '../format'
import { useNow } from '../hooks'
import type { StreamView } from '../stream'

export function ChatPanel({ view, matchId }: { view: StreamView; matchId: string }) {
  const { user } = useAuth()
  const [text, setText] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [cooldownUntil, setCooldownUntil] = useState(0)
  const [sending, setSending] = useState(false)
  const now = useNow(1000)
  const listRef = useRef<HTMLOListElement>(null)
  const stick = useRef(true)

  useEffect(() => {
    const el = listRef.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [view.chat.length])

  const cooldown = Math.max(0, Math.ceil((cooldownUntil - now) / 1000))

  async function send(e: React.FormEvent) {
    e.preventDefault()
    if (!text.trim() || sending) return
    setSending(true)
    setErr(null)
    try {
      await api(`/api/matches/${matchId}/chat`, { body: { text } })
      setText('')
      stick.current = true
    } catch (ex) {
      const a = ex as ApiError
      if (a.status === 429) setCooldownUntil(Date.now() + (a.retryAfter ?? 5) * 1000)
      setErr(a.message)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="panel chat">
      <h2 className="panel__title">Fan chat</h2>
      <ol className="chat__list" ref={listRef} aria-label="Chat messages"
        onScroll={(e) => {
          const el = e.currentTarget
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
        }}>
        {view.chat.length === 0 && <li className="muted small chat__empty">No messages yet. Say hello!</li>}
        {view.chat.map((m) => (
          <li key={m.id} className={`chat__msg${m.userId === user?.id ? ' chat__msg--me' : ''}`}>
            <span className="chat__name">{m.name}</span>
            <span className="chat__text">{m.text}</span>
            <time className="chat__time muted xsmall" dateTime={m.time}>{timeAgo(m.time, now)}</time>
          </li>
        ))}
      </ol>
      {user ? (
        <form className="chat__form" onSubmit={send}>
          <label htmlFor="chat-input" className="sr-only">Message</label>
          <input id="chat-input" value={text} maxLength={280} autoComplete="off" placeholder="Say something about the match"
            onChange={(e) => setText(e.target.value)} aria-describedby="chat-help" />
          <button className="btn" disabled={!text.trim() || sending || cooldown > 0}>
            {cooldown > 0 ? `${cooldown}s` : 'Send'}
          </button>
          <p id="chat-help" className="xsmall muted chat__help">
            {text.length}/280 · 5 messages per 10 s · abuse is blocked by AI moderation
          </p>
        </form>
      ) : (
        <p className="small"><Link to={`/login?next=/match/${matchId}`}>Log in</Link> to chat with other fans.</p>
      )}
      {err && <p className="note note--err" role="alert">{err}</p>}
    </div>
  )
}
