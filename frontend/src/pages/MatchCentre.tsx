import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AskPanel } from '../components/AskPanel'
import { ChatPanel } from '../components/ChatPanel'
import { Feed } from '../components/Feed'
import { PredictPanel } from '../components/PredictPanel'
import { CatchUpToast, Scoreboard } from '../components/Scoreboard'
import { announce } from '../format'
import { useMatchStream, useMediaQuery } from '../hooks'

type Tab = 'feed' | 'predict' | 'chat' | 'ask'
const LABELS: Record<Tab, string> = { feed: '📋 Feed', predict: '🎯 Predict', chat: '💬 Chat', ask: '✨ Ask' }

export default function MatchCentre() {
  const { id = 'demo' } = useParams()
  const [view, stream] = useMatchStream(id)
  const wide = useMediaQuery('(min-width: 960px)')
  const tabs: Tab[] = wide ? ['predict', 'chat', 'ask'] : ['feed', 'predict', 'chat', 'ask']
  const [tab, setTab] = useState<Tab>('feed')
  const active: Tab = tabs.includes(tab) ? tab : tabs[0]
  const [highlight, setHighlight] = useState<number | null>(null)
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  // Receipts: jump to a ball in the feed.
  const showSeq = useCallback((seq: number) => {
    if (!wide) setTab('feed')
    setHighlight(null)
    window.setTimeout(() => setHighlight(seq), 30)
  }, [wide])

  // Screen readers: announce each new live ball, politely.
  const [spoken, setSpoken] = useState('')
  const last = view.balls[view.balls.length - 1]
  useEffect(() => {
    if (last && !last.replay) setSpoken(announce(last))
  }, [last])

  useEffect(() => {
    document.title = view.snapshot ? `${view.snapshot.title} · Krikbuzz Live` : 'Krikbuzz Live'
  }, [view.snapshot])

  function onTabKey(e: KeyboardEvent) {
    const i = tabs.indexOf(active)
    let next = i
    if (e.key === 'ArrowRight') next = (i + 1) % tabs.length
    else if (e.key === 'ArrowLeft') next = (i - 1 + tabs.length) % tabs.length
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = tabs.length - 1
    else return
    e.preventDefault()
    setTab(tabs[next])
    tabRefs.current[tabs[next]]?.focus()
  }

  if (view.error && !view.snapshot) {
    return (
      <div className="card empty" role="alert">
        <p>Couldn't load this match: {view.error}</p>
        <p className="muted small">Retrying automatically… <Link to="/">Back to matches</Link></p>
      </div>
    )
  }

  const panel = (t: Tab) => {
    switch (t) {
      case 'feed': return <Feed view={view} highlightSeq={highlight} onSeq={showSeq} />
      case 'predict': return <PredictPanel view={view} matchId={id} />
      case 'chat': return <ChatPanel view={view} matchId={id} />
      case 'ask': return <AskPanel matchId={id} onSeq={showSeq} />
    }
  }

  return (
    <div className="centre">
      <div className="sr-only" aria-live="polite" aria-atomic="true">{spoken}</div>
      <CatchUpToast view={view} stream={stream} />
      <div className="centre__left">
        <div className="sticky">
          <Scoreboard view={view} stream={stream} />
        </div>
        <nav className="sublinks" aria-label="Match pages">
          <Link to={`/match/${id}/scorecard`}>Scorecard</Link>
          <Link to={`/match/${id}/leaderboard`}>Leaderboard</Link>
          <Link to="/status">Live status</Link>
        </nav>
        {wide && <Feed view={view} highlightSeq={highlight} onSeq={showSeq} />}
      </div>
      <div className="centre__right">
        <div className="tabs" role="tablist" aria-label="Match centre" onKeyDown={onTabKey}>
          {tabs.map((t) => (
            <button key={t} role="tab" id={`tab-${t}`} aria-controls={`panel-${t}`} aria-selected={active === t}
              tabIndex={active === t ? 0 : -1} className={`tab${active === t ? ' tab--on' : ''}`}
              ref={(el) => { tabRefs.current[t] = el }} onClick={() => setTab(t)}>
              {LABELS[t]}
              {t === 'chat' && view.chat.length > 0 && <span className="tab__count num">{Math.min(99, view.chat.length)}</span>}
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`panel-${active}`} aria-labelledby={`tab-${active}`} className="tabpanel">
          {panel(active)}
        </div>
      </div>
    </div>
  )
}
