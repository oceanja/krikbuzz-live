/**
 * MatchStream: the client half of "no fan ever misses a ball".
 *
 *  - Loads the scoreboard and this match's balls over REST, then opens
 *    /ws?matchId=..&since=<last seq shown>. The server replays anything missed
 *    before sending live balls.
 *  - Applies balls strictly in seq order: a seq it already has is ignored
 *    (duplicate); a jump ahead is a gap, repaired from GET /balls?since= before
 *    anything newer is shown.
 *  - Reconnects with backoff + jitter, so 100k phones don't all return at once.
 *  - loseNetwork() drops the socket on purpose, then proves the catch-up.
 */
import { api, wsUrl } from './api'
import type {
  Ball, ChatMsg, InningsSummary, LeaderRow, MatchSnapshot, OverResult, PredictionWindow, WinProb,
} from './types'

export type Conn = 'connecting' | 'live' | 'catching-up' | 'reconnecting' | 'offline-test'

export interface CatchUp {
  replayed: number
  missed: number
  offlineSeconds: number
  fromSeq: number
  toSeq: number
}

export interface StreamView {
  snapshot: MatchSnapshot | null
  balls: Ball[]
  commentary: Map<number, { text: string; source: 'ai' | 'fallback' }>
  lastSeq: number
  conn: Conn
  window: PredictionWindow | null
  chat: ChatMsg[]
  winProb: WinProb | null
  winHistory: Array<Record<string, number | string>>
  summaries: InningsSummary[]
  overResults: OverResult[]
  leaderboard: LeaderRow[] | null
  lastEvent: { kind: 'four' | 'six' | 'wicket'; seq: number } | null
  catchUp: CatchUp | null
  offlineUntil: number
  latencyMs: number | null
  stats: { gaps: number; dupes: number; reconnects: number; unrepaired: number }
  error: string | null
  version: number
}

const BACKOFF = [400, 1000, 2000, 4000, 8000]

export class MatchStream {
  readonly matchId: string
  private gen = 0
  private ws: WebSocket | null = null
  private listeners = new Set<() => void>()
  private stopped = false
  private retry = 0
  private retryTimer: number | undefined
  private staleTimer: number | undefined
  private telemetryTimer: number | undefined
  private offlineTimer: number | undefined
  private lastMessageAt = 0
  private seen = new Set<number>()
  private buffer = new Map<number, Ball>()
  private filling = false
  private pendingCatchUp: { fromSeq: number; startedAt: number } | null = null
  private clockOffset = 0
  private reported = { gaps: 0, dupes: 0, unrepaired: 0 }
  private ready = false

  view: StreamView = {
    snapshot: null, balls: [], commentary: new Map(), lastSeq: 0, conn: 'connecting', window: null, chat: [],
    winProb: null, winHistory: [], summaries: [], overResults: [], leaderboard: null, lastEvent: null,
    catchUp: null, offlineUntil: 0, latencyMs: null,
    stats: { gaps: 0, dupes: 0, reconnects: 0, unrepaired: 0 }, error: null, version: 0,
  }

  constructor(matchId: string) {
    this.matchId = matchId
  }

  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }

  getView = () => this.view

  private emit() {
    this.view = { ...this.view, version: this.view.version + 1 }
    this.listeners.forEach((l) => l())
  }

  // ------------------------------------------------------------ lifecycle

  async start() {
    this.stopped = false
    const gen = ++this.gen
    try {
      await this.loadSnapshot()
      await this.loadRunBalls()
      this.loadChat()
      this.loadSummaries()
      this.ready = true
    } catch (e) {
      if (gen !== this.gen || this.stopped) return
      this.view.error = (e as Error).message
      this.emit()
      this.retryTimer = window.setTimeout(() => this.start(), 3000)
      return
    }
    // stop() (or a second start()) ran while we were loading: let the newer call own the socket.
    if (gen !== this.gen || this.stopped) return
    this.connect()
    window.addEventListener('online', this.onOnline)
    document.addEventListener('visibilitychange', this.onVisible)
    this.staleTimer = window.setInterval(this.checkStale, 3000)
    this.telemetryTimer = window.setInterval(this.report, 60000)
  }

  stop() {
    this.stopped = true
    this.gen++
    window.clearTimeout(this.retryTimer)
    window.clearTimeout(this.offlineTimer)
    window.clearInterval(this.staleTimer)
    window.clearInterval(this.telemetryTimer)
    window.removeEventListener('online', this.onOnline)
    document.removeEventListener('visibilitychange', this.onVisible)
    this.ws?.close()
    this.ws = null
  }

  private onOnline = () => {
    if (!this.ws && !this.isOfflineTest()) this.reconnectNow()
  }

  private onVisible = () => {
    if (document.visibilityState === 'visible' && !this.ws && !this.isOfflineTest()) this.reconnectNow()
  }

  /** A phone that sleeps can hold a dead socket open: if nothing arrives for 10 s, start over. */
  private checkStale = () => {
    if (this.ws && this.view.conn === 'live' && Date.now() - this.lastMessageAt > 10000) {
      this.ws.close()
    }
  }

  private isOfflineTest() {
    return this.view.offlineUntil > Date.now()
  }

  // ------------------------------------------------------------ REST

  async loadSnapshot() {
    const snap = await api<MatchSnapshot>(`/api/matches/${encodeURIComponent(this.matchId)}`)
    this.view.snapshot = snap
    this.view.window = snap.predictionWindow ?? null
    this.view.winProb = snap.winProbability
    this.view.winHistory = snap.winHistory ?? []
    this.view.error = null
    this.emit()
  }

  private async loadRunBalls() {
    const snap = this.view.snapshot!
    const since = Math.max(0, snap.runStartSeq - 1)
    const res = await api<{ balls: Ball[] }>(`/api/matches/${this.matchId}/balls?since=${since}`)
    const balls = res.balls.filter((b) => b.runNo === snap.runNo)
    this.view.balls = balls
    this.view.commentary = new Map()
    for (const b of balls) {
      this.seen.add(b.seq)
      if (b.commentary) this.view.commentary.set(b.seq, b.commentary)
    }
    this.view.lastSeq = Math.max(snap.lastSeq, balls.length ? balls[balls.length - 1].seq : 0)
    this.emit()
  }

  private async loadChat() {
    try {
      const r = await api<{ messages: ChatMsg[] }>(`/api/matches/${this.matchId}/chat?limit=60`)
      this.view.chat = r.messages
      this.emit()
    } catch {
      /* chat history is optional */
    }
  }

  private async loadSummaries() {
    try {
      const r = await api<{ summaries: InningsSummary[] }>(`/api/matches/${this.matchId}/summaries`)
      const run = this.view.snapshot?.runNo
      this.view.summaries = r.summaries
        .map((s) => ({ ...s, runNo: (s as unknown as { run_no: number }).run_no ?? s.runNo }))
        .filter((s) => s.runNo === run)
      this.emit()
    } catch {
      /* optional */
    }
  }

  // ------------------------------------------------------------ socket

  private connect() {
    if (this.stopped) return
    this.view.conn = this.pendingCatchUp ? 'catching-up' : 'connecting'
    this.emit()
    const ws = new WebSocket(wsUrl(`/ws?matchId=${encodeURIComponent(this.matchId)}&since=${this.view.lastSeq}`))
    this.ws = ws
    ws.onmessage = (ev) => {
      this.lastMessageAt = Date.now()
      let msg: Record<string, unknown>
      try {
        msg = JSON.parse(ev.data)
      } catch {
        return
      }
      this.handle(msg)
    }
    ws.onclose = () => {
      if (this.ws !== ws) return
      this.ws = null
      if (this.stopped || this.isOfflineTest()) return
      this.view.stats.reconnects++
      this.pendingCatchUp ??= { fromSeq: this.view.lastSeq, startedAt: Date.now() }
      this.view.conn = 'reconnecting'
      this.emit()
      const base = BACKOFF[Math.min(this.retry, BACKOFF.length - 1)]
      this.retry++
      // Jitter spreads reconnects out when a whole stadium loses signal at once.
      this.retryTimer = window.setTimeout(() => this.connect(), base + Math.random() * base * 0.5)
    }
  }

  private reconnectNow() {
    window.clearTimeout(this.retryTimer)
    this.retry = 0
    this.connect()
  }

  /** Stand-out feature #1: cut our own connection for `seconds`, then come back and prove nothing was missed. */
  loseNetwork(seconds = 15) {
    if (!this.ws || this.isOfflineTest()) return
    const fromSeq = this.view.lastSeq
    this.pendingCatchUp = { fromSeq, startedAt: Date.now() }
    this.view.catchUp = null
    this.view.offlineUntil = Date.now() + seconds * 1000
    this.view.conn = 'offline-test'
    const ws = this.ws
    this.ws = null
    ws.close()
    this.emit()
    this.offlineTimer = window.setTimeout(() => {
      this.view.offlineUntil = 0
      this.view.stats.reconnects++
      this.reconnectNow()
    }, seconds * 1000)
  }

  dismissCatchUp() {
    this.view.catchUp = null
    this.emit()
  }

  // ------------------------------------------------------------ messages

  private handle(msg: Record<string, unknown>) {
    switch (msg.type) {
      case 'hello':
        // We always connect with since=, so the server answers with a replay and then replay_done.
        this.clockOffset = (msg.serverTime as number) - Date.now()
        return
      case 'ball':
        this.ingest(msg as unknown as Ball)
        return
      case 'replay_done':
        this.view.conn = 'live'
        this.retry = 0
        if (this.pendingCatchUp) this.finishCatchUp(msg.count as number)
        this.emit()
        return
      case 'commentary': {
        const seq = msg.ballSeq as number
        this.view.commentary = new Map(this.view.commentary)
        this.view.commentary.set(seq, { text: msg.text as string, source: msg.source as 'ai' | 'fallback' })
        this.emit()
        return
      }
      case 'chat':
        this.view.chat = [...this.view.chat.filter((c) => c.id !== msg.id), msg as unknown as ChatMsg].slice(-200)
        this.emit()
        return
      case 'chat_removed':
        this.view.chat = this.view.chat.filter((c) => c.id !== msg.id)
        this.emit()
        return
      case 'prediction_window': {
        const w = msg as unknown as PredictionWindow
        if (w.state === 'open') this.view.window = w
        else if (this.view.window && this.view.window.innings === w.innings && this.view.window.over === w.over &&
          this.view.window.runNo === w.runNo) this.view.window = null
        this.emit()
        return
      }
      case 'over_result':
        this.view.overResults = [...this.view.overResults, msg as unknown as OverResult].slice(-30)
        this.emit()
        return
      case 'leaderboard':
        this.view.leaderboard = msg.top as LeaderRow[]
        this.emit()
        return
      case 'win_probability': {
        const wp = msg as unknown as WinProb
        this.view.winProb = wp
        if (wp.runNo === this.view.snapshot?.runNo) {
          this.view.winHistory = [...this.view.winHistory, { innings: wp.innings, overs: wp.after, ...wp.teams }].slice(-45)
        }
        this.emit()
        return
      }
      case 'innings_summary':
        this.view.summaries = [...this.view.summaries.filter((s) => !(s.runNo === msg.runNo && s.innings === msg.innings)),
          msg as unknown as InningsSummary]
        this.emit()
        return
      case 'match_end':
        if (this.view.snapshot) this.view.snapshot = { ...this.view.snapshot, result: msg.result as string }
        this.emit()
        return
      case 'match_start':
        // A new loop of the match: the next ball (with the new runNo) resets the feed.
        this.loadSnapshot().catch(() => undefined)
        return
      case 'reset':
        // We asked for balls the server no longer keeps: start again from the current run.
        this.view.snapshot = msg.scoreboard as MatchSnapshot
        this.view.balls = []
        this.view.lastSeq = (msg.scoreboard as MatchSnapshot).runStartSeq - 1
        this.emit()
        return
    }
  }

  private ingest(b: Ball) {
    const v = this.view
    if (b.seq <= v.lastSeq || this.seen.has(b.seq)) {
      v.stats.dupes++
      return
    }
    if (b.seq > v.lastSeq + 1) {
      // Gap: hold this ball, fetch the missing ones over REST, then apply in order.
      this.buffer.set(b.seq, b)
      v.stats.gaps++
      this.fillGap()
      return
    }
    this.apply(b)
    this.drainBuffer()
  }

  private drainBuffer() {
    while (this.buffer.has(this.view.lastSeq + 1)) {
      const nb = this.buffer.get(this.view.lastSeq + 1)!
      this.buffer.delete(nb.seq)
      this.apply(nb)
    }
  }

  private async fillGap() {
    if (this.filling) return
    this.filling = true
    try {
      const res = await api<{ balls: Ball[] }>(`/api/matches/${this.matchId}/balls?since=${this.view.lastSeq}`)
      for (const x of res.balls) {
        if (x.seq === this.view.lastSeq + 1) this.apply(x)
      }
      this.drainBuffer()
      if (this.buffer.size) {
        this.view.stats.unrepaired++
        // Give up on what can't be found (e.g. deleted by retention) and move on.
        const next = Math.min(...this.buffer.keys())
        this.view.lastSeq = next - 1
        this.drainBuffer()
      }
    } catch {
      this.view.stats.unrepaired++
    } finally {
      this.filling = false
      this.emit()
    }
  }

  private apply(b: Ball) {
    const v = this.view
    const snap = v.snapshot
    if (snap && b.runNo !== snap.runNo) {
      // New loop of the match: clear the feed for the new game.
      v.balls = []
      v.summaries = []
      v.winHistory = []
      v.snapshot = { ...snap, runNo: b.runNo, result: null, runStartSeq: b.seq }
      this.loadSnapshot().catch(() => undefined)
    }
    v.balls = [...v.balls, b]
    if (v.balls.length > 400) v.balls = v.balls.slice(-400)
    this.seen.add(b.seq)
    if (b.commentary) {
      v.commentary = new Map(v.commentary)
      v.commentary.set(b.seq, b.commentary)
    }
    v.lastSeq = b.seq
    if (!b.replay) {
      v.latencyMs = Math.max(0, Date.now() + this.clockOffset - b.ts)
      const kind = b.wicket ? 'wicket' : b.runs === 6 ? 'six' : b.runs === 4 && !b.extras.type ? 'four' : null
      if (kind) v.lastEvent = { kind, seq: b.seq }
    }
    this.emit()
  }

  private finishCatchUp(replayed: number) {
    const p = this.pendingCatchUp!
    this.pendingCatchUp = null
    let missed = 0
    for (let s = p.fromSeq + 1; s <= this.view.lastSeq; s++) if (!this.seen.has(s)) missed++
    this.view.catchUp = {
      replayed, missed, fromSeq: p.fromSeq, toSeq: this.view.lastSeq,
      offlineSeconds: Math.round((Date.now() - p.startedAt) / 1000),
    }
  }

  private report = () => {
    const s = this.view.stats
    const body = { matchId: this.matchId, gaps: s.gaps - this.reported.gaps, dupes: s.dupes - this.reported.dupes,
      unrepaired: s.unrepaired - this.reported.unrepaired }
    this.reported = { gaps: s.gaps, dupes: s.dupes, unrepaired: s.unrepaired }
    if (this.ready) api('/api/telemetry', { body }).catch(() => undefined)
  }
}
