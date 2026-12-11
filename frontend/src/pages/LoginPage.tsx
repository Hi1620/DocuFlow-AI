import { useState, type FormEvent } from 'react'
import { ArrowRight, Eye, EyeOff, FileCheck2, LockKeyhole, ShieldCheck } from 'lucide-react'
import { Navigate, useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useAuth } from '../auth/context'
import { LogoMark } from '../components/brand/Logo'

function getLoginErrorMessage(reason: unknown) {
  if (!(reason instanceof ApiError)) {
    return 'Unable to sign in right now. Check your connection and try again.'
  }
  if (reason.status === undefined) {
    return 'Unable to reach the authentication service. Check the API connection and try again.'
  }
  if (reason.status === 404) {
    return 'The connected API does not provide authentication. Start the current DocuFlow API and retry.'
  }
  if (reason.status >= 500) {
    return 'The authentication service is temporarily unavailable. Try again.'
  }
  return reason.message
}

function workspacePath(role: string) {
  if (role === 'admin' || role === 'super_admin') return '/admin/overview'
  if (role === 'organization_admin') return '/organization/dashboard'
  if (role === 'manager') return '/manager/overview'
  return '/client/overview'
}

export function LoginPage() {
  const { user, login, sessionError, retrySessionVerification } = useAuth()
  const navigate = useNavigate()
  const [role, setRole] = useState<'employee' | 'admin'>('employee')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState('')

  if (user) {
    return <Navigate to={workspacePath(user.role)} replace />
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setIsSubmitting(true)
    try {
      const signedIn = await login(email.trim(), password, role)
      navigate(workspacePath(signedIn.role), {
        replace: true,
      })
    } catch (reason) {
      setError(getLoginErrorMessage(reason))
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <main className="login-page">
      <section className="login-story" aria-label="About DocuFlow AI">
        <div className="login-story__brand">
          <LogoMark />
          <span><strong>DocuFlow</strong><small>AI</small></span>
        </div>
        <div className="login-story__copy">
          <p className="login-eyebrow">DOCUMENT OPERATIONS</p>
          <h1>Less data entry.<br />More business.</h1>
          <p className="login-story__description">
            Turn purchase orders into accurate, review-ready records while keeping your team in control.
          </p>
          <div className="login-illustration" aria-hidden="true">
            <svg viewBox="0 0 540 330" fill="none">
              <rect x="22" y="34" width="496" height="270" rx="18" fill="#F7F7F3" />
              <rect x="45" y="58" width="177" height="222" rx="10" fill="white" stroke="#E5E7E2" />
              <path d="M80 99h107M80 119h76M80 158h107M80 178h107M80 198h63" stroke="#D8DDD5" strokeWidth="7" strokeLinecap="round" />
              <rect x="80" y="221" width="46" height="26" rx="5" fill="#F4AD91" />
              <rect x="137" y="221" width="50" height="26" rx="5" fill="#F5CE68" />
              <path d="M194 236c24-35 47-53 72-53 30 0 36 31 63 31 29 0 38-42 70-42 20 0 38 14 65 6" stroke="#A391E9" strokeWidth="5" strokeLinecap="round" />
              <circle cx="264" cy="183" r="6" fill="#A391E9" />
              <circle cx="329" cy="214" r="6" fill="#A391E9" />
              <circle cx="399" cy="172" r="6" fill="#A391E9" />
              <rect x="275" y="84" width="185" height="42" rx="10" fill="white" stroke="#E5E7E2" />
              <circle cx="298" cy="105" r="8" fill="#8CAA89" />
              <path d="m294 105 3 3 6-7" stroke="white" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
              <rect x="315" y="100" width="119" height="9" rx="4.5" fill="#DDE4DB" />
              <rect x="295" y="245" width="164" height="39" rx="9" fill="#3F5141" />
              <path d="m315 264 5 5 10-12" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M339 264h94" stroke="white" strokeWidth="6" strokeLinecap="round" opacity=".8" />
            </svg>
          </div>
          <ul className="login-benefits">
            <li><FileCheck2 size={16} /> Human-reviewed purchase orders</li>
            <li><ShieldCheck size={16} /> Your organization’s data stays isolated</li>
            <li><LockKeyhole size={16} /> Secure access for every workspace</li>
          </ul>
        </div>
        <p className="login-story__footer">Private document processing, designed for your team.</p>
      </section>

      <section className="login-panel">
        <div className="login-panel__content">
          <p className="login-eyebrow">DOCUFLOW AI WORKSPACE</p>
          <h2>Welcome back</h2>
          <p className="login-panel__intro">Sign in to continue to your workspace.</p>

          {sessionError ? (
            <div className="login-error-panel" role="alert">
              {sessionError === 'Your session expired. Sign in again.' ? (
                <strong>Session expired</strong>
              ) : null}
              <p>{sessionError}</p>
              {sessionError !== 'Your session expired. Sign in again.' ? (
                <button type="button" onClick={retrySessionVerification}>
                  Retry connection
                </button>
              ) : null}
            </div>
          ) : null}

          <div className="login-role-switch" role="group" aria-label="Choose account type">
            <button
              type="button"
              aria-pressed={role === 'employee'}
              className={role === 'employee' ? 'login-role-switch__selected' : ''}
              onClick={() => setRole('employee')}
            >
              Employee Login
            </button>
            <button
              type="button"
              aria-pressed={role === 'admin'}
              className={role === 'admin' ? 'login-role-switch__selected' : ''}
              onClick={() => setRole('admin')}
            >
              Admin Login
            </button>
          </div>

          <form className="login-form" onSubmit={onSubmit}>
            <label htmlFor="login-email">Work email</label>
            <input
              id="login-email"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@company.com"
              required
              maxLength={254}
            />
            <label htmlFor="login-password">Password</label>
            <div className="login-password">
              <input
                id="login-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="Enter your password"
                required
                maxLength={256}
              />
              <button
                type="button"
                className="login-password__toggle"
                onClick={() => setShowPassword((value) => !value)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
              >
                {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
            {error ? <p className="login-error" role="alert">{error}</p> : null}
            <button className="login-submit" type="submit" disabled={isSubmitting}>
              {isSubmitting ? 'Signing in…' : 'Sign in'}
              {!isSubmitting ? <ArrowRight size={16} aria-hidden="true" /> : null}
            </button>
          </form>
          <p className="login-security-note">
            Access is managed by your DocuFlow administrator.
          </p>
        </div>
      </section>
    </main>
  )
}
