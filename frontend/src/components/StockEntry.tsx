import { useRef, useState, type FormEvent } from 'react'
import { ApiError, post, useApi } from '../api'
import { useAuth } from '../auth'
import { fx, utcStamp } from '../format'
import { ENTRY_LABELS, entryProblem, newEntryId, stockAfter, submitDisabled, type EntryType } from '../stockEntry'
import { Btn, Card, ErrorBox, Tag } from './ui'

interface Held {
  location: string
  kind: 'DEPOT' | 'FORWARD'
  supply: string
  stock: number
}
interface Saved {
  already_saved: boolean
  stock_before: number
  stock_after: number
  event_time: string
  recorded_by: string
}
const EMPTY = { type: 'COUNT' as EntryType, location: '', supply: '', quantity: '', note: '' }

export default function StockEntry({ refreshKey, onSaved }: { refreshKey: number; onSaved: () => void }) {
  const { can } = useAuth()
  const held = useApi<Held[]>('/api/inventory/stock', refreshKey)
  const [v, setV] = useState(EMPTY)
  const [nothingLeft, setNothingLeft] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<ApiError | null>(null)
  const [saved, setSaved] = useState<(Saved & { what: string }) | null>(null)
  const entryId = useRef('') // kept until the entry is saved or changed, so a repeat is never counted twice

  const change = (next: Partial<typeof EMPTY>) => {
    entryId.current = ''
    setNothingLeft(false)
    setErr(null)
    setSaved(null)
    setV({ ...v, ...next })
  }
  const rows = held.data ?? []
  const places = (kind: Held['kind']) => Array.from(new Set(rows.filter((r) => r.kind === kind).map((r) => r.location)))
  const now = rows.find((r) => r.location === v.location && r.supply === v.supply)?.stock
  const problem = now === undefined || !v.quantity ? null : entryProblem(v.type, now, v.quantity)
  const after = now === undefined || problem ? null : stockAfter(v.type, now, v.quantity)
  const emptying = after === 0 && now !== 0
  const unsure = err !== null && (err.status === 0 || err.status >= 500)
  const retrying = unsure && entryId.current !== ''

  async function save(e: FormEvent) {
    e.preventDefault()
    entryId.current ||= newEntryId()
    setBusy(true)
    setErr(null)
    try {
      const r = await post<Saved>('/api/inventory/entries', {
        entry_id: entryId.current,
        entry_type: v.type,
        location_id: v.location,
        supply_id: v.supply,
        quantity: Number(v.quantity),
        note: v.note.trim() || null,
      })
      entryId.current = ''
      setNothingLeft(false)
      setSaved({ ...r, what: `${v.supply} at ${v.location}` })
      setV({ ...v, quantity: '', note: '' })
      onSaved()
    } catch (x) {
      setErr(x instanceof ApiError ? x : new ApiError(0, 'UNKNOWN', String(x)))
      held.reload()
    } finally {
      setBusy(false)
    }
  }

  if (!can('operator'))
    return (
      <Card title="Enter stock">
        <p role="note" data-testid="stock-readonly">
          Only operators can enter stock. You can read every entry in the list of stock events.
        </p>
      </Card>
    )

  return (
    <Card title="Enter stock">
      <p className="text-xs text-mu mt-0 mb-3">
        <Tag tone="wr">Exercise</Tag> Entries change the exercise scenario, not the records of a real store.
      </p>
      <form onSubmit={save} data-testid="stock-form">
        <fieldset disabled={busy} className="m-0 p-0 border-0 min-w-0 grid gap-3 sm:grid-cols-2">
          <label className="text-xs text-mu">
            What happened
            <br />
            <select className="w-full" value={v.type} onChange={(e) => change({ type: e.target.value as EntryType })}>
              {Object.entries(ENTRY_LABELS).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs text-mu">
            Base or depot
            <br />
            <select className="w-full" required value={v.location} onChange={(e) => change({ location: e.target.value })}>
              <option value="">Choose</option>
              <optgroup label="Bases">
                {places('FORWARD').map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </optgroup>
              <optgroup label="Depots">
                {places('DEPOT').map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </optgroup>
            </select>
          </label>
          <label className="text-xs text-mu">
            Supply
            <br />
            <select className="w-full" required value={v.supply} onChange={(e) => change({ supply: e.target.value })}>
              <option value="">Choose</option>
              {Array.from(new Set(rows.map((r) => r.supply))).map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <label className="text-xs text-mu">
            Quantity (scenario units)
            <br />
            <input
              type="text"
              className="w-full"
              inputMode="decimal"
              autoComplete="off"
              required
              value={v.quantity}
              aria-invalid={problem !== null && !retrying}
              aria-describedby="stock-preview"
              onChange={(e) => change({ quantity: e.target.value })}
            />
          </label>
          <label className="text-xs text-mu sm:col-span-2">
            Note (optional)
            <br />
            <input type="text" className="w-full" maxLength={200} value={v.note} onChange={(e) => change({ note: e.target.value })} />
          </label>
          <p
            id="stock-preview"
            aria-live="polite"
            data-testid="stock-preview"
            className={`sm:col-span-2 m-0 text-sm ${problem && !retrying ? 'text-cr' : 'text-tx'}`}
          >
            {now === undefined ? (
              'Choose a place and a supply to see what is held now.'
            ) : (
              <>
                Held now: <b>{fx(now)}</b>.{' '}
                {retrying && problem
                  ? 'Stock changed after your previous attempt. Save again to confirm whether it was already recorded.'
                  : problem ??
                    (after !== null && (
                      <>
                        After saving: <b>{fx(after)}</b>.
                      </>
                    ))}
              </>
            )}
          </p>
          {emptying && (
            <label className="sm:col-span-2 text-sm text-cr flex gap-2 items-center">
              <input type="checkbox" checked={nothingLeft} onChange={(e) => setNothingLeft(e.target.checked)} />
              Yes, nothing will be left there
            </label>
          )}
          <div className="sm:col-span-2">
            <Btn type="submit" primary disabled={submitDisabled(busy, after, emptying, nothingLeft, retrying)}>
              {busy ? 'Saving' : unsure ? 'Save again' : 'Save entry'}
            </Btn>
          </div>
        </fieldset>
      </form>
      {held.error && !held.data && <ErrorBox error={held.error} />}
      {err && (
        <div className="mt-3">
          <ErrorBox error={err} />
          {unsure && (
            <p className="text-sm mt-2 mb-0">
              We could not confirm that this entry was saved. Save it again without changing it: it will not be counted twice.
            </p>
          )}
        </div>
      )}
      {saved && (
        <p role="status" data-testid="stock-saved" className="text-sm text-ok mt-3 mb-0">
          {saved.already_saved ? 'Already saved, not counted again' : 'Saved'}: {saved.what}, {fx(saved.stock_before)} →{' '}
          {fx(saved.stock_after)}, by {saved.recorded_by} at {utcStamp(saved.event_time)}.
        </p>
      )}
    </Card>
  )
}
