import { fx } from './format'

export type EntryType = 'COUNT' | 'RECEIVE' | 'ISSUE'
export const ENTRY_LABELS: Record<EntryType, string> = {
  COUNT: 'Count: what is there now',
  RECEIVE: 'Delivery received',
  ISSUE: 'Issued to users',
}

const parse = (text: string) => (/^\d+(\.\d)?$/.test(text.trim()) ? Number(text) : null)

export function stockAfter(type: EntryType, held: number, quantity: string): number | null {
  const q = parse(quantity)
  if (q === null) return null
  return type === 'COUNT' ? q : type === 'RECEIVE' ? held + q : held - q
}

/** Why the entry cannot be saved, or null. The server repeats every check. */
export function entryProblem(type: EntryType, held: number, quantity: string): string | null {
  const q = parse(quantity)
  if (q === null) return 'Enter a quantity of 0 or more, with at most one decimal.'
  if (q > 1_000_000) return 'A single entry cannot be more than 1,000,000.'
  if (type !== 'COUNT' && q === 0) return 'Enter a quantity above 0.'
  if (type === 'ISSUE' && q > held) return `Only ${fx(held)} scenario units are held here.`
  return null
}

/** Whether the submit button should be disabled. During an unconfirmed retry (same entry id), keep it enabled even if reloaded stock now disagrees. */
export function submitDisabled(busy: boolean, after: number | null, emptying: boolean, nothingLeft: boolean, retrying: boolean): boolean {
  if (busy) return true
  if (retrying) return false
  return after === null || (emptying && !nothingLeft)
}

/** getRandomValues, not randomUUID: the latter is missing on plain-HTTP addresses. */
export const newEntryId = () =>
  'entry-' + Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('')
