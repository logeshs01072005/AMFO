import { useEffect, useState } from 'react'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
const OTP_TTL_SECONDS = 5 * 60
const OTP_RESEND_COOLDOWN_SECONDS = 60

function formatCountdown(seconds) {
  const minutes = Math.floor(seconds / 60)
  const remainingSeconds = seconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(remainingSeconds).padStart(2, '0')}`
}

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
  const [otpExpiresAt, setOtpExpiresAt] = useState(null)
  const [resendAvailableAt, setResendAvailableAt] = useState(null)
  const [currentTime, setCurrentTime] = useState(0)

  useEffect(() => {
    if (step !== 'verify' && step !== 'password') return undefined

    const timerId = window.setInterval(() => setCurrentTime(Date.now()), 1000)
    return () => window.clearInterval(timerId)
  }, [step])

  const otpSecondsLeft = otpExpiresAt
    ? Math.max(0, Math.ceil((otpExpiresAt - currentTime) / 1000))
    : 0
  const resendSecondsLeft = resendAvailableAt
    ? Math.max(0, Math.ceil((resendAvailableAt - currentTime) / 1000))
    : 0
  const isOtpExpired = otpExpiresAt !== null && otpSecondsLeft === 0

  const otpCountdown = (
    <div className={`recovery-box otp-countdown${isOtpExpired ? ' is-expired' : ''}`} role="timer" aria-live="polite">
      <span>{isOtpExpired ? 'Code expired' : 'Code expires in'}</span>
      <strong>{formatCountdown(otpSecondsLeft)}</strong>
      <span className="otp-resend-countdown">
        {resendSecondsLeft > 0
          ? `You can request another code in ${formatCountdown(resendSecondsLeft)}`
          : 'You can request another code now'}
      </span>
    </div>
  )

  const resendButton = (
    <button className="text-button" type="button" onClick={sendOtp} disabled={isLoading || resendSecondsLeft > 0}>
      {isLoading
        ? 'Sending…'
        : resendSecondsLeft > 0
          ? `Resend OTP in ${formatCountdown(resendSecondsLeft)}`
          : 'Resend OTP'}
    </button>
  )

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
      setOtp('')
      setNewPassword('')
      setConfirmPassword('')
      const sentAt = Date.now()
      setOtpExpiresAt(sentAt + OTP_TTL_SECONDS * 1000)
      setResendAvailableAt(sentAt + OTP_RESEND_COOLDOWN_SECONDS * 1000)
      setCurrentTime(sentAt)
      setStep('verify')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setIsLoading(false)
    }
  }

  async function verifyOtp(event) {
    event.preventDefault()
    if (isOtpExpired) {
      setError('This code has expired. Request a new code to continue.')
      return
    }
    if (otp.length !== 6) {
      setError('Enter the six-digit code from your email.')
      return
    }

    setIsLoading(true)
    setError('')
    setMessage('')
    try {
      await submitRequest('/api/auth/verify-password-reset-otp', {
        email: email.trim(),
        otp,
      })
      setMessage('OTP verified successfully. You can now create your new password.')
      setStep('password')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setIsLoading(false)
    }
  }

  async function updatePassword(event) {
    event.preventDefault()
    if (isOtpExpired) {
      setError('This code has expired. Request a new code to continue.')
      return
    }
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
      setOtpExpiresAt(null)
      setResendAvailableAt(null)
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
      <h2>
        {step === 'complete'
          ? 'Password updated'
          : step === 'email'
            ? 'Reset your password'
            : step === 'verify'
              ? 'Verify your code'
              : 'Create a new password'}
      </h2>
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
      {step === 'verify' && <>
        <p className="login-subtitle">Enter the six-digit code sent to your email to continue.</p>
        {message && <p className="recovery-box recovery-notice" role="status">{message}</p>}
        {otpCountdown}
        <form className="login-form" onSubmit={verifyOtp} noValidate>
          <label htmlFor="recovery-otp">Six-digit email code</label>
          <div className="input-wrap">
            <input
              id="recovery-otp"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength="6"
              placeholder="000000"
              value={otp}
              onChange={(event) => { setOtp(event.target.value.replace(/\D/g, '')); setError('') }}
              required
            />
          </div>
          {error && <p className="form-message" role="alert">{error}</p>}
          <button className="sign-in-button" type="submit" disabled={isLoading || isOtpExpired}>
            {isLoading ? 'Verifying code…' : 'Verify Code'}
          </button>
          {resendButton}
        </form>
      </>}
      {step === 'password' && <>
        <p className="login-subtitle">Your code is verified. Choose and confirm your new password.</p>
        {message && <p className="auth-success-message" role="status">{message}</p>}
        {otpCountdown}
        <form className="login-form" onSubmit={updatePassword} noValidate>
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
          <button className="sign-in-button" type="submit" disabled={isLoading || isOtpExpired}>
            {isLoading ? 'Updating password…' : 'Update Password'}
          </button>
          {resendButton}
        </form>
      </>}
      {step === 'complete' && <>
        <p className="login-subtitle" role="status">
          Your password was updated successfully. You can now sign in with your new password.
        </p>
        <button className="sign-in-button" type="button" onClick={onBackToLogin}>
          Back to sign in
        </button>
      </>}
    </>
  )
}
