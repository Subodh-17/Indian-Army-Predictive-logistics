import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { checkApiBase } from './src/apiBase'

// Dev server proxies /api to the FastAPI backend (override with VITE_PROXY_TARGET).
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  if (command === 'build' && mode === 'production') {
    // F-01: a cross-origin API base takes production down (CSP connect-src 'self' + SameSite=Strict cookie). Fail the build instead.
    const verdict = checkApiBase(env.VITE_API_BASE)
    if (!verdict.ok) throw new Error(`[build guard] ${verdict.reason}`)
  }
  // Build provenance shown in the UI footer and System page: Vercel provides VERCEL_GIT_COMMIT_SHA at build time.
  const gitSha = (env.VITE_GIT_SHA || env.VERCEL_GIT_COMMIT_SHA || '').trim()
  return {
    plugins: [react()],
    define: { 'import.meta.env.VITE_GIT_SHA': JSON.stringify(gitSha) },
    server: { proxy: { '/api': { target: process.env.VITE_PROXY_TARGET || 'http://localhost:8000', changeOrigin: true } } },
    build: {
      // Split vendor libraries into separate chunks for better long-term caching.
      // React is NOT split separately — Vite already hoists it into the main chunk via its module graph.
      rollupOptions: {
        output: {
          manualChunks: {
            // Charting library: recharts + d3 shims (~158 KB gzip)
            charts: ['recharts'],
            // Mapping library: leaflet + react-leaflet (~45 KB gzip)
            map: ['leaflet', 'react-leaflet'],
          },
        },
      },
      // Raise advisory limit; the charts chunk is large by nature (d3 is bundled inside recharts)
      chunkSizeWarningLimit: 600,
    },
  }
})
