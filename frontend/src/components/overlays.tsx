import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react'
import { Btn, StatusBadge, type BadgeTone } from './ui'

// ---- Modal behaviour shared by every dialog: focus moves in, Tab stays in, Escape closes, focus returns to the opener ----
export function useModal(box: RefObject<HTMLElement>, onClose: () => void, active = true) {
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  }, [onClose])
  useEffect(() => {
    if (!active) return
    const opener = document.activeElement
    const stops = () =>
      Array.from(box.current?.querySelectorAll<HTMLElement>('a[href], button, input, select, textarea, [tabindex="0"]') ?? []).filter(
        (e) => !(e as HTMLButtonElement).disabled && e.offsetParent !== null
      )
    if (!box.current?.contains(document.activeElement)) (box.current?.querySelector<HTMLElement>('input') ?? stops()[0])?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        close.current()
        return
      }
      if (e.key !== 'Tab') return
      const s = stops(),
        first = s[0],
        last = s[s.length - 1],
        inside = box.current?.contains(document.activeElement)
      if (!first) return
      if (e.shiftKey && (!inside || document.activeElement === first)) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && (!inside || document.activeElement === last)) {
        e.preventDefault()
        first.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus()
    }
  }, [active, box])
}

// ---- Destructive Confirmation Dialog (F-04: typed confirmation + focus management + Escape cancel) ----
export function ConfirmDialog({
  title,
  consequence,
  phrase,
  confirmLabel,
  busy = false,
  onConfirm,
  onCancel,
}: {
  title: string
  consequence: ReactNode
  phrase: string
  confirmLabel: string
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const [typed, setTyped] = useState('')
  const box = useRef<HTMLFormElement>(null)
  const id = useId()
  const cancel = () => {
    if (!busy) onCancel()
  } // a request that was sent cannot be taken back
  useModal(box, cancel)
  const ok = typed.trim() === phrase
  return (
    <div
      className="fixed inset-0 z-[2000] bg-black/65 flex items-center justify-center p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) cancel()
      }}
    >
      <form
        ref={box}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        aria-describedby={`${id}-desc`}
        data-testid="confirm-dialog"
        onSubmit={(e) => {
          e.preventDefault()
          if (ok && !busy) onConfirm()
        }}
        className="panel border-cr/70 p-5 w-full max-w-md"
      >
        <h2 id={`${id}-title`} className="m-0 text-md font-semibold text-tx mb-2">
          {title}
        </h2>
        <div id={`${id}-desc`} className="text-base text-soft leading-relaxed mb-4">
          {consequence}
        </div>
        <label htmlFor={`${id}-input`} className="block text-sm text-mu mb-1.5">
          Type <b className="font-mono text-tx">{phrase}</b> to confirm
        </label>
        <input
          id={`${id}-input`}
          type="text"
          autoComplete="off"
          spellCheck={false}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          className="w-full mb-4"
          data-testid="confirm-input"
        />
        <div className="flex justify-end gap-2">
          <Btn onClick={cancel} disabled={busy} data-testid="confirm-cancel">
            Cancel
          </Btn>
          <Btn type="submit" primary disabled={!ok || busy} data-testid="confirm-submit">
            {confirmLabel}
          </Btn>
        </div>
      </form>
    </div>
  )
}

// ---- Toast Notifications (W-7 standard component) ----
export interface ToastMessage {
  id: number
  tone: BadgeTone
  text: string
}
interface ToastCtx {
  push: (text: string, tone?: BadgeTone) => void
}
const ToastContext = createContext<ToastCtx>({ push: () => {} })
export const useToast = () => useContext(ToastContext)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastMessage[]>([])
  const seq = useRef(0)
  const push = useCallback((text: string, tone: BadgeTone = 'ok') => {
    const id = ++seq.current
    setItems((prev) => [...prev.slice(-2), { id, tone, text }])
    window.setTimeout(() => setItems((prev) => prev.filter((x) => x.id !== id)), 5000)
  }, [])
  return (
    <ToastContext.Provider value={{ push }}>
      {children}
      {items.length > 0 && (
        <div className="fixed bottom-16 md:bottom-4 right-4 z-[1800] flex flex-col gap-2 max-w-sm pointer-events-none" aria-live="polite">
          {items.map((t) => (
            <div key={t.id} role="status" className="panel px-3.5 py-2.5 text-sm flex items-center gap-2 pointer-events-auto border-ln">
              <StatusBadge tone={t.tone}>{t.tone === 'cr' ? 'ERROR' : t.tone === 'wr' ? 'NOTICE' : 'DONE'}</StatusBadge>
              <span className="text-tx">{t.text}</span>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => setItems((prev) => prev.filter((x) => x.id !== t.id))}
                className="ml-auto text-mu hover:text-tx text-xs px-1.5 py-0.5 cursor-pointer"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}
    </ToastContext.Provider>
  )
}
