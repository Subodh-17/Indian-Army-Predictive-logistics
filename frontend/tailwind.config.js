/** @type {import('tailwindcss').Config} */
// Semantic CSS variable palette (src/index.css) serves both Dark (default) and Light themes.
const v = (n) => `rgb(var(--${n}) / <alpha-value>)`
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: v('bg'),
        pn: v('pn'),
        pn2: v('pn2'),
        ln: v('ln'),
        tx: v('tx'),
        mu: v('mu'),
        hi: v('hi'),
        ac: v('ac'),
        act: v('act'),
        onac: v('onac'),
        ok: v('ok'),
        wr: v('wr'),
        wrf: v('wrf'),
        cr: v('cr'),
        info: v('info'),
        ins: v('ins'),
        hov: v('hov'),
        rowln: v('rowln'),
        bar: v('bar'),
        side: v('side'),
        soft: v('soft'),
        errbg: v('errbg'),
        errtx: v('errtx'),
        warnbg: v('warnbg'),
        footbg: v('footbg'),
      },
      fontFamily: {
        sans: ['Inter', '"Segoe UI"', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'Menlo', 'Consolas', 'monospace'],
      },
      fontSize: {
        xs: ['13px', { lineHeight: '18px' }],
        sm: ['14px', { lineHeight: '20px' }],
        base: ['15px', { lineHeight: '22px' }],
        md: ['17px', { lineHeight: '24px' }],
        lg: ['24px', { lineHeight: '30px' }],
        num: ['30px', { lineHeight: '36px' }],
      },
      borderRadius: {
        xs: '2px',
        sm: '3px',
        DEFAULT: '4px',
        md: '4px',
      },
    },
  },
  plugins: [],
}
