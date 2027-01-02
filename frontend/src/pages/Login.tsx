import { useRef, useState, type FormEvent } from 'react'
import { ApiError } from '../api'
import { useAuth } from '../auth'
import { Btn, useModal } from '../components/ui'

export default function Login({ onClose, onSuccess }: { onClose?: () => void; onSuccess?: () => void }) {
  const { login, notice } = useAuth()
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const box = useRef<HTMLDivElement>(null)
  useModal(box, () => onClose?.(), onClose !== undefined)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      await login(u.trim(), p)
      onSuccess?.()
    } catch (x) {
      const a = x instanceof ApiError ? x : null
      setErr(
        a?.code === 'INVALID_CREDENTIALS'
          ? 'Invalid user name or password.'
          : a?.code === 'AUTH_BUSY'
          ? 'The sign-in service is busy. Try again in a few seconds.'
          : a?.code === 'TOO_MANY_ATTEMPTS'
          ? 'Too many failed attempts. Wait a few minutes before trying again.'
          : a?.code === 'BACKEND_UNREACHABLE' || a?.code === 'NOT_READY' || a?.code === 'DB_UNAVAILABLE'
          ? a.message
          : a?.message ?? 'Sign-in failed.'
      )
    } finally {
      setBusy(false)
    }
  }

  const formContent = (
    <div className="w-full max-w-md">
      <form
        onSubmit={submit}
        className="panel border-t-2 border-t-ac p-6 sm:p-8 relative"
        aria-labelledby="login-title"
        data-testid="login-form"
      >
        <div className="flex items-center justify-between mb-4 pb-3 border-b border-ln">
          <div>
            <h1 id="login-title" className="text-lg font-semibold text-tx leading-tight m-0">
              Predictive Logistics
            </h1>
            <span className="text-sm text-mu block mt-0.5">Decision support for forward supply</span>
          </div>
          <div className="flex items-center gap-2">
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                aria-label="Close sign-in"
                className="text-mu hover:text-tx text-md min-h-[44px] min-w-[44px] grid place-items-center font-mono cursor-pointer"
              >
                ✕
              </button>
            )}
          </div>
        </div>

        <div className="mb-4">
          <p className="text-soft text-sm leading-relaxed m-0">
            Everything can be viewed without an account. Operators sign in to enter stock and run simulations.
          </p>
        </div>

        {notice && (
          <div role="status" className="border border-wr/60 bg-warnbg text-wr px-3 py-2 mb-3 text-sm rounded">
            {notice}
          </div>
        )}

        <div className="space-y-3.5 mb-4">
          <label htmlFor="lu" className="block text-sm text-soft">
            User name
            <input
              id="lu"
              name="username"
              autoComplete="username"
              autoFocus
              required
              maxLength={64}
              value={u}
              onChange={(e) => setU(e.target.value)}
              className="w-full mt-1.5"
            />
          </label>

          <label htmlFor="lp" className="block text-sm text-soft">
            Password
            <input
              id="lp"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={256}
              value={p}
              onChange={(e) => setP(e.target.value)}
              className="w-full mt-1.5"
            />
          </label>
        </div>

        <div aria-live="polite" className="min-h-[1.5rem]">
          {err && (
            <div role="alert" className="text-cr text-sm bg-cr/10 border border-cr/30 px-3 py-1.5 rounded mb-3" data-testid="login-error">
              {err}
            </div>
          )}
        </div>

        <div className="pt-1">
          <Btn type="submit" primary disabled={busy || !u || !p} className="w-full justify-center py-2.5 text-sm font-semibold">
            {busy ? 'Signing in…' : 'Sign in'}
          </Btn>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="mt-3 w-full text-center text-mu hover:text-tx text-sm underline py-2 cursor-pointer"
            >
              Continue without signing in
            </button>
          )}
        </div>

        <div className="mt-5 pt-3 border-t border-ln text-center">
          <p className="text-mu text-xs leading-relaxed m-0">
            Illustrative scenario: fictional locations and simulated telemetry, not operational records.
          </p>
        </div>
      </form>
    </div>
  )

  if (onClose) {
    return (
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby="login-title"
        className="fixed inset-0 z-[3000] bg-black/60 grid place-items-center p-4"
      >
        {formContent}
      </div>
    )
  }

  return <main className="min-h-screen grid place-items-center p-4 bg-bg">{formContent}</main>
}
