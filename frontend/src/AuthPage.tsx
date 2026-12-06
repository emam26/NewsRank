import { useEffect, useState } from 'react'
import './landing.css'
import './auth.css'

const API = (import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8001').replace(/\/$/, '')
const publicReader = import.meta.env.VITE_PUBLIC_DEMO_MODE === 'true'

export default function AuthPage() {
  const signup = window.location.pathname.replace(/\/+$/, '') === '/signup'
  const [status, setStatus] = useState<'checking' | 'ready' | 'disabled' | 'offline'>('checking')
  const error = new URLSearchParams(window.location.search).get('error')
  useEffect(() => {
    document.title = signup ? 'Create your account — NewsRank' : 'Log in — NewsRank'
    const controller = new AbortController()
    fetch(API + '/api/auth/status', { credentials: 'include', cache: 'no-store', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Unavailable')
        const data = await response.json()
        setStatus(data.enabled === true && publicReader ? 'ready' : 'disabled')
      })
      .catch(() => { if (!controller.signal.aborted) setStatus('offline') })
    return () => controller.abort()
  }, [signup])

  return <div className="auth-page grain">
    <header className="auth-header wrap">
      <a className="brand" href="/" aria-label="NewsRank home"><span className="mark">N</span><span>NewsRank<span className="period">.</span></span></a>
      <a className="arrow-link" href="/">Back to home <span aria-hidden="true">↗</span></a>
    </header>
    <main className="auth-main">
      <section className="auth-card">
        <span className="label">{signup ? 'A more thoughtful way to read' : 'Welcome back'}</span>
        <h1>{signup ? 'Make it' : 'Good to see'} <em>{signup ? 'your own.' : 'you again.'}</em></h1>
        <p>{signup ? 'Create your NewsRank account and begin a more intentional reading experience.' : 'Log in to continue reading with your own account.'}</p>
        {error && <p className="auth-notice" role="alert">Sign-in was cancelled or could not be completed. Please try again.</p>}
        <form method="post" action={API + '/api/auth/google/start'}>
          <button className="button auth-google" disabled={status !== 'ready'} type="submit">
            <svg className="google-mark" viewBox="0 0 48 48" aria-hidden="true" style={{stroke:'none',fill:'none'}}><path fill="#4285F4" d="M43.61 24.46c0-1.36-.12-2.66-.34-3.92H24v7.43h11.03a9.43 9.43 0 0 1-4.09 6.18v5.14h6.63c3.88-3.58 6.04-8.85 6.04-14.83Z"/><path fill="#34A853" d="M24 44c5.51 0 10.13-1.83 13.51-4.71l-6.63-5.14c-1.83 1.23-4.18 1.96-6.88 1.96-5.33 0-9.85-3.6-11.46-8.44H5.7v5.3A20 20 0 0 0 24 44Z"/><path fill="#FBBC05" d="M12.54 27.67a12 12 0 0 1 0-7.34v-5.3H5.7a20 20 0 0 0 0 17.94l6.84-5.3Z"/><path fill="#EA4335" d="M24 11.89c2.99 0 5.66 1.03 7.77 3.05l5.83-5.83C34.12 5.86 29.5 4 24 4A20 20 0 0 0 5.7 15.03l6.84 5.3c1.61-4.84 6.13-8.44 11.46-8.44Z"/></svg>
            {signup ? 'Sign up with Google' : 'Continue with Google'}
          </button>
        </form>
        <div className="auth-status" role="status">
          {status === 'checking' ? 'Checking sign-in availability…' : status === 'offline' ? 'Sign-in service is unavailable. You can still explore the Reader.' : status === 'disabled' ? 'Google sign-in is not configured for this environment yet.' : 'Google handles your sign-in. NewsRank never receives your Google password.'}
        </div>
        <p className="auth-switch">{signup ? 'Already have an account?' : 'New to NewsRank?'} <a href={signup ? '/login' : '/signup'}>{signup ? 'Log in' : 'Sign up'}</a></p>
        <a className="auth-guest" href="/reader">Continue as a guest →</a>
      </section>
    </main>
    <footer className="auth-footer wrap">NewsRank · Read with more intention.</footer>
  </div>
}
