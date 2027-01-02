import { useState, type FormEvent } from 'react'
import { ApiError, post, useApi } from '../api'
import { useAuth } from '../auth'
import { useApp } from '../state'
import { describeBuild } from '../apiBase'
import { utcStamp } from '../format'
import { Async, Btn, Card, ErrorBox, GridHalf, KV, Note, PageHeader, Tag, useToast } from '../components/ui'

interface Detail {
  environment: string
  api_version: string
  build?: { git_sha: string; api_version: string }
  database: { connected: boolean; target?: string; schema_version: string | null; expected_schema_version?: string }
  startup: { complete: boolean; attempts: number | null; last_error: string | null; last_success_at: string | null }
  models: {
    mode: string
    demand_forecast: {
      loaded: boolean
      error: string | null
      loaded_at: string | null
      artefact?: { model_id: string; created_utc: string; sha256?: string } | null
      promotion?: { status: string } | null
    }
    shortage_risk: { loaded: boolean; error: string | null; loaded_at: string | null; artefact?: { model_id: string } | null }
  }
  model_state: { active_model_id: string; fallback_reason: string | null }
  data_freshness?: { history_through: string | null; last_inventory_event_at: string | null; forecasts_generated_at: string | null }
  operational: { counters: Record<string, number>; timestamps: Record<string, string>; process_started_at?: string; uptime_seconds: number }
}

const when = (s: string | null | undefined) => utcStamp(s)
const dur = (n: number) => (n >= 3600 ? `${Math.floor(n / 3600)} h ${Math.floor((n % 3600) / 60)} min` : `${Math.floor(n / 60)} min`)

function ChangePassword() {
  const { adopt } = useAuth()
  const { push } = useToast()
  const [v, setV] = useState({ cur: '', next: '', again: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)
  const [ok, setOk] = useState(false)
  const mismatch = v.again !== '' && v.next !== v.again
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (mismatch) return
    setBusy(true)
    setErr(null)
    setOk(false)
    try {
      adopt(await post('/api/auth/change-password', { current_password: v.cur, new_password: v.next }))
      setOk(true)
      setV({ cur: '', next: '', again: '' })
      push('Password updated', 'ok')
    } catch (x) {
      setErr(x instanceof ApiError ? x : new ApiError(0, 'UNKNOWN', String(x)))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card title="Change password">
      <form onSubmit={submit} className="grid gap-3 max-w-sm" data-testid="password-form">
        <label className="text-sm text-soft block">
          Current password
          <input
            type="password"
            autoComplete="current-password"
            required
            className="w-full mt-1.5"
            value={v.cur}
            onChange={(e) => setV({ ...v, cur: e.target.value })}
          />
        </label>
        <label className="text-sm text-soft block">
          New password (12+ characters)
          <input
            type="password"
            autoComplete="new-password"
            required
            minLength={12}
            className="w-full mt-1.5"
            value={v.next}
            onChange={(e) => setV({ ...v, next: e.target.value })}
          />
        </label>
        <label className="text-sm text-soft block">
          Repeat new password
          <input
            type="password"
            autoComplete="new-password"
            required
            className="w-full mt-1.5"
            aria-invalid={mismatch}
            value={v.again}
            onChange={(e) => setV({ ...v, again: e.target.value })}
          />
        </label>
        {mismatch && (
          <div role="alert" className="text-cr text-sm bg-cr/10 border border-cr/30 px-2.5 py-1.5 rounded">
            The two new passwords do not match.
          </div>
        )}
        {err && <ErrorBox error={err} />}
        {ok && (
          <div role="status" className="text-ok text-sm bg-ok/10 border border-ok/30 px-2.5 py-1.5 rounded">
            Password changed. Sessions on other devices were signed out.
          </div>
        )}
        <div className="pt-1">
          <Btn type="submit" primary disabled={busy || mismatch || !v.cur || !v.next}>
            {busy ? 'Saving…' : 'Change password'}
          </Btn>
        </div>
      </form>
    </Card>
  )
}

export default function System() {
  const { user } = useAuth()
  const { refreshKey } = useApp()
  const d = useApi<Detail>('/api/health/detail', refreshKey)
  return (
    <div>
      <PageHeader
        title="System"
        subtitle="Operational state of the service, forecasting models, and stored data coverage (all timestamps UTC)."
      />
      <Async state={d} what="system status">
        {(s) => (
          <>
            <GridHalf>
              <Card title="Service">
                <KV
                  rows={[
                    ['Environment', s.environment],
                    ['API version', s.api_version],
                    [
                      'Build (web · API)',
                      (() => {
                        const b = describeBuild(import.meta.env.VITE_GIT_SHA, s.build?.git_sha)
                        return (
                          <span data-testid="sys-build">
                            {b.web ?? 'dev'} · {b.api ?? 'unknown'}
                            {b.skew && (
                              <>
                                {' '}
                                <Tag tone="wr">Different commits</Tag>
                              </>
                            )}
                          </span>
                        )
                      })(),
                    ],
                    [
                      'Database',
                      <span data-testid="sys-db">
                        <Tag tone={s.database.connected ? 'ok' : 'cr'}>{s.database.connected ? 'Connected' : 'Down'}</Tag>{' '}
                        {s.database.target ?? ''}
                      </span>,
                    ],
                    [
                      'Schema version',
                      <span>
                        {s.database.schema_version ?? (user ? 'unknown' : 'sign in to view')}
                        {s.database.expected_schema_version &&
                          s.database.schema_version &&
                          s.database.expected_schema_version !== s.database.schema_version && (
                            <>
                              {' '}
                              <Tag tone="wr">RELEASE EXPECTS {s.database.expected_schema_version}</Tag>
                            </>
                          )}
                      </span>,
                    ],
                    ['Start-up', <Tag tone={s.startup.complete ? 'ok' : 'wr'}>{s.startup.complete ? 'Complete' : 'Pending'}</Tag>],
                    ['Process uptime', dur(s.operational.uptime_seconds)],
                  ]}
                />
                {s.startup.last_error && <Note>Last start-up error: {s.startup.last_error}</Note>}
              </Card>
              <Card title="Data coverage">
                <KV
                  rows={[
                    ['Consumption history through', s.data_freshness?.history_through ?? 'not recorded'],
                    ['Forecasts generated', when(s.data_freshness?.forecasts_generated_at)],
                    ['Last inventory event', when(s.data_freshness?.last_inventory_event_at)],
                  ]}
                />
                <Note>The scenario is a fixed history, so this shows what the stored data covers in UTC.</Note>
              </Card>
            </GridHalf>
            <GridHalf>
              <Card title="Forecasting model">
                <KV
                  rows={[
                    ['Active model', <span data-testid="sys-active-model">{s.model_state.active_model_id}</span>],
                    ['Configured mode', s.models.mode],
                    [
                      'Trained demand model',
                      s.models.demand_forecast.loaded
                        ? `${s.models.demand_forecast.artefact?.model_id} · ${s.models.demand_forecast.promotion?.status ?? 'no decision'}`
                        : `unavailable (${s.models.demand_forecast.error ?? 'not loaded yet'})`,
                    ],
                    ['Last model load', when(s.models.demand_forecast.loaded_at)],
                    [
                      'Shortage-onset model',
                      s.models.shortage_risk.loaded
                        ? `${s.models.shortage_risk.artefact?.model_id} (benchmark-format scoring only)`
                        : `unavailable (${s.models.shortage_risk.error ?? 'not loaded yet'})`,
                    ],
                  ]}
                />
                {s.model_state.fallback_reason && (
                  <Note>
                    <span data-testid="sys-fallback">{s.model_state.fallback_reason}</span>
                  </Note>
                )}
              </Card>
              <Card title="Operational counters (this process)">
                {!user ? (
                  <p className="text-mu">Sign in to view process operational counters.</p>
                ) : Object.keys(s.operational.counters).length === 0 ? (
                  <p className="text-mu">No failures, fallbacks or throttled requests recorded.</p>
                ) : (
                  <KV rows={Object.entries(s.operational.counters).map(([k, v]) => [k.replace(/_/g, ' '), v])} />
                )}
                <Note>Failures, fallbacks and rejected requests are counted here and written to the structured server log.</Note>
              </Card>
            </GridHalf>
          </>
        )}
      </Async>
      {user ? (
        <>
          <Card title="Signed in as" className="mb-3">
            <KV
              rows={[
                ['User', user.username],
                ['Role', user.role],
              ]}
            />
          </Card>
          <ChangePassword />
        </>
      ) : (
        <Card title="Current session" className="mb-3">
          <KV
            rows={[
              ['Session', 'Not signed in'],
              ['Access', 'Read-only views'],
            ]}
          />
          <Note>Password management and write operations require signing in with an authorized operator or administrator account.</Note>
        </Card>
      )}
    </div>
  )
}
