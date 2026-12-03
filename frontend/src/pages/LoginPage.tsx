import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { Cloud, LoaderCircle, LockKeyhole, Mail } from 'lucide-react'
import { getErrorMessage } from '../api/client'
import { useAuth } from '../hooks/useAuth'

export function LoginPage() {
  const { user, isLoading, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (!isLoading && user) return <Navigate to="/drive" replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await login({ email, password })
      navigate('/drive', { replace: true })
    } catch (cause) {
      setError(getErrorMessage(cause))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-decoration decor-one" />
      <div className="auth-decoration decor-two" />
      <section className="auth-card">
        <Link className="auth-brand" to="/login"><span className="brand-mark"><Cloud size={21} /></span>cloud<span>nest</span></Link>
        <div className="auth-heading">
          <div className="auth-kicker">YOUR SPACE, IN SYNC</div>
          <h1>Welcome back</h1>
          <p>Sign in to pick up where you left off.</p>
        </div>
        <button className="google-button" onClick={() => window.location.assign('/api/v1/auth/google/login')} type="button">
          <span className="google-g">G</span> Continue with Google
        </button>
        <div className="auth-divider"><span />or continue with email<span /></div>
        <form className="auth-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="login-email">Email address</label>
          <div className="input-with-icon"><Mail size={17} /><input autoComplete="email" autoFocus id="login-email" onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" required type="email" value={email} /></div>
          <div className="label-row"><label htmlFor="login-password">Password</label></div>
          <div className="input-with-icon"><LockKeyhole size={17} /><input autoComplete="current-password" id="login-password" onChange={(event) => setPassword(event.target.value)} placeholder="Your password" required type="password" value={password} /></div>
          {error && <p className="form-error">{error}</p>}
          <button className="button button-primary auth-submit" disabled={submitting} type="submit">
            {submitting && <LoaderCircle className="spin" size={17} />} Sign in
          </button>
        </form>
        <p className="auth-switch">New to Cloudnest? <Link to="/register">Create an account</Link></p>
        <p className="auth-legal">By continuing, you agree to keep your files safe and private.</p>
      </section>
      <div className="auth-caption">A little more room for what matters.</div>
    </main>
  )
}
