/**
 * Build-time guard for VITE_API_BASE (audit finding F-01).
 *
 * The deployed app must call the API on its own origin (the `/api/*` rewrite):
 *  - the Content-Security-Policy is `connect-src 'self'`, so the browser blocks any other origin, and
 *  - the session cookie is SameSite=Strict, so a cross-origin API would never receive it.
 * A production build therefore accepts only an empty value or a same-origin path such as `/backend`.
 */
export type ApiBaseVerdict = { ok: true } | { ok: false; reason: string }

export function checkApiBase(value: string | undefined | null): ApiBaseVerdict {
  const v = (value ?? '').trim()
  if (v === '') return { ok: true }
  if (/^[a-z][a-z0-9+.-]*:/i.test(v) || v.startsWith('//')) {
    return {
      ok: false,
      reason:
        `VITE_API_BASE=${JSON.stringify(v)} points at another origin. The production CSP (connect-src 'self') blocks it and the ` +
        'SameSite=Strict session cookie would not be sent. Leave VITE_API_BASE unset so the app uses the same-origin /api rewrite.',
    }
  }
  if (!v.startsWith('/'))
    return { ok: false, reason: `VITE_API_BASE=${JSON.stringify(v)} must be empty or a same-origin path starting with "/".` }
  return { ok: true }
}

/** Short form of a commit SHA for display; anything that is not hex becomes null. */
export function shortSha(sha: string | undefined | null): string | null {
  const v = (sha ?? '').trim().toLowerCase()
  return /^[0-9a-f]{7,40}$/.test(v) ? v.slice(0, 7) : null
}

export interface BuildStamp {
  web: string | null
  api: string | null
  skew: boolean
}

/** Compare the commit the web bundle was built from with the commit the API reports. Skew is flagged only when both are known. */
export function describeBuild(webSha: string | undefined | null, apiSha: string | undefined | null): BuildStamp {
  const web = shortSha(webSha),
    api = shortSha(apiSha)
  return { web, api, skew: web !== null && api !== null && web !== api }
}
