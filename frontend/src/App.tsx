import { lazy, Suspense } from 'react'
import { BrowserRouter, Link, NavLink, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import MatchCentre from './pages/MatchCentre'
import MatchList from './pages/MatchList'

const Scorecard = lazy(() => import('./pages/Scorecard'))
const Leaderboard = lazy(() => import('./pages/Leaderboard'))
const Status = lazy(() => import('./pages/Status'))
const Login = lazy(() => import('./pages/Login'))
const Admin = lazy(() => import('./pages/Admin'))

function Header() {
  const { user, logout } = useAuth()
  return (
    <header className="topbar">
      <Link to="/" className="brand" aria-label="Krikbuzz Live home">
        <span className="brand__ball" aria-hidden="true" />
        Krikbuzz <span className="brand__live">Live</span>
      </Link>
      <nav className="topnav" aria-label="Main">
        <NavLink to="/match/demo">Demo match</NavLink>
        <NavLink to="/status">Status</NavLink>
        {user?.role === 'admin' && <NavLink to="/admin">Admin</NavLink>}
        {user ? (
          <span className="topnav__user">
            <span className="topnav__name" title={user.email}>{user.name}</span>
            <button className="btn btn--ghost btn--xs" onClick={logout}>Log out</button>
          </span>
        ) : (
          <NavLink to="/login" className="btn btn--primary btn--xs">Log in</NavLink>
        )}
      </nav>
    </header>
  )
}

function NotFound() {
  return (
    <div className="page">
      <h1 className="page__title">Page not found</h1>
      <p><Link to="/">Go to live matches</Link></p>
    </div>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <a href="#main" className="skip">Skip to content</a>
        <Header />
        <main id="main" tabIndex={-1}>
          <Suspense fallback={<div className="page muted" aria-busy="true">Loading…</div>}>
            <Routes>
              <Route path="/" element={<MatchList />} />
              <Route path="/match/:id" element={<MatchCentre />} />
              <Route path="/match/:id/scorecard" element={<Scorecard />} />
              <Route path="/match/:id/leaderboard" element={<Leaderboard />} />
              <Route path="/status" element={<Status />} />
              <Route path="/login" element={<Login />} />
              <Route path="/admin" element={<Admin />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
        </main>
        <footer className="footer muted xsmall">
          Fictional teams and players. Scores come from our own ball simulator. <Link to="/status">Live status</Link>
        </footer>
      </BrowserRouter>
    </AuthProvider>
  )
}
