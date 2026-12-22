import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { MatchStream } from './stream'
import type { StreamView } from './stream'

export function useMatchStream(matchId: string): [StreamView, MatchStream] {
  const ref = useRef<MatchStream | null>(null)
  if (!ref.current || ref.current.matchId !== matchId) {
    ref.current = new MatchStream(matchId)
  }
  const stream = ref.current
  useEffect(() => {
    stream.start()
    return () => stream.stop()
  }, [stream])
  const view = useSyncExternalStore(stream.subscribe, stream.getView)
  return [view, stream]
}

export function useMediaQuery(q: string): boolean {
  const [m, setM] = useState(() => window.matchMedia(q).matches)
  useEffect(() => {
    const mq = window.matchMedia(q)
    const fn = () => setM(mq.matches)
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [q])
  return m
}

export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), intervalMs)
    return () => window.clearInterval(t)
  }, [intervalMs])
  return now
}

export function usePolling<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    const tick = () =>
      fn().then((d) => { if (alive) { setData(d); setError(null) } })
        .catch((e) => { if (alive) setError((e as Error).message) })
    tick()
    const t = window.setInterval(tick, ms)
    return () => { alive = false; window.clearInterval(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return { data, error }
}
