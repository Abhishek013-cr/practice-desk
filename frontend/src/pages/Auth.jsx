import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { ErrorBox } from '../components/ui'

function Shell({ title, children }) {
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <div className="card w-full max-w-sm">
        <h1 className="mb-1 text-xl font-bold text-indigo-700">Practice Desk</h1>
        <p className="mb-4 text-sm text-slate-500">{title}</p>
        {children}
      </div>
    </div>
  )
}

export function Login() {
  const { login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await login(email, password)
      navigate(r.firms.length ? `/firms/${r.firms[0].id}` : '/onboarding')
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Shell title="Sign in to your practice">
      <form onSubmit={submit} className="space-y-3">
        <div><label className="label" htmlFor="email">Email</label><input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div><label className="label" htmlFor="password">Password</label><input id="password" className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        <ErrorBox error={error} />
        <button className="btn-primary w-full justify-center" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
      <p className="mt-4 text-sm text-slate-600">New here? <Link className="text-indigo-700 underline" to="/register">Create an account</Link></p>
    </Shell>
  )
}

export function Register() {
  const { register } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState({ full_name: '', email: '', password: '' })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await register(form.full_name, form.email, form.password)
      navigate('/onboarding')
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Shell title="Create your account. You will set up or join a practice next.">
      <form onSubmit={submit} className="space-y-3">
        <div><label className="label" htmlFor="name">Full name</label><input id="name" className="input" required value={form.full_name} onChange={set('full_name')} /></div>
        <div><label className="label" htmlFor="remail">Email</label><input id="remail" className="input" type="email" required value={form.email} onChange={set('email')} /></div>
        <div><label className="label" htmlFor="rpassword">Password (min 8 characters)</label><input id="rpassword" className="input" type="password" minLength={8} required value={form.password} onChange={set('password')} /></div>
        <ErrorBox error={error} />
        <button className="btn-primary w-full justify-center" disabled={busy}>{busy ? 'Creating…' : 'Create account'}</button>
      </form>
      <p className="mt-4 text-sm text-slate-600">Already registered? <Link className="text-indigo-700 underline" to="/login">Sign in</Link></p>
    </Shell>
  )
}
