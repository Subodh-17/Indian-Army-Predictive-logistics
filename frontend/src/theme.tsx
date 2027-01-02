import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'plsd-theme'

/** Concrete hex/rgb strings for SVG chart & map canvas libraries that cannot resolve CSS custom properties. */
export interface Palette {
  grid: string
  axis: string
  tx: string
  mu: string
  accent: string
  danger: string
  warn: string
  ok: string
  info: string
  ttBg: string
  ttBorder: string
}

export const PALETTES: Record<Theme, Palette> = {
  dark: {
    grid: '#262d31',
    axis: '#9aa4aa',
    tx: '#e6eaec',
    mu: '#9aa4aa',
    accent: '#d9a441',
    danger: '#f78076',
    warn: '#e8b93a',
    ok: '#4cc38a',
    info: '#5aa9e6',
    ttBg: '#151a1d',
    ttBorder: '#262d31',
  },
  light: {
    grid: '#dadfe3',
    axis: '#59636a',
    tx: '#14181b',
    mu: '#59636a',
    accent: '#8a5a00',
    danger: '#a61e16',
    warn: '#785000',
    ok: '#12683c',
    info: '#1d5f99',
    ttBg: '#ffffff',
    ttBorder: '#dadfe3',
  },
}

const read = (): Theme => {
  try {
    return localStorage.getItem(KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

interface Ctx {
  theme: Theme
  toggle: () => void
  palette: Palette
}
const C = createContext<Ctx>({ theme: 'dark', toggle: () => {}, palette: PALETTES.dark })
export const useTheme = () => useContext(C)
export const usePalette = () => useContext(C).palette

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(read)
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
  }, [theme])
  const toggle = useCallback(
    () =>
      setTheme((t) => {
        const n: Theme = t === 'dark' ? 'light' : 'dark'
        try {
          localStorage.setItem(KEY, n)
        } catch (error) {
          console.warn('The theme will not be remembered', error)
        }
        return n
      }),
    []
  )
  const value = useMemo(() => ({ theme, toggle, palette: PALETTES[theme] }), [theme, toggle])
  return <C.Provider value={value}>{children}</C.Provider>
}
