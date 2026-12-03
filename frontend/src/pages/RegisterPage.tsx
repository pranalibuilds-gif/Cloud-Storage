import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { Cloud, LoaderCircle, LockKeyhole, Mail, UserRound } from 'lucide-react'
import { getErrorMessage } from '../api/client'
import { useAuth } from '../hooks/useAuth'

export function RegisterPage() {
  const { user, isLoading, register } = useAuth()
  const navigate = useNavigate()
  const [name, setName] = useState('')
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
      await register({ full_name: name, email, password })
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
          <div className="auth-kicker">A HOME FOR YOUR FILES</div>
          <h1>Make space for more</h1>
          <p>Create an account and bring everything together.</p>
        </div>
        <form className="auth-form register-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="register-name">Full name <span className="optional">(optional)</span></label>
          <div className="input-with-icon"><UserRound size={17} /><input autoComplete="name" autoFocus id="register-name" onChange={(event) => setName(event.target.value)} placeholder="Your name" value={name} /></div>
          <label htmlFor="register-email">Email address</label>
          <div className="input-with-icon"><Mail size={17} /><input autoComplete="email" id="register-email" onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" required type="email" value={email} /></div>
          <label htmlFor="register-password">Password</label>
          <div className="input-with-icon"><LockKeyhole size={17} /><input autoComplete="new-password" id="register-password" minLength={8} onChange={(event) => setPassword(event.target.value)} placeholder="At least 8 characters" required type="password" value={password} /></div>
          {error && <p className="form-error">{error}</p>}
          <button className="button button-primary auth-submit" disabled={submitting} type="submit">
            {submitting && <LoaderCircle className="spin" size={17} />} Create account
          </button>
        </form>
        <p className="auth-switch">Already have an account? <Link to="/login">Sign in</Link></p>
        <p className="auth-legal">One account. A little more space for everything.</p>
      </section>
      <div className="auth-caption">Your files stay yours.</div>
    </main>
  )
}
