# Master Engineering Audit: Predictive Logistics Decision Support

**Date:** 2026-12-09
**Code audited:** `origin/main` @ `03d652a`, inspected in a detached worktree.
**Production probed:** read-only GETs only.
**Companion documents:**
- [`PRODUCT_DESIGN_SPEC.md`](../design/PRODUCT_DESIGN_SPEC.md)
- [`TARGET_ARCHITECTURE.md`](../architecture/TARGET_ARCHITECTURE.md)
- [`ACCEPTANCE_CRITERIA.md`](../quality/ACCEPTANCE_CRITERIA.md)
- [`/PROJECT_CONTEXT.md`](../../PROJECT_CONTEXT.md)

## 0. How to read this

Every finding carries four ratings:

| Rating | Scale |
|---|---|
| **Severity** | **P0** service down or data/security breach today · **P1** a likely incident, or a defect that blocks credible use · **P2** real defect or debt, contained · **P3** polish |
| **Impact** | Who and what is affected |
| **Effort** | **XS** under 30 min · **S** under 2 h · **M** about half a day · **L** one day or more |
| **Dependency** | What must happen first |

Every finding is also classified by how well it is established:

- **V (verified):** reproduced or read directly. The evidence is cited by file and line on `origin/main`, or by a live probe.
- **H (hypothesis):** strongly indicated but not proven. Each one comes with the step that would confirm it.
- **D (operator decision):** the change touches production, credentials, deploys, product scope or local work, so it cannot be made without the owner's approval.

A finding can be both V and D: the defect is proven, but the fix needs approval.

## 1. Executive summary

1. **Production is down for every user (F-01, P0, V+D).** The Vercel frontend was built with `VITE_API_BASE` pointing at the Render origin. The Wave 2 CSP (`connect-src 'self'`) blocks every cross-origin fetch, so the UI shows "SERVICE UNREACHABLE". The backend itself is healthy: the same API answers 200 through the Vercel `/api` rewrite. The fix is a Vercel environment change plus a redeploy, which needs the operator. A code guard can stop this happening again (W-1).
2. **Frontend, backend and database are at three different versions (F-02, P1, H+D).** The frontend bundle is Wave 3. Production reports schema `0004`, which means Render is almost certainly serving pre-Phase-2A code. Merged security work (RLS context, migrations 0005/0006) is not live, and the Phase 2B rollout plan was rejected in independent review.
3. **The local checkout cannot be safely updated (F-03, P1, V+D).** It is 12 commits behind, and 18 of its dirty files were also changed upstream.
4. **The code base itself is in reasonable health.** Lint is clean, 291 backend tests pass (201 DB tests were skipped locally), and typecheck, unit tests and build all pass. Auth is sound: HttpOnly SameSite=Strict cookie, HMAC CSRF token, and role checks on mutations.
5. **The product experience is the main gap.** The dashboard runs about 10 viewports deep with 19 sections that mostly restate "what is critical". It uses 13 font sizes down to 9 px, has no URL routing, and makes 14 distinct API calls, each of which recomputes the whole engine. Labels contradict themselves ("AI … NOT ML / LLM"). The brief asks for a command-and-control tool; the current UI reads as a demo deck.

## 2. Verification performed

Commands run against `origin/main` in the worktree:

| Check | Result |
|---|---|
| `ruff check backend` | **pass** (exit 0) |
| `pytest backend/tests` | **291 passed, 201 skipped** (exit 0). Skips: no local PostGIS, plus 1 Windows symlink test. |
| `npm ci`, then `npm run typecheck` | **pass** |
| `npm test` (node:test) | **2/2 pass** |
| `npm run build` | **pass**. Chunks: `charts` 558.7 kB (158.3 kB gzip), `map` 155.4 kB, entry 35.9 kB. |
| Live `GET /api/health/ready` and `/api/health/detail` via Vercel | 200, DB connected, schema `0004`, uptime 81 s (cold start) |
| Live UI, desktop and 375×812 mobile | "SERVICE UNREACHABLE" plus CSP console errors |
| Local Vite dev server with `origin/main` code and `/api` proxied to production | Rendered fully. Used for every UX measurement. |

**Not run:**
- DB-backed tests, including the RLS and grant suites.
- Playwright E2E.
- Load tests.
- Screen-reader testing.

Nothing was written to production.

## 3. Ranked findings

The table is ordered by severity, then by unblock value (how much other work a fix enables).

| ID | Title | Sev | Class | Impact | Effort | Depends on |
|---|---|---|---|---|---|---|
| F-01 | CSP blocks the build-time cross-origin API base, so production is unusable | **P0** | V + D | All users | XS (env) + S (guard) | Operator: Vercel env and redeploy |
| F-02 | Render runs pre-Phase-2A code; schema 0004; three-way version skew | **P1** | H + D | Security posture, API contract | M | F-01; Phase 2B re-plan |
| F-03 | Local checkout is 12 behind with 18 overlapping dirty files | **P1** | V + D | Developer: risk of losing work | S | Operator decision |
| F-04 | Admin "RESET INVENTORY" runs with no confirmation | **P1** | V | Data loss in one click | XS | — |
| F-05 | Exception handlers map every `DBAPIError`/`RuntimeError` to 503 | **P1** | V | Bugs and constraint violations look like outages; clients retry | S | — |
| F-06 | ~~Anonymous `/api/health/detail` exposes internals~~ **Already fixed in `origin/main`; production runs older code** (corrected 2026-12-09) | P3 | V | Reconnaissance (production only, until redeployed) | — | F-02 |
| F-07 | 14 endpoints per dashboard load, each a full snapshot and engine compute | P2 | V | Latency (slowest 1.7 s), DB load, cold-start pain | M | — |
| F-08 | No URL routing: no deep links, no back button, refresh loses context | P2 | V | Operators cannot share or bookmark a view | M | — |
| F-09 | Dashboard is 19 sections and about 10 viewports deep, and repeats itself | P2 | V | Time-to-decision | M | Design spec §4 |
| F-10 | 13 font sizes, smallest 9 px, heavy uppercase monospace | P2 | V | Readability, WCAG 1.4.4 risk | S | Design tokens |
| F-11 | Basemap shows real Indian geography under fictional site names | P2 | V + D | Could mislead in a defence context | S | Product decision |
| F-12 | Self-contradicting labels: "AI LOGISTICS INSIGHT · RULE-BASED (NOT ML / LLM)" | P2 | V | Credibility | XS | — |
| F-13 | Anonymous GET `/api/forecast/challenger` trains a RandomForest on first call. **Measured at 60–140 ms, once per process, single-flight and cached: no change needed** (corrected 2026-12-09) | P3 | V | Negligible | — | — |
| F-14 | Mobile: about 416 px of navigation before any content; 15 viewports deep | P2 | V | Unusable on phone | M | F-08 |
| F-15 | Simulation "Vehicle availability" slider moves the opposite way to its readout | P2 | V | Operator error in a what-if | XS | — |
| F-16 | Decorative `animate-ping`/`pulse` ignores `prefers-reduced-motion` | P3 | V | Accessibility (WCAG 2.3.3) | XS | — |
| F-17 | Header polls `/api/health` every 10 s, even in hidden tabs | P3 | V | Keeps the free tier awake; wasted requests | XS | — |
| F-18 | Build or version not visible: footer hardcodes "V8.0 COMMAND CENTRE"; health has no SHA | P2 | V | F-02 could not be proven | S | — |
| F-19 | Recharts chunk is 558.7 kB (158 kB gzip), on the dashboard's critical path | P3 | V | First load on slow links | M | F-09 |
| F-20 | CI runs PG16 and Python 3.11; production is PG17 and Python 3.12 | P2 | V | Version-specific bugs escape CI | S | — |
| F-21 | Two `vercel.json` files (repo root and `frontend/`) | P3 | V | Header and rewrite drift | XS | Operator: which root Vercel builds |
| F-22 | Gradient "bento" cards and hover glow conflict with the C2 visual brief | P3 | V | Look and feel | S | Design tokens |
| F-23 | Status colours hardcoded as hex, bypassing theme tokens | P3 | V | Light-theme contrast unverified | XS | — |
| F-24 | Mixed locale and time zones: en-IN numbers, browser-locale dates, UTC sim clock | P3 | V | Ambiguous timestamps | S | — |
| F-25 | Free-tier cold start (about 12 s bootstrap plus spin-up) | P2 | V + D | First visitor waits or sees an error | — | Operator: plan or tier |
| F-26 | Public OSM tile server is used by default | P3 | V + D | Tile policy and availability | S | Operator: tile provider |
| F-27 | Production `users` table is empty, so nobody can sign in | P2 | V + D | Operator features unusable | S | F-02 rollout |
| F-28 | Forecasts are 46 days old; staleness is not shown where decisions are made | P2 | V | Stale recommendations look current | S | — |
| F-29 | In-memory rate limiter and process state on a single instance | P3 | V | Cannot scale out; limits reset on restart | L | Future |
| F-30 | `consumption_series_ix` duplicates the UNIQUE index | P3 | V | Write overhead (minor) | XS | Migration process |

## 4. Finding details

### F-01: Production frontend cannot reach the API (P0)

**Evidence (V):**
- The live bundle `assets/index-jsohX7m3.js` contains `"https://predictive-logistics-sih-26251.onrender.com"` as the API base.
- Live response header: `content-security-policy: … connect-src 'self' …`. This comes from `vercel.json` (added in Wave 2, `cd805d3`).
- Browser console: `Connecting to 'https://predictive-logistics-sih-26251.onrender.com/api/health' violates … "connect-src 'self'"`, repeated for every request.
- Same-origin `GET /api/health/ready` through the Vercel rewrite returns 200 `{"database":true,"startup_complete":true}`.

**Cause:**
- `frontend/src/api.ts:4`: `const BASE = import.meta.env.VITE_API_BASE ?? ''`.
- `PHASE_9_VERCEL_DEPLOYMENT_REPORT.md:82` presents setting `VITE_API_BASE` as an option. With the CSP and the `SameSite=Strict` session cookie, that option is unsafe: even with the CSP widened, a cross-origin call would not carry the session cookie.

**Fix:**
- **D:** remove `VITE_API_BASE` from the Vercel project's environment for every target, then redeploy. **Do not widen the CSP.**
- **Code (W-1):** in production builds, fail the build (or ignore the value with a warning) when `VITE_API_BASE` is absolute and not same-origin. Correct the Phase 9 deployment note.

### F-02: Version skew across tiers (P1)

**Evidence:**
- **V:** `/api/health/detail` reports `"schema_version":"0004"`.
- **V:** `origin/main` contains migrations 0005 and 0006.
- **V:** `bootstrap.initialise()` either migrates (`AUTO_MIGRATE=1`) or calls `verify_schema()`, which raises when the database is behind (`backend/app/migrate.py:168-174`).

**Inference (H):** a ready process at schema 0004 can only be running code whose newest migration is 0004, which is pre-`17b30a4`. Waves 1–3 and 0006 are merged but not deployed.

**To confirm:** read the deployed commit in the Render dashboard (operator), or deploy W-2 so `/api/health` reports `build.git_sha`.

**Additional evidence (2026-12-09):** production's `/api/health/detail` returned `schema_version` and operational timestamps to an anonymous caller. `origin/main` returns `schema_version: null` and empty counters to anonymous callers, so production is not running `origin/main`.

**Consequences:**
- The Wave 3 frontend's error and timeout handling runs against an older API.
- The RLS context and least-privilege roles are not active in production.
- The next Render auto-deploy will run 0005 and 0006 through `AUTO_MIGRATE` (default on) under the conditions the Phase 2B review rejected: B-1 sequencing, B-2 CRLF checksums, B-3 gate misfire.

**D:** freeze Render auto-deploy until the Phase 2B plan is revised (see the Phase 2B independent review, kept outside this repository).

### F-03: Local work at risk (P1)

**Evidence (V):** `git status` shows 27 modified and 15 untracked files on `main` @ `7ae8532`. `origin/main` is 12 commits ahead and changed 18 of the same paths (`auth.py`, `config.py`, `migrate.py`, `repository.py`, `routers/{gis,iot,simulation}.py`, `services/{engine,forecasting,routing}.py`, `ui.tsx`, `tests/e2e/common.py`, `.gitattributes` and test files). A `git pull` will conflict, and `git stash`/`git reset` would put the work at risk.

**D:** the recommended route is entirely non-destructive:

```powershell
git branch wip/local-antigravity-2026-12-09
git switch wip/local-antigravity-2026-12-09
git add -A; git commit -m "WIP: local Antigravity/Phase2A edits (unreviewed)"
git switch main; git merge --ff-only origin/main
```

After that, cherry-pick or port any local change that is still wanted, one at a time. **None of this has been executed.**

### F-04: Reset without confirmation (P1)

**Evidence (V):** `frontend/src/pages/Inventory.tsx:139` sends `<Btn … onClick={() => run(async () => { await post('/api/iot/reset') …})}>RESET INVENTORY</Btn>` with no confirmation step.

**Fix:** a typed-confirmation dialog ("type RESET"), a statement of the consequence ("restores scenario stock for 80 items; IoT events are deleted"), and an audit reason field. The server side is unchanged (it is already admin-only and audited).

### F-05: Over-broad 503 mapping (P1)

**Evidence (V):**
- `backend/app/main.py:131` maps `@app.exception_handler(DBAPIError)` → 503 `DB_UNAVAILABLE`. This covers `IntegrityError`, `DataError`, `ProgrammingError`, and `InsufficientPrivilege` raised by RLS denials.
- `main.py:138` maps `@app.exception_handler(RuntimeError)` → 503 `NOT_READY`, which covers every `RuntimeError` subclass, including `RecursionError` and `NotImplementedError`.

**Impact:**
- RLS policy denials (once 0006 is live) and constraint violations show up as "database unavailable".
- Retries hammer a database that is actually healthy.
- On-call debugging is misdirected.

**Fix:**
- Map only `OperationalError`/`InterfaceError` (connection class) to 503.
- `IntegrityError` → 409 `CONFLICT`.
- `InsufficientPrivilege` → 403 `FORBIDDEN`, logged at ERROR with the request id.
- Other `DBAPIError` → 500 `INTERNAL`.
- Raise a dedicated `NotReadyError(RuntimeError)` from bootstrap and map only that to 503.

### F-06: Health detail disclosure (P2 → P3, corrected after implementation review)

**Correction (2026-12-09):** on `origin/main`, `health_detail` (`main.py`) already returns a reduced view to anonymous callers: no counters, no start-up errors, no schema version, and no artefact digests. The live response that exposed `schema_version` and counters anonymously came from the **older code deployed on Render**, which is further evidence for F-02. No code change is needed; the exposure ends when current code is deployed. The original text follows.


**Evidence (V):** an anonymous GET of `/api/health/detail` returns:
- environment
- the model fallback reason, including holdout metrics
- process start and bootstrap timestamps
- error counters
- schema version

**Fix:** keep `/api/health` and `/api/health/ready` public. Put `detail` behind `require_role('admin')`, or behind a bearer token for monitoring. The System page already runs signed-in for admins, but it needs a degraded view for anonymous users.

### F-07: Request fan-out and recomputation (P2)

**Evidence (V):**
- Dashboard load issued requests to **14 distinct endpoints**: `/health`, `/dashboard`, `/ml/models`, `/auth/session`, `/priority/weights`, `/locations`, `/routes`, `/alerts`, `/inventory`, `/insights`, `/vehicles`, `/priority`, `/allocation` and `/iot/feed`.
- 31 requests in total under the dev server. React StrictMode double-invokes effects in dev, so production should be about half.
- Slowest timings were `/iot/feed` 1.7 s, `/allocation` 1.4 s and `/priority` 1.3 s.
- `routers/common.py:21` (`Ctx`) runs `repository.load_snapshot` (about 7 queries) plus `engine.compute` **per request**.

**Fix (no API break):**
1. Add a process-local memo for `(snapshot, computed)` keyed by a cheap data version (`max(iot_events.id)`, `inventory` update stamp, `forecasts.generated_at`, scenario params) with a short TTL. Invalidate it on every mutation.
2. Add `GET /api/dashboard/summary`, returning exactly what the redesigned dashboard needs in one round trip.

Keep the existing endpoints.

### F-08: No routing (P2)

**Evidence (V):** `frontend/src/state.tsx:19`: `const [tab, setTab] = useState<Tab>('dash')`. A selected location or supply is likewise only held in context.

**Fix:**
- Add `react-router` (or a 60-line hash router) with `/dashboard`, `/forecast?loc=&sup=`, `/map?loc=&route=`, `/inventory?loc=&status=`, `/simulation`, `/models`, `/system` and `/admin/users`.
- Reflect selections in the query string.
- Vercel already has an SPA fallback rewrite (confirm before relying on it, H).

### F-09: Dashboard overload (P2)

**Evidence (V):**
- At an 800×768 viewport the page is 7,510 px tall with 19 `section` elements.
- Sections include DecisionFlow, CommandBriefing, the "Top 3 Recommended Actions" panel, 7 KPIs, map plus alerts, shortages, insight, forecast plus transport, dispatch insights, priority queue, allocation, IoT feed, why-at-risk, system status, coverage and pipeline.
- "Critical locations", "Top recommended actions", "Priority queue", "Allocation" and "Dispatch insights" present the same underlying ranking five times.

**Fix:** see the design spec, §4: one decision surface above the fold and everything else one click away.

### F-10: Type scale (P2)

**Evidence (V):** computed font sizes in `main` were 9, 10, 10.4, 11, 11.5, 12, 12.5, 13, 15, 18, 22, 24 and 40 px. Many labels are 9–10 px monospace uppercase with letter-spacing.

**Fix:** a 6-step scale with a 12 px minimum and 14 px body text (spec §3.2).

### F-11: Real geography under fictional names (P2, D)

**Evidence (V):** the GIS screenshot shows "Base_04 · DESTINATION" placed near Jabalpur, with Mandla and Gondia labelled by the OSM basemap.

**Risk:** in a defence-themed demo, fictional bases over real towns can be read as real dispositions.

**D:** either keep real tiles and add a persistent "fictional positions" watermark on the map, or switch to a neutral, unlabelled basemap (for example, a no-labels style) for the scenario.

### F-12: Contradictory labels (P2)

**Evidence (V):** `pages/Dashboard.tsx:87` reads "AI LOGISTICS INSIGHT · RULE-BASED DECISION SUPPORT (NOT ML / LLM)", and `pages/Gis.tsx:55` reads "AI LOGISTICS INSIGHT · RULE-BASED (NOT ML / LLM)".

**Fix:** retitle both to "Assessment (rule-based)". Show the method in a provenance line, not in the title.

### F-13: Anonymous model training (P2 → P3, corrected after measurement)

**Correction (2026-12-09):** `services/challenger.py` trains 20 trees of depth 6 on about 4,100 rows. On this machine `train_and_validate` took 140 ms on the first call and about 60 ms after that. On `origin/main` the result is cached per process behind `_challenger_lock` (single-flight), and only an admin recompute clears it. An anonymous caller can trigger at most one ~0.1 s training per process lifetime, which is not a meaningful cost. Changing the endpoint would break the Models page, E2E tests and `test_auth_api`, so it was **not changed**. The original text follows.


**Evidence (V):** `backend/app/routers/forecast.py:103-104`: `@router.get("/challenger") def challenger(db = Depends(get_db))` has no role dependency. On first call it trains a RandomForest in the request thread (serialized by `_challenger_lock` on `origin/main`).

**Fix:**
- Precompute at bootstrap or on recompute (admin), then serve from cache.
- A GET must never train.
- If the cache is cold, return 202/409 with `{"status":"not_computed"}`.

### F-14: Mobile layout (P2)

**Evidence (V):** at 375×812, `main` starts at y = 416 px (the nav wraps into a block above it), and the document is 12,263 px tall (about 15 viewports). There is no page-level horizontal scroll (`scrollWidth` 375).

**Fix:** use a bottom tab bar with 5 destinations and a "More" sheet, a condensed status strip, and a single-column decision list (spec §8).

### F-15: Inverted slider (P2)

**Evidence (V):** `pages/Simulation.tsx:119`:
- The slider value is `(1 - p.vehicles) * 100`, with a range of 0–50.
- The label shows `p.vehicles * 100 + '%'`.
- Dragging right **lowers** the displayed availability.

**Fix:** use the slider range 50–100 and bind it directly to availability, or rename the control to "Vehicles unavailable" and show `+N%`.

### F-16: Motion (P3)

**Evidence (V):**
- `index.css:96-101`: the reduced-motion block disables only spin, skeleton and transitions.
- `App.tsx:165` uses `animate-ping` on the critical chip.
- Decorative pulses are also used elsewhere.

**Fix:** add `.animate-ping, .animate-pulse { animation: none }` under `prefers-reduced-motion`. Better, drop the ping outright: a critical state is conveyed by colour and text, not animation.

### F-17: Polling (P3)

**Evidence (V):** `App.tsx:82`: `poll(); const i = setInterval(poll, 10000)`, with no `visibilitychange` handling.

**Fix:** pause while hidden and back off to 60 s after 3 consecutive identical results. Poll immediately when the tab becomes visible again.

### F-18: Unknown build (P2)

**Evidence (V):** `App.tsx:185` hardcodes "V8.0 COMMAND CENTRE". `/api/health/detail` reports `api_version 8.0.0` but no commit.

**Fix:**
- Inject `VITE_GIT_SHA` at build time (Vercel exposes `VERCEL_GIT_COMMIT_SHA`).
- Inject `GIT_SHA` into the Docker image (`ARG`).
- Show both in the System page and in the footer as `web 03d652a · api 03d652a`.
- Warn when they differ.

### F-20: CI/production parity (P2)

**Evidence (V):** `.github/workflows/ci.yml:28,78,104,146` use `python-version: "3.11"`, and `:87,127` use `image: postgis/postgis:16-3.4`. Production runs PG 17.11 / PostGIS 3.3.7 and the Docker image is `python:3.12-slim`.

**Fix:** use `python 3.12` and `postgis/postgis:17-3.5`, or a matrix of 16 and 17.

### F-21 to F-30

Each is self-explanatory from the table. Evidence for each:

| ID | Evidence |
|---|---|
| F-21 | `vercel.json` and `frontend/vercel.json` both exist, and both were edited by `cd805d3` |
| F-22 | `index.css:44-53` (`.bento-card`, `.bento-card-accent` with `linear-gradient`) |
| F-23 | `format.ts:7` |
| F-24 | `format.ts:2` uses en-IN; `System.tsx:16` and `Users.tsx:47,70` use `toLocaleString()` |
| F-25 | Live probe: `uptime_seconds 81` and a bootstrap of about 12 s |
| F-26 | `LogisticsMap.tsx:14` |
| F-27 | Prior P0 reviews |
| F-28 | `/api/health/detail`: `forecasts_generated_at 2026-10-24`. Freshness appears only on Forecast (`Forecast.tsx:34`) and System (`System.tsx:74`), not on the Dashboard where actions are recommended. |
| F-29 | `security.py:139` |
| F-30 | `0001_*.sql:77` |

## 5. Areas reviewed and found sound

These were reviewed and need no change today:

- **Authentication:**
  - HttpOnly, `SameSite=Strict`, Secure-in-production cookie (`auth.py:207`).
  - HMAC CSRF token bound to the JWT `jti`, checked on every cookie-authenticated mutation, with rejections audited (`auth.py:122-126`).
  - Bearer tokens skip CSRF, which is correct.
- **Authorization:** mutations are role-gated server side; the UI's `can()` is cosmetic only, which is correct.
- **Schema (0001):** CHECK constraints, foreign keys and GIST indexes on geometry are in place.
- **Migration 0006 design:**
  - NOLOGIN NOBYPASSRLS roles.
  - Actor context read through `current_setting(…, true)` in `app_internal` functions.
  - Per-table, per-command policies.
  - The *rollout* is what remains unsafe (F-02).
- **Frontend resilience (Wave 3):**
  - Request timeout via AbortController.
  - Typed error codes.
  - Route error boundary.
  - Lazy-loaded pages.
- **Provenance language:** the UI says "illustrative scenario", "simulated" and "decision support only" throughout, which is correct and should be kept.

## 6. Today's implementation sequence

The sequence follows the ranking above, with independent work grouped. Items marked **D** wait for the operator; no item deploys.

| Order | Work item | Findings | Effort | Gate |
|---|---|---|---|---|
| **0** | **Operator:** unset Vercel `VITE_API_BASE`, redeploy the frontend only, and freeze Render auto-deploy | F-01, F-02 | XS | **D**. Restores service in minutes, with no code change. |
| **0b** | **Operator:** preserve local work on a WIP branch, then fast-forward `main` | F-03 | S | **D**. Needed before any coding below. |
| 1 | W-1: build guard against a cross-origin `VITE_API_BASE`; fix the Phase 9 doc | F-01 | S | AC-1 |
| 2 | W-2: version stamping (web and API SHA in footer, System page and `/api/health`) | F-18, F-02 | S | AC-2 |
| 3 | W-3: narrow the exception handlers; add `NotReadyError` | F-05 | S | AC-3 |
| 4 | W-4: safety fixes: reset confirmation and slider direction (F-13 and F-06 dropped after review; see their corrections) | F-04, F-15 | S | AC-4 |
| 5 | W-5: snapshot memo keyed by data version | F-07 | M | AC-5 |
| 6 | W-6: URL routing with query-string selection | F-08 | M | AC-6 |
| 7 | W-7: design tokens: type scale, colours, flat panels, reduced motion | F-10, F-16, F-22, F-23 | S | AC-7 |
| 8 | W-8: dashboard rebuild to the spec (decision surface above the fold; freshness shown) | F-09, F-12, F-28, F-19 | M–L | AC-8 |
| 9 | W-9: polling discipline | F-17 | XS | AC-9 |
| 10 | W-10: CI parity (Python 3.12, PostGIS 17) | F-20 | S | AC-10 |
| Later | Mobile shell (F-14), basemap decision (F-11, **D**), tile provider (F-26, **D**), Phase 2B re-plan and rollout (F-02, F-27, **D**), shared rate-limit store (F-29) | | | |

Items 1–4 and 9–10 are independent and fit in one day. Items 5–8 are the stretch. Each item ends with ruff, pytest, typecheck, `npm test` and build, all run and reported with their real output.

## 7. Decisions required from the operator

| # | Decision | Recommended option | Why |
|---|---|---|---|
| D-1 | Vercel `VITE_API_BASE` | **Unset and redeploy** | Restores the service; keeps CSP and SameSite intact |
| D-2 | Render auto-deploy | **Pause until Phase 2B is re-planned** | Prevents unreviewed 0005/0006 migrations via AUTO_MIGRATE |
| D-3 | Local dirty work | **Commit to a WIP branch; fast-forward main** | Non-destructive |
| D-4 | Basemap labelling | Neutral no-labels basemap for the scenario | Avoids implying real dispositions |
| D-5 | Render plan or cold start | Paid instance, or accept cold starts with a "waking service" state | Cost against first impression |
| D-6 | Tile provider | Commercial or self-hosted tiles for anything beyond a demo | OSM tile policy |
| D-7 | Which `vercel.json` is canonical | Whichever matches the Vercel project's Root Directory; delete the other | Drift |
| D-8 | First admin bootstrap in production | After Phase 2B, via the documented CLI | Nobody can sign in today |

