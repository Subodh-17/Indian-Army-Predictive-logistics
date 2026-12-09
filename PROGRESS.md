# Progress Log

## 2026-12-09: Principal engineering and product design audit

### Done

- Inspected `origin/main` @ `03d652a` in a temporary detached worktree (scratchpad, outside the repo):
  - backend: `main.py`, `auth.py`, `security.py`, `database.py`, `bootstrap.py`, `migrate.py`, routers, `repository.py`;
  - migrations 0001–0006;
  - frontend: `App`, `state`, `api`, pages, `ui`, `index.css`, `format.ts`, `LogisticsMap`;
  - CI workflow, `vercel.json` (both copies), `render.yaml`.
- Probed production read-only (GETs only):
  - **found the P0**: CSP `connect-src 'self'` blocks the build-time Render API base, so the live UI is unusable;
  - backend healthy through the same-origin rewrite;
  - schema `0004`.
- Reviewed the UX:
  - ran a local Vite dev server on the `origin/main` code, proxying anonymous GETs to production;
  - measured dashboard height, section count, font sizes and API fan-out at desktop and 375×812 mobile;
  - stopped the dev server afterwards.
- Wrote:
  - `PROJECT_CONTEXT.md`
  - `TASK_PROMPT.md`
  - `PROGRESS.md`
  - `docs/audits/MASTER_ENGINEERING_AUDIT.md` (30 findings, ranked)
  - `docs/design/PRODUCT_DESIGN_SPEC.md`
  - `docs/architecture/TARGET_ARCHITECTURE.md`
  - `docs/quality/ACCEPTANCE_CRITERIA.md`

### Verification actually run (`origin/main` @ `03d652a`)

| Command | Result |
|---|---|
| `ruff check backend` | All checks passed (exit 0) |
| `pytest backend/tests` | **291 passed, 201 skipped**, exit 0. Skipped: DB-backed suites (no local PostGIS) and 1 Windows symlink test. |
| `npm ci` | exit 0 |
| `npm run typecheck` | exit 0 |
| `npm test` | 2 tests, 2 pass |
| `npm run build` | exit 0; `charts` chunk 558.7 kB (158.3 kB gzip) |

**Not run:**
- DB-backed tests (RLS and grants, terminology, ML DB tests).
- Playwright E2E.
- Accessibility tooling (axe).
- Load tests.

### Not done (by rule)

- No commits, pushes, branch switches, stashes or resets. The 27 modified and 15 untracked local files are untouched.
- No Vercel, Render or Supabase changes; no migrations; no deploys.
- No application code changed. Work items W-1 to W-10 are specified but not implemented.

### Waiting on the operator

| Decision | Detail | Effect |
|---|---|---|
| **D-1** | Unset `VITE_API_BASE` in Vercel and redeploy | Restores production; verify with AC-0 |
| **D-2** | Pause Render auto-deploy | Until the Phase 2B plan is revised |
| ~~D-3~~ | **Done 2026-12-09 (approved by user).** See "Sync" below | — |
| **D-4 to D-8** | See audit §7 | — |

### Sync (D-3, approved by user)

- `wip/local-antigravity-2026-12-09` @ `63a5eae` (local only, not pushed) holds every previously uncommitted change: 42 files, +2,438/−60. It is unreviewed and is not meant to be merged as-is.
- `main` was fast-forwarded to `origin/main` @ `03d652a`. The working tree is clean apart from the 7 audit deliverables, which are still untracked.
- Migrations 0001–0004 were re-checked out because they still had CRLF endings from before the `eol=lf` rule. All six are now LF, and the SHA-256 prefixes are `5ab5d7e1`, `7439d05f`, `a3a2ac6c`, `7b2422c2` (matching the production checksums), `6cf8b317` and `9baaadef`.
- Other branches are unchanged.

### Housekeeping

The audit used a temporary detached worktree of `03d652a` outside the repository. It is local only, and the owner can remove it with `git worktree remove`.

## 2026-12-09: W-1 to W-4 (branch `feat/audit-w1-w4`, cut from `main` @ `03d652a`; not committed)

| Item | Change | Files |
|---|---|---|
| W-1 (F-01) | A production build now **fails** when `VITE_API_BASE` points at another origin. The Phase 9 deployment note is corrected. | `frontend/src/apiBase.ts`, `frontend/vite.config.ts`, `PHASE_9_VERCEL_DEPLOYMENT_REPORT.md` |
| W-2 (F-02/F-18) | `/api/health` and `/api/health/detail` report `build.git_sha` (from `GIT_SHA`, falling back to `RENDER_GIT_COMMIT`; non-hex values become `"unknown"`). The detail endpoint also reports `expected_schema_version` to signed-in users. The Dockerfile has `ARG GIT_SHA`. The UI footer and System page show `web <sha> · api <sha>`, warn when the two differ, and the hardcoded "V8.0 COMMAND CENTRE" is gone. | `backend/app/buildinfo.py`, `backend/app/main.py`, `backend/Dockerfile`, `frontend/src/App.tsx`, `frontend/src/pages/System.tsx`, `frontend/src/types.ts`, `frontend/src/vite-env.d.ts` |
| W-3 (F-05) | Error mapping: connection failures → 503 `DB_UNAVAILABLE`; `IntegrityError` → 409 `CONFLICT`; `InsufficientPrivilege` (RLS) → 403 `FORBIDDEN`; any other DB error → 500 `INTERNAL_ERROR` with a reference id. New `NotReadyError` → 503 `NOT_READY`; any other `RuntimeError` → 500. The three request-path "not ready" raises now use `NotReadyError`. The UI has copy for `CONFLICT` and `INTERNAL_ERROR`. | `backend/app/errors.py`, `backend/app/main.py`, `backend/app/repository.py`, `backend/app/routers/forecast.py`, `frontend/src/components/ui.tsx` |
| W-4 (F-04, F-15) | RESET INVENTORY opens a typed-confirmation dialog: type `RESET`; Escape, Cancel or the backdrop close it with no request; it states the consequence. The vehicle-availability slider now runs 50–100 and moving right increases availability. | `frontend/src/components/ui.tsx` (`ConfirmDialog`), `frontend/src/pages/Inventory.tsx`, `frontend/src/simulationControls.ts`, `frontend/src/pages/Simulation.tsx` |
| Withdrawn | **F-06** is already fixed in `origin/main`; production is stale. **F-13** was measured at 60–140 ms, once per process, cached. Audit and acceptance criteria are updated with the corrections. | `docs/audits/…`, `docs/quality/…` |
| Tests | New: `backend/tests/test_error_model_and_build.py` (17 DB-free tests) and `frontend/tests/guards.test.mjs` (4 tests). Updated: `test_api_hardening.py` (NOT_READY now raises `NotReadyError`; new plain-`RuntimeError` → 500 test, which needs a DB). E2E updated for the dialog (plus a cancel/exact-phrase check) and for the slider positions (`sv` 40 → 60). | |

**Verification actually run on the branch:**

| Command | Result |
|---|---|
| `ruff check backend` | All checks passed |
| `pytest backend/tests` | **308 passed, 202 skipped**, exit 0 (was 291/201). Skips are DB-backed, including the 2 changed tests in `test_api_hardening.py`. |
| `npm run typecheck` | exit 0 |
| `npm test` | 6/6 pass |
| `npm run build` | exit 0; the bundle contains no `onrender.com` |
| `VITE_API_BASE=https://…onrender.com vite build` | **fails** with the guard message (exit 1), as intended |
| Browser check (dev server, `/api` proxied to production, GETs only) | Footer shows `web dev · api unknown`, which is correct: production predates W-2. Slider runs 50–100, starts at 100%, and right-hand positions read 60% and 90%. |

**Not verified:**
- The reset dialog was not rendered in a browser: it needs an admin session, and production has no users.
- E2E and DB tests were not run (no local PostGIS stack).
- Render does not yet pass `GIT_SHA` as a build argument. The `RENDER_GIT_COMMIT` runtime fallback is assumed from Render's documented environment **(hypothesis)**.

### Next

W-9 (polling) and W-10 (CI parity). Then W-5 to W-8. The operator still needs to do D-1 and D-2.


---

## 2026-12-09: PR #8 Rebase onto `main` (`8eceef9`) & Integration Verification

- Rebased PR `#8` (`feat/audit-w1-w4`) onto `origin/main` (`8eceef9f29e00a66535c4be50854d7b716b71bc9`, post-PR `#9`) in an isolated worktree without modifying the main checkout's local WIP or existing branches.
- Resolved `frontend/package.json` test-script conflict cleanly, preserving all three frontend unit suites (`helpers.test.mjs`, `guards.test.mjs`, `polling.test.mjs`), and eliminated a Node 22 parallel test runner write race on `node_modules/.cache/unit-tests/package.json` (`fc1b553`).
- Kept CSP (`connect-src 'self'`) and the W-1 production build guard intact (`VITE_API_BASE=https://evil.example.com npm run build` exits `1` locally with `[build guard]`).
- **PR `#8` GitHub Actions CI (`fc1b553`, runs `48268904180` / `48268915568`):**
  - `Backend Code Quality` (`ruff check backend`): `All checks passed!`
  - `Frontend Typecheck`: `tsc -b --noEmit` + `npm test` (`13 passed, 0 failed, 0 skipped`)
  - `Frontend Production Build`: `npm run build` + `npm audit` (`0 vulnerabilities`) + `audit_terminology.py --dist` (`0 match(es) in 111 files scanned`)
  - `Backend & ML Integration Tests (PostGIS)`: ML `14 passed in 1.41s`; Backend live PostGIS `510 passed, 1 warning in 52.54s`
  - `Security E2E (Least-Privilege Stack & Evaluator Mode)`: `54 collected | 52 passed | 0 failed | 2 skipped` (`local_stack.sh` with `plsd_owner`/`plsd_app`, `0006`, `AUTO_MIGRATE=0`; 2 skips: browser last-admin lock check covered by pytest, `AXE_JS` unset)
- **Vercel Preview (`dpl_FwR9KRNjEaCNMAUTVizM6ZXoQyWX`):** Failed as expected on the W-1 `[build guard]` because `VITE_API_BASE` is still configured in the Vercel project environment (pending operator action **D-1**).
- PR `#8` left **`OPEN`** and unmerged.

---

## 2026-12-09: W-5 Snapshot & Engine Result Cache (`feat/audit-w5-snapshot-cache`)

### Implemented Changes
- Added `backend/app/services/snapshot_cache.py`:
  - Process-local, lock-guarded, single-flight `SnapshotCache` storing `(Snapshot, engine.Result)` keyed by a single-round-trip DB version token (`max(iot_events.id)`, `count(iot_events)`, `max(inventory.updated_at)`, `max(forecasts.generated_at)`) and exact scenario `Params`.
  - Coalesces concurrent cold cache fills via `_InFlight` events (never caches exceptions), fences concurrent fills with `_generation` to block stale write-backs across mid-flight invalidations, and enforces bounded TTL (`DEFAULT_TTL_S = 30.0`) and LRU eviction (`DEFAULT_MAX_ENTRIES = 64`).
- Wired `Ctx` (`backend/app/routers/common.py`), `/api/dashboard` baseline fallback (`backend/app/routers/decision.py`), `/api/iot/simulate` snapshot read (`backend/app/routers/iot.py`), and `/api/simulation/run` snapshot read (`backend/app/routers/simulation.py`) through `snapshot_cache`.
- Added explicit `snapshot_cache.invalidate()` after commit on `POST /api/iot/update`, `POST /api/iot/simulate`, `POST /api/iot/reset`, `POST /api/forecast/recompute`, and commit-mode repository mutators (`ensure_forecasts`, `persist_baseline`, `apply_iot_event`, `reset_inventory`).
- Cleared warm cache explicitly before monkeypatched fault-injection tests in `backend/tests/test_api_hardening.py`.
- Added `backend/tests/test_snapshot_cache.py` covering 10-thread single-flight coalescing, error non-caching/waiter recovery, mid-flight invalidation fencing, bounded TTL/LRU eviction, consecutive GET deduplication, every mutation endpoint invalidation, byte-identical golden JSON across 9 endpoints/scenario parameters, and live PostGIS 10-request latency comparison.

### Verification & Measured Performance

| Check | Scope / Environment | Result |
|---|---|---|
| `ruff check backend` | Local + CI (`48270746229`) | `All checks passed!` |
| `pytest backend/tests/test_snapshot_cache.py -v` | Local Windows (no DB) | `4 passed, 4 skipped` (unit concurrency/TTL/LRU passed; DB tests skipped) |
| `pytest backend/tests` (local) | Local Windows (`ee6e23e`, no DB) | `312 passed, 206 skipped` (DB-backed suites skipped) |
| `pytest ml/tests/test_pipeline.py` | Local + CI (`48270746229`) | `14 passed` |
| `REQUIRE_DB=1 pytest backend/tests -v` | CI Python 3.12 + PostGIS 17-3.5 (`48270746229`) | **`518 passed, 1 warning`** (`0 failed, 0 skipped`; all `8/8` `test_snapshot_cache.py` pass) |
| Frontend `typecheck` + `npm test` + `npm run build` + `audit_terminology --dist` | Local + CI (`48270746229`) | `tsc -b --noEmit` exit `0`, **`13 passed, 0 failed, 0 skipped`**, `0` audit vulns, `0 match(es) in 112 files scanned` |
| `Security E2E` (`e2e_v6_security_workflows.py`) | CI `48270746229` (`plsd_owner`/`plsd_app`, `0006`, `AUTO_MIGRATE=0`) | **`54 collected \| 52 passed \| 0 failed \| 2 skipped`** |
| **Perf (in-memory, 50 calls)** | Local Windows (`SnapshotCache` `ttl=0` vs `ttl=30`) | `uncached=264.28ms` vs `cached=0.09ms` (`2844.8x`) |
| **Perf (HTTP + Live PostGIS, 10 requests)** | CI (`48270746229`, `/dashboard`, `/priority`, `/allocation`, `/alerts`, `/inventory` x2) | `uncached=176.2ms` vs `cached=79.3ms` (see post-review note below) |

**Not verified / held:**
- Live DB suites (`REQUIRE_DB=1`) and standalone Playwright regression scripts (`e2e_playwright.py`, `e2e_ui_enhancements.py`, `e2e_v4_polish.py`) could not run locally on Windows because no local PostgreSQL credentials / Docker daemon are running (`Backend & ML Integration Tests (PostGIS)` and `Security E2E` verified the full PostGIS suite and `e2e_v6_security_workflows.py` in GitHub Actions CI).
- Production Supabase, Render, Vercel, and `0005`/`0006` migrations remain untouched.

### W-5 post-review fixes (independent review of `17483d2`)

- **W5-1 (stale read after a committed write):** `invalidate()` now detaches in-flight fills, so a request that starts after a write never joins a fill that began before it; leaders release only their own in-flight entry. The version token adds `count(iot_events)`, because sequence ids are not commit-ordered and two IoT writes committing out of id order could leave `max(id)` and `max(updated_at)` unchanged.
- **W5-3:** `POST /api/simulation/run` no longer flushes the cache (it writes only `simulation_runs`, which the snapshot never reads).
- **W5-5 (tests):**
  - The mutation test now uses a frozen version token, so it proves each write path calls `invalidate()`.
  - New tests cover join-after-invalidate, a late detached leader, true LRU order (results and snapshots) and an out-of-order IoT commit on PostGIS.
  - Concurrency tests wait on cache counters instead of `sleep`.
  - An autouse fixture empties the process-wide cache around every test.
  - The PostGIS timing is now informational: warm-up for both sides, alternating order, median of 6 passes, no timing assertion. The earlier "2.2x" figure was a single uncached-first sample.
- **W5-6:** removed a local machine path from this file.
- **Local verification (Windows, no DB):**
  - Snapshot cache unit tests: 7 passed, 0 flaky in 25 repeated runs.
  - The two new concurrency tests fail on `17483d2` and pass with the fix.
  - `pytest backend/tests`: 522 collected, 0 failed, 207 skipped (DB suites).
  - `ruff check backend`: passed.
- The DB-backed tests, including the new out-of-order commit test, run only in CI.

---

## 2026-12-09: W-6 / W-7 / W-8 Predictive Logistics Frontend Redesign (`feat/ui-ux-w6-w8`)

### Implemented Changes
- **Backend additive summary endpoint (W-8 consolidation):**
  - Updated `backend/app/routers/decision.py` to extract `_kpis_dict` and add `GET /api/dashboard/summary` powered by the W-5 cached snapshot (`Ctx = Depends()`), returning `kpis`, `scenario`, `scenario_active`, `freshness` (`history_through`, `last_inventory_event_at`, `forecasts_generated_at`, `models`), `model`, top ranked `decisions` (`limit=7` default, joined priority + allocation legs + route risk/ETA + insight reason + components), `locations`, `routes`, `inventory_matrix`, `vehicles`, `transport`, and `recent_events`.
  - Updated `backend/tests/test_terminology.py` and `backend/tests/test_snapshot_cache.py` to include `/api/dashboard/summary`.
- **W-6 Real History API Routing:**
  - Added `frontend/src/router.ts` (`parseRoute`, `buildPath`, `encodeScenarioParam`, `decodeScenarioParam`, `sameScenario`) covering `/dashboard` (`/` normalized via `replaceState`), `/map?loc=&route=`, `/forecast?loc=&sup=&h=`, `/inventory?loc=&status=`, `/simulation?preview=&scenario=`, `/models`, `/system`, `/admin/users`, and fallback `NotFound` (`frontend/src/pages/NotFound.tsx`).
  - Updated `frontend/src/state.tsx` to sync browser Back/Forward (`popstate`), persist `scenario` query state across view transitions, sync `document.title`, and share header freshness/critical metadata with the shell without duplicate network calls.
  - Updated `frontend/src/api.ts` with a bounded (`MAX_CACHE_ENTRIES = 40`) in-memory response cache invalidated on mutations (`post`/`patch`) and slow-wakeup feedback (`waking` after 3,000 ms).
  - Added `frontend/tests/router.test.mjs` and `frontend/tests/mapViewport.test.mjs`, and updated `frontend/package.json` `test` script (`20` unit tests passing across `5` files).
- **W-7 Operational Design System & Standardized Components:**
  - Updated `frontend/tailwind.config.js`, `frontend/src/index.css`, `frontend/src/theme.tsx`, and `frontend/src/format.ts` for accessible Dark + Light palettes, 6-step font scale (`12px` minimum inside main/tables/charts), `4px` borders, `prefers-reduced-motion: reduce`, UTC date/time formatting (`utcStamp`, `utcDate`, `forecastAgeDays`), `en-IN` numbers (`fx`), and status glyphs (`C`/`W`/`O`).
  - Replaced legacy `.bento-card*`, sub-12px classes, and `animate-pulse`/`animate-ping` animations across `frontend/src/components/` (`ui.tsx`, `Charts.tsx`, `DecisionCard.tsx`, `FreshnessStamp.tsx`, `LogisticsMap.tsx`, `CommandBriefing.tsx`, `DecisionFlow.tsx`, `IotFlow.tsx`, `ModelRoles.tsx`, `Panels.tsx`, `RecommendedResponse.tsx`, `RouteSelection.tsx`, `WhyRecommendation.tsx`) and `frontend/src/pages/`.
  - Upgraded interactive `LogisticsMap` with `C`/`W`/`O` circle markers, explicit route selection emphasis (`4px` `pal.info` vs `2px` dashed alternatives), off-by-default terrain overlay toggle (`Layers`), `Reset view` control, and `"Fictional positions · illustrative scenario"` watermark.
- **W-8 Dashboard & Responsive Subpage Overhaul:**
  - Rewrote `frontend/src/pages/Dashboard.tsx` around `GET /api/dashboard/summary` (reducing initial `/dashboard` load to **3 API calls**: `/api/health`, `/api/auth/session`, `/api/dashboard/summary`), presenting 4 header `Metric` cards and 5 structured sections (`A. Decisions needed` with expandable `Why` and `Map →`/`Forecast →` links, `B. Situation map`, `C. Risk by location × supply` compact heat table + mobile cards, `D. Transport capacity`, `E. Recent inventory events`).
  - Upgraded `frontend/src/App.tsx` with a collapsible desktop left rail (`220px` <-> `56px` persisted in `localStorage`), tablet icon rail (`56px`), mobile bottom navigation bar (`Dashboard`, `Map`, `Inventory`, `More` with `48px` touch targets), condensed `<56px` header status bar, `ToastProvider`, and global keyboard shortcuts (`/` search focus, `g d/m/f/i/s` navigation, `Escape` clear).
  - Updated `Gis.tsx`, `Forecast.tsx`, `Inventory.tsx`, `Simulation.tsx`, `Models.tsx` (now renders `DecisionFlow`), `System.tsx`, `Users.tsx`, `Login.tsx`, and aligned `tests/e2e/e2e_v6_security_workflows.py` selectors and W-6 routing assertions.

### Local Verification Results
| Check | Scope / Environment | Result |
|---|---|---|
| `npm run typecheck` (`tsc -b --noEmit`) | `frontend/` | Exit `0` |
| `npm test` | `frontend/tests/` (`guards`, `helpers`, `polling`, `router`, `mapViewport`) | **`20 passed, 0 failed`** |
| `npm run build` | `frontend/` (`vite build`) | Exit `0` (`dist/` built) |
| `VITE_API_BASE=https://evil.example.com npm run build` | Build guard check | Exited `1` with `[build guard]` error (intended) |
| Legacy token / sub-12px scan | `frontend/src/` | `0` `.bento-card` / sub-12px hits |
| `ruff check backend` | `backend/` | `All checks passed!` |
| `pytest ml/tests/test_pipeline.py` | Local Windows | `14 passed` |
| `pytest backend/tests` (local, no DB) | Local Windows (`-q --tb=no -rN`) | `312 passed, 207 skipped` (DB suites skipped locally) |
| `python scripts/audit_terminology.py --dist` | Source + built `dist/` | `0 match(es) in 116 files scanned` |
| Headless Edge Chromium (`vite preview` + schema-conformant fixture API intercepts) | `1440×900` (Dark + Light, `reduced_motion='reduce'`), `1280×800`, `768×1024`, `375×812` | `/` -> `/dashboard`, `initial_api_requests = 3`, `sub12Count = 0`, `overflow = false` across all 4 viewports, Back/Forward & `/unknown-w6-path` verified, mobile KPI `topY = 106px`, bottom tab `minTouch = 48px` |
