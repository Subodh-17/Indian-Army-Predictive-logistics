# Target Architecture

**Status:** proposed, 2026-12-09.

**Baseline:** `origin/main` @ `03d652a`, described in [`PROJECT_CONTEXT.md`](../audits/PROJECT_CONTEXT.md).

**Constraint:** evolve the system in place. No module is rewritten unless a finding in [`MASTER_ENGINEERING_AUDIT.md`](../audits/MASTER_ENGINEERING_AUDIT.md) justifies it. Existing `/api/*` contracts stay valid; new endpoints are additive.

## 1. Topology (unchanged in shape)

```
Browser ── HTTPS ──> Vercel (static SPA + security headers + /api/* rewrite)  ── same origin for the browser
                          │
                          └── HTTPS ──> Render web service (FastAPI, 1 instance; GIT_SHA baked in)
                                             │  pooled connections (Supavisor session :5432)
                                             └──> Supabase PG17 + PostGIS
                                                   roles: plsd_owner (migrations, out-of-band) · plsd_app (runtime, RLS) · plsd_worker
```

**Invariant (F-01):** the browser talks only to its own origin.
- `VITE_API_BASE` is empty in every production build, and the build fails otherwise.
- The CSP stays `connect-src 'self'`.
- The session cookie stays `SameSite=Strict`.

## 2. Frontend

| Concern | Today | Target | Change size |
|---|---|---|---|
| Routing | Tab held in `useState` (`state.tsx:19`) | `react-router` with URL state (`?loc=&sup=&route=`); `AppState` keeps only cross-view state (scenario overlay, auth) | M |
| Data fetching | `useApi` per component, about 14 calls on the dashboard | Keep `useApi`; add a small in-memory cache keyed by URL with stale-while-revalidate (about 40 lines) so views share responses; the dashboard uses `/api/dashboard/summary` | S–M |
| Polling | Fixed 10 s | Visibility-aware, with back-off (§6 of the design spec) | XS |
| Design tokens | CSS vars plus ad-hoc sizes (9–40 px), gradients | Tokens from the design spec §3 in `tailwind.config.js`; remove `.bento-card*`; `statusColor` returns tokens | S |
| Components | `ui.tsx` (Card, Kpi, Tag, Btn…) | Extend rather than replace: add `StatusBadge`, `DataTable`, `DecisionCard`, `ConfirmDialog`, `FreshnessStamp`, `StateBlock` | M |
| Charts | Recharts chunk, 558.7 kB | Keep Recharts and lazy-load it below the fold. The dashboard top section has no chart (heat table instead), so it leaves the critical path. | S |
| Map | react-leaflet; `VITE_TILE_URL` with OSM fallback | Keep it; set `VITE_TILE_URL` to a neutral or no-labels provider (D-4/D-6); add a layer control and a selection URL sync | S |
| Build provenance | Hardcoded "V8.0" | `VITE_GIT_SHA` from `VERCEL_GIT_COMMIT_SHA`, shown in the status strip and System page | XS |
| Tests | 2 node:test unit tests; Python Playwright E2E in CI | Add unit tests for routing and URL parsing, the stale and freshness logic, and the slider mapping; one E2E per primary workflow (§1 of the design spec) | M |

## 3. Backend

### 3.1 Request path and computation (F-07)

```
request ─> Ctx dependency ─> SnapshotCache.get(version_key) ─(miss)─> load_snapshot() + engine.compute() ─> store
                                         ▲
             mutations (iot scan/simulate/reset, forecast recompute, simulation apply) call SnapshotCache.invalidate()
```

- **`version_key`:** `(max(iot_events.id), max(inventory.updated_at), max(forecasts.generated_at), scenario-params hash)`. Reading it is one cheap query. A TTL of 30 s acts as a safety net.
- **Location:** process-local in `services/snapshot_cache.py` with a lock, which is valid for a single instance. If the service scales out (F-29), move the version key check to the database, which already works, and drop the TTL.
- **Compatibility:** response shapes are unchanged.

### 3.2 Error model (F-05)

| Exception | HTTP | `code` |
|---|---|---|
| `OperationalError`, `InterfaceError` (connection class) | 503 | `DB_UNAVAILABLE` |
| `NotReadyError` (new, raised by bootstrap only) | 503 | `NOT_READY` |
| `IntegrityError` | 409 | `CONFLICT` |
| psycopg `InsufficientPrivilege` (wrapped in `ProgrammingError`) | 403 | `FORBIDDEN` (logged at ERROR, with the request id) |
| Other `DBAPIError`, `RuntimeError` | 500 | `INTERNAL` (scrubbed message, with the request id) |

The frontend `api.ts` already maps codes, so add `CONFLICT` and `INTERNAL` copy to it.

### 3.3 Endpoint changes (all additive or tightened)

| Endpoint | Change | Reason |
|---|---|---|
| `GET /api/health` | Add `git_sha`, `schema_version`, `expected_schema_version` | F-02, F-18 |
| `GET /api/health/detail` | Require the `admin` role, or `Authorization: Bearer <MONITOR_TOKEN>` | F-06 |
| `GET /api/forecast/challenger` | Serve the cached result only; when it is cold, return `{"status":"not_computed"}` (HTTP 200, so the contract shape stays compatible) | F-13 |
| `POST /api/forecast/recompute` (admin) | Also recomputes the challenger cache | F-13 |
| `GET /api/dashboard/summary` **(new)** | Decisions top N, location × supply days-of-supply matrix, transport capacity, last 10 events, freshness: all from one computed snapshot | F-07, F-09 |

### 3.4 Concurrency

Keep the existing `_state_lock`, `_challenger_lock` and the migration advisory lock. Add a lock around `SnapshotCache` fills, so that a single flight runs per `version_key`.

## 4. Data layer

- **Schema:** no change is needed for the work today. Drop `consumption_series_ix` (F-30) in the *next* numbered migration, only after the Phase 2B rollout is settled.
- **Roles and RLS (0005/0006):**
  - The design is sound.
  - The rollout follows a revised Phase 2B plan that addresses review blockers B-1 to B-3:
    - migrations applied out-of-band by the owner role, with `AUTO_MIGRATE=0` set *before* the deploy;
    - LF-normalised checksums;
    - a corrected grant gate that accounts for PostGIS and `supabase_admin` default ACLs.
  - Not part of today's work.
- **Freshness:** `forecasts.generated_at` and `history_through` already exist. Expose them in `/api/dashboard/summary`; no schema change.

## 5. Security boundaries (target)

| Boundary | Control | State |
|---|---|---|
| Browser ↔ origin | CSP `connect-src 'self'`, HSTS, `X-Frame-Options: DENY`, COOP | Live; keep |
| Session | HttpOnly, Secure, SameSite=Strict cookie, plus a HMAC CSRF header bound to `jti` | Live in code; keep |
| Authorization | Server-side `require_role`; DB RLS by `app.actor_role` | RLS merged, **not deployed** |
| Anonymous surface | GETs of scenario data only; no training, no internals | After W-4 |
| Rate limiting | In-process sliding window; trusted proxy hops | Keep. Revisit with a shared store if scaled out. |
| Secrets | Render and Vercel env vars only; none in the repo | Keep. Add a CI secret scan (gitleaks). |

## 6. Delivery and operations

| Concern | Target |
|---|---|
| CI parity | Python 3.12 and `postgis/postgis:17-3.5` (F-20); keep ruff, pytest, tsc, `npm test`, build, npm audit and the E2E job |
| Deploy order | Database migration (owner, out-of-band) → API (`AUTO_MIGRATE=0`) → web. Each step verified with `/api/health` `git_sha` and `schema_version`. |
| Auto-deploy | Render: off, deploys gated manually until Phase 2B is closed. Vercel: on (static, and rollback is instant). |
| Version skew detection | The UI compares `VITE_GIT_SHA` with the API `git_sha` and shows a non-blocking notice if they differ |
| Observability | Structured JSON logs with request id (already present); add per-endpoint latency histograms to `metrics`; Render health check on `/api/health/ready` |
| Cold start | Product decision D-5. Until it is made, the UI shows the "Waking" state (design spec §6). |
| Vercel config | One canonical `vercel.json` (D-7) |

## 7. Migration path

Each step can ship and be rolled back on its own.

1. W-1 build guard, W-2 version stamping, W-3 error model, W-4 safety fixes, W-9 polling, W-10 CI parity. All are small and independent.
2. W-5 snapshot cache (backend only; no contract change).
3. W-6 routing, then W-7 tokens (frontend; visual change only).
4. W-8 dashboard rebuild on top of `/api/dashboard/summary`. Old components stay until the new dashboard passes AC-8.
5. Later: mobile shell, basemap and tile provider, Phase 2B rollout, shared rate-limit store.
