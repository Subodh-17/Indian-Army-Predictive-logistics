/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Must stay empty (or a same-origin path) in production builds: see src/apiBase.ts. */
  readonly VITE_API_BASE?: string
  /** Commit the bundle was built from (set from VERCEL_GIT_COMMIT_SHA in vite.config.ts). */
  readonly VITE_GIT_SHA?: string
}
