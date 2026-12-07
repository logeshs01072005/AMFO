import { useState } from 'react'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

async function submitRequest(path, payload) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  } catch {
    throw new Error('Could not connect to the AMFO server. Check that the backend is running.')
  }

  let data
  try {
    data = await response.json()
  } catch {
    throw new Error('The AMFO server returned an invalid response.')
  }
  if (!response.ok) {
    const detail = typeof data.detail === 'string'
      ? data.detail
      : Array.isArray(data.detail)
        ? data.detail.map((item) => item?.msg).filter(Boolean).join(' ')
        : null
    const error = new Error(detail || `The request failed (${response.status}).`)
    error.status = response.status
    throw error
  }
  return data
}

export default function ForgotPassword({ email: initialEmail = '', onBackToLogin }) {
  const [email, setEmail] = useState(initialEmail)
  const [otp, setOtp] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [step, setStep] = useState('email')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [isLoading, setIsLoading] = useState(false)

  async function sendOtp(event) {
    if (event) event.preventDefault()
    if (!email.trim()) {
      setError('Enter your email address.')
      return
    }

    setIsLoading(true)
    setError('')
    setMessage('')
    try {
      const result = await submitRequest('/api/auth/forgot-password', {
        email: email.trim(),
      })
      setMessage(result.message)
      setStep('reset')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setIsLoading(false)
    }
  }

  async function updatePassword(event) {
    event.preventDefault()
    if (otp.length !== 6) {
      setError('Enter the six-digit code from your email.')
      return
    }
    if (newPassword.length < 8) {
      setError('Choose a password with at least 8 characters.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('The passwords do not match.')
      return
    }

    setIsLoading(true)
    setError('')
    setMessage('')
    try {
      const result = await submitRequest('/api/auth/reset-password', {
        email: email.trim(),
        otp,
        new_password: newPassword,
      })
      setMessage(result.message)
      setOtp('')
      setNewPassword('')
      setConfirmPassword('')
      setStep('complete')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <>
      <div className="login-form-kicker-row">
        <div className="form-kicker">ACCOUNT RECOVERY</div>
        <span className="secure-label"><span /> SECURE PORTAL</span>
      </div>
      <h2>{step === 'complete' ? 'Password updated' : 'Reset your password'}</h2>
      {step === 'email' && <>
        <p className="login-subtitle">Enter your account email and we’ll send you a six-digit reset code.</p>
        <form className="login-form" onSubmit={sendOtp} noValidate>
          <label htmlFor="recovery-email">Work email</label>
          <div className="input-wrap">
            <input
              id="recovery-email"
              type="email"
              autoComplete="email"
              placeholder="you@company.com"
              value={email}
              onChange={(event) => { setEmail(event.target.value); setError('') }}
              required
            />
          </div>
          {error && <p className="form-message" role="alert">{error}</p>}
          <button className="sign-in-button" type="submit" disabled={isLoading}>
            {isLoading ? 'Sending code…' : 'Send OTP'}
          </button>
        </form>
      </>}
      {step === 'reset' && <>
        <p className="login-subtitle">Enter the code emailed to you and choose a new password.</p>
        {message && <p className="form-message" role="status">{message}</p>}
        <form className="login-form" onSubmit={updatePassword} noValidate>
          <label htmlFor="recovery-otp">Six-digit email code</label>
          <div className="input-wrap">
            <input
              id="recovery-otp"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength="6"
              value={otp}
              onChange={(event) => { setOtp(event.target.value.replace(/\D/g, '')); setError('') }}
              required
            />
          </div>
          <label htmlFor="new-password">New password (at least 8 characters)</label>
          <div className="input-wrap">
            <input
              id="new-password"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(event) => { setNewPassword(event.target.value); setError('') }}
              required
            />
          </div>
          <label htmlFor="confirm-new-password">Confirm new password</label>
          <div className="input-wrap">
            <input
              id="confirm-new-password"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => { setConfirmPassword(event.target.value); setError('') }}
              required
            />
          </div>
          {error && <p className="form-message" role="alert">{error}</p>}
          <button className="sign-in-button" type="submit" disabled={isLoading}>
            {isLoading ? 'Updating password…' : 'Update Password'}
          </button>
          <button className="text-button" type="button" onClick={sendOtp} disabled={isLoading}>
            {isLoading ? 'Sending…' : 'Resend OTP'}
          </button>
        </form>
      </>}
      {step === 'complete' && <>
        <p className="login-subtitle" role="status">
          Your password has been updated. You can now log in with your new password.
        </p>
        <button className="sign-in-button" type="button" onClick={onBackToLogin}>
          Back to sign in
        </button>
      </>}
    </>
  )
}
