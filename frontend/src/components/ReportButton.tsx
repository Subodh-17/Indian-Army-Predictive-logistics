import { useState } from 'react'
import { ApiError, download, qs, scenarioQs } from '../api'
import type { Scenario } from '../types'
import { Btn, useToast } from './ui'

/** Downloads the planning report for a scenario: one HTML file to read, print or save as PDF. */
export default function ReportButton({ scenario }: { scenario: Scenario }) {
  const { push } = useToast()
  const [busy, setBusy] = useState(false)
  async function save() {
    setBusy(true)
    try {
      await download('/api/report' + qs(scenarioQs(scenario)), 'logistics-planning-report.html')
      push('Planning report downloaded', 'ok')
    } catch (e) {
      push(
        e instanceof ApiError && e.status === 404
          ? 'The planning report needs a newer server version.'
          : `The planning report could not be created. ${(e as Error).message}`,
        'cr'
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <Btn
      disabled={busy}
      onClick={() => {
        void save()
      }}
      data-testid="planning-report"
    >
      {busy ? 'Preparing…' : 'Download planning report'}
    </Btn>
  )
}
