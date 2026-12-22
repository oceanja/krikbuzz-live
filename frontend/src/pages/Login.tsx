import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import type { ApiError } from '../api'
import { useAuth } from '../auth'

export default function Login() {
  const { login, signup } = useAuth()
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const nav = useNavigate()
  const [params] = useSearchParams()
  const next = params.get('next') || '/match/demo'

  async function submit(e: FormEvent) {
    e.preventDefault()
    setErr(null)
    if (mode === 'signup' && password.length < 8) {
      setErr('Password must be at least 8 characters.')
      return
    }
    setBusy(true)
    try {
      if (mode === 'login') await login(email, password)
      else await signup(email, password, name)
      nav(next.startsWith('/') ? next : '/')
    } catch (ex) {
      setErr((ex as ApiError).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page page--narrow">
      <h1 className="page__title">{mode === 'login' ? 'Log in' : 'Create an account'}</h1>
      <p className="muted">Watching is free and needs no account. Log in to predict, chat and ask the match.</p>
      <form className="card form" onSubmit={submit} noValidate>
        {mode === 'signup' && (
          <div className="field">
            <label htmlFor="name">Display name</label>
            <input id="name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={40} autoComplete="nickname" />
          </div>
        )}
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required
            minLength={mode === 'signup' ? 8 : 1} autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            aria-describedby={mode === 'signup' ? 'pw-help' : undefined} />
          {mode === 'signup' && <p id="pw-help" className="xsmall muted">At least 8 characters.</p>}
        </div>
        {err && <p className="note note--err" role="alert">{err}</p>}
        <button className="btn btn--primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Log in' : 'Sign up'}</button>
        <p className="small">
          {mode === 'login' ? 'New here? ' : 'Already have an account? '}
          <button type="button" className="linkbtn" onClick={() => { setMode(mode === 'login' ? 'signup' : 'login'); setErr(null) }}>
            {mode === 'login' ? 'Create an account' : 'Log in instead'}
          </button>
        </p>
      </form>
    </div>
  )
}
