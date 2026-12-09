export interface ErrorWithStatus {
  status?: number | null
}

/**
 * Compatibility fallback activates strictly when /api/dashboard/summary returns
 * HTTP 404 (not deployed on the active backend release). All other errors
 * (401, 403, 500, 502, 503, timeouts, unreachable) must surface normally.
 */
export function shouldUseLegacyDashboardFallback(error: ErrorWithStatus | null | undefined): boolean {
  return error?.status === 404
}
