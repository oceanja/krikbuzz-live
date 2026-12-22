// Krikbuzz Live service worker: installable app + offline scorecard (bonus).
// App shell: cache-first. Scorecard and match snapshot: network-first, falling back to the last copy.
// Live data (WebSocket, chat, predictions) is never cached.
const SHELL = 'krikbuzz-shell-v1'
const DATA = 'krikbuzz-data-v1'

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(['/', '/manifest.webmanifest', '/favicon.svg'])))
  self.skipWaiting()
})

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((k) => k !== SHELL && k !== DATA).map((k) => caches.delete(k)))))
  self.clients.claim()
})

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== location.origin) return
  const offlineData = /^\/api\/matches\/[^/]+(\/scorecard)?$/.test(url.pathname) || url.pathname === '/api/matches'
  if (offlineData) {
    e.respondWith(fetch(e.request).then((res) => {
      const copy = res.clone()
      caches.open(DATA).then((c) => c.put(e.request, copy))
      return res
    }).catch(() => caches.match(e.request)))
    return
  }
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/ws')) return
  if (url.pathname.startsWith('/assets/')) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
      const copy = res.clone()
      caches.open(SHELL).then((c) => c.put(e.request, copy))
      return res
    })))
    return
  }
  // Navigations: network first, then the cached shell so the SPA can render the scorecard offline.
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(() => caches.match('/')))
  }
})
