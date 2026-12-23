# Project Context: Predictive Logistics and Forward Supply Chain (SIH PS 26251)

**Snapshot taken:** 2026-12-09. Every statement here was observed directly unless it is marked **(hypothesis)**.

## 1. Repository and branches

| Item | Observed state |
|---|---|
| Git remote | `https://github.com/Subodh-17/Predictive_Logistics_SIH_26251.git`. The brief names `Subodh-17/Indian-Army-Predictive-logistics`; GitHub resolves both, so this is probably a rename or redirect **(hypothesis)**. |
| Local checkout | Branch `main` at `7ae8532` at the time of the audit (12 commits behind). **Synced later the same day:** `main` = `origin/main` @ `03d652a`; local edits preserved on `wip/local-antigravity-2026-12-09` (see `PROGRESS.md`). |
| Local uncommitted work | 27 modified tracked files and 15 untracked files, from earlier "Antigravity" and Phase 2A sessions. **18 of the modified files were also changed upstream** (see `MASTER_ENGINEERING_AUDIT.md`, F-03). |
| Upstream since `7ae8532` | Phase 2A merge (`17b30a4` via PR #2); Waves 1–3 hardening (PRs #4, #5, #6); migration `0006` RLS and role hardening (PR #7, merged 2026-12-09). |
| Other local branches | `backup/feat-postgis-hardening-0bfbb04`, `feat/phase2b-db-hardening`, `feat/postgis-hardening-and-ci`, `integrate/v8-hardened-review`, `master`. All untouched. |
| Code base audited | **`origin/main` @ `03d652a`**, inspected in a temporary detached worktree. Stale local files were not the basis of findings, except where the local file is identical. |

## 2. Runtime topology (production)

```
Browser ──> Vercel (static SPA, CSP headers, /api/* rewrite) ──> Render web service (FastAPI, Docker, 1 process)
                                                                      │
                                                                      └──> Supabase PostgreSQL 17.11 + PostGIS 3.3.7
                                                                           (Supavisor session pooler :5432)
```

| Component | Observed |
|---|---|
| Frontend URL | `https://predictive-logistics-sih-26251.vercel.app`. Vite and React 18 SPA, Tailwind, Leaflet (OpenStreetMap tiles), Recharts. |
| Vercel bundle | `assets/index-jsohX7m3.js` contains the literal API base `https://predictive-logistics-sih-26251.onrender.com` with a 25 s request timeout. The bundle was therefore built from Wave 3 or later, with `VITE_API_BASE` set in the Vercel build environment. |
| Vercel response headers | `content-security-policy: … connect-src 'self' …`, HSTS preload, `X-Frame-Options: DENY`, `Permissions-Policy`. |
| **Production frontend status** | **Broken.** Every API call is blocked by the browser: `connect-src 'self'` forbids the cross-origin Render URL. The UI shows "SERVICE UNREACHABLE". |
| Backend through the Vercel rewrite | Healthy: `GET /api/health/ready` returns `200 {"database":true,"startup_complete":true}`, and `/api/dashboard` answers in about 0.8 s. |
| Backend process | `api_version 8.0.0`, `environment production`. It was cold-started by this audit's first request (uptime 81 s at 07:56 UTC), which shows free-tier spin-down. |
| Production schema version | **`0004`** (`/api/health/detail`). Migrations `0005` and `0006` exist on `origin/main` but are not applied. |
| Render code version | **(hypothesis, strong)** A pre-`17b30a4` commit. A process reporting ready at schema `0004` can only be running code whose newest migration is `0004`: with `AUTO_MIGRATE=1`, newer code would have migrated, and with `AUTO_MIGRATE=0` it would have refused to start. |
| Forecast model | `ewma-weather-seasonal-v1` (statistical). The trained LightGBM model is not promoted (it missed the improvement gate). Forecasts were generated `2026-10-24`, and history runs through `2026-06-18`. |

## 3. Data

- The whole scenario is illustrative: 8 locations (3 depots, 5 forward bases), 10 supplies, 8 vehicles, 8 routes, 140 weather days, 5,500 consumption rows and 80 inventory rows.
- In production, `users` holds 0 rows, so nobody can sign in until an administrator is bootstrapped (see the Phase 2B runbook).
- The UI and API label all data as fictional and simulated. The base map, however, shows real Indian geography (Jabalpur, Mandla, Gondia) under fictional site names (audit F-11).

## 4. Roles (application)

| Role | Capabilities (from code) |
|---|---|
| Anonymous evaluator | Every read-only GET. No writes. |
| `viewer` | Same as the evaluator, while signed in. |
| `operator` | IoT scan/simulate, what-if simulation run and save. |
| `admin` | All of the above, plus user administration, audit log, inventory reset, and forecast recompute. |

## 5. Verification performed today (all local, on `origin/main` @ `03d652a`)

| Check | Command | Result |
|---|---|---|
| Backend lint | `ruff check backend` | Exit 0, "All checks passed!" |
| Backend tests | `pytest backend/tests` | Exit 0: **291 passed, 201 skipped**. Skips are DB tests, because no local PostGIS was reachable. |
| Frontend typecheck | `npm run typecheck` | Exit 0 |
| Frontend unit tests | `npm test` | 2/2 pass |
| Frontend build | `npm run build` | Exit 0. The largest chunk is `charts` at 558.7 kB (158.3 kB gzip). |
| Live probes | Read-only `GET`s through the browser to the Vercel origin | See §2 |
| UI review | Local Vite dev server (`origin/main` code) proxying anonymous `GET`s to the production API | Screens captured at desktop (800×600 pane) and mobile (375×812) |

**Not run:**
- DB-backed tests (no local PostGIS).
- Playwright E2E.
- Anything that writes to production.
- Any deploy or migration.

## 6. Related documents

- Phase 2B production plan and its independent review, kept outside this repository (review verdict: REJECTED, unsafe to execute as written).
- Earlier backlog: `docs/CLAUDE_LOGISTICS_NEXT_BACKLOG.md` (local, untracked).
