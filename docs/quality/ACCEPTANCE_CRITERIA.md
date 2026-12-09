# Acceptance Criteria

Each work item (W-n) in the audit's §6 sequence is done only when every criterion below passes.

**Baseline gate for every item:** `ruff check backend`, `pytest backend/tests`, `npm run typecheck`, `npm test` and `npm run build` must all succeed. Report the real command output: counts of passed, failed and skipped. A skipped DB suite is reported as skipped, never as passed.

## AC-0: Production restored (operator action D-1)

- [ ] The Vercel project has no `VITE_API_BASE` for Production, Preview or Development.
- [ ] After the redeploy, the served `index-*.js` contains no `onrender.com` string (`curl -s <bundle> | grep -c onrender.com` → `0`).
- [ ] Loading `https://predictive-logistics-sih-26251.vercel.app/` shows the status strip with API and DB up, and **zero** CSP violations in the console.
- [ ] The CSP header is unchanged (`connect-src 'self'`).

## AC-1: Build guard (W-1, F-01)

- [ ] `VITE_API_BASE=https://example.com npm run build` with `NODE_ENV=production` **fails** with a message naming the CSP and SameSite constraint.
- [ ] `npm run build` with no `VITE_API_BASE` succeeds.
- [ ] A unit test covers the guard's decision function: empty → ok; `/api-prefix` → ok; absolute cross-origin → reject.
- [ ] `PHASE_9_VERCEL_DEPLOYMENT_REPORT.md` no longer suggests setting `VITE_API_BASE` for Vercel.

## AC-2: Version stamping (W-2, F-18, F-02)

- [ ] `GET /api/health` includes `build: {git_sha, api_version}`. `git_sha` is 7–40 hex characters, or `"unknown"`, and never echoes other input. Existing fields are unchanged.
- [ ] `GET /api/health/detail` adds `build`, plus `database.expected_schema_version` for signed-in callers. Under RLS (0006), anonymous callers cannot read `schema_migrations`, so schema versions stay signed-in only.
- [ ] The Dockerfile accepts `ARG GIT_SHA` and exports it.
- [ ] The UI footer and System page show `web <sha7> · api <sha7>`, and show a notice when the two differ or when `schema_version ≠ expected_schema_version`.
- [ ] The hardcoded "V8.0 COMMAND CENTRE" string is removed.

## AC-3: Error model (W-3, F-05)

Each case has a pytest test, using dependency overrides or monkeypatched handlers:

- [ ] `OperationalError` → 503 `DB_UNAVAILABLE`
- [ ] `NotReadyError` → 503 `NOT_READY`
- [ ] `IntegrityError` → 409 `CONFLICT`
- [ ] `InsufficientPrivilege` → 403 `FORBIDDEN`
- [ ] Plain `RuntimeError("boom")` → 500 `INTERNAL_ERROR`, with the request id in the message
- [ ] No response body contains a raw SQL fragment, a DSN or a stack trace.
- [ ] The UI error box maps `CONFLICT` and `INTERNAL_ERROR` to user-facing copy. (The existing code name `INTERNAL_ERROR` is kept rather than renamed to `INTERNAL`, for API compatibility.)

## AC-4: Safety fixes (W-4)

- [ ] **F-04:** clicking RESET INVENTORY opens a dialog. The confirm button stays disabled until the user types `RESET`. Cancelling sends no request (unit or E2E test asserts no `POST /api/iot/reset`).
- [ ] **F-15:** moving the vehicle-availability slider to the right **increases** the displayed percentage, and the `vehicles` value sent to the API equals the displayed percentage ÷ 100 (unit test on the mapping).
- ~~F-13~~ and ~~F-06~~ were withdrawn from W-4 after review. F-13 was measured as negligible, and F-06 is already fixed in `origin/main` (see the audit corrections).

## AC-5: Snapshot cache (W-5, F-07)

- [ ] A pytest test confirms that two consecutive GETs with no mutation call `load_snapshot` once.
- [ ] Each of `POST /api/iot/scan`, `/api/iot/simulate`, `/api/iot/reset`, `/api/forecast/recompute` and the simulation apply path invalidates the cache, and the next GET reflects the change (one test per mutation).
- [ ] Response JSON for `/api/dashboard`, `/api/priority`, `/api/allocation`, `/api/alerts` and `/api/inventory` is byte-identical with and without the cache, for the same data (golden test).
- [ ] Concurrent cold requests (10 threads) produce exactly one compute (single-flight test).

## AC-6: URL routing (W-6, F-08)

- [ ] Each view in design spec §2 has its own path. Opening `/map?loc=Base_04&route=R03` directly selects that location and route.
- [ ] Browser Back returns to the previous view and selection, and a refresh keeps both.
- [ ] An unknown path renders a "Not found" state with a link to the dashboard; there is no blank screen.
- [ ] Vercel serves `index.html` for deep links: `curl -I <app>/map` → 200 (needs a deploy, so it is checked after operator approval).

## AC-7: Design tokens (W-7, F-10, F-16, F-22, F-23)

- [ ] An automated check (a Playwright or jsdom script over every view) finds **no computed `font-size` below 12 px** in `main`, and **at most 6 distinct sizes** outside charts.
- [ ] `.bento-card*`, `linear-gradient` panel backgrounds and hover glows are removed (`grep` finds no `bento-card` in `src/`).
- [ ] With `prefers-reduced-motion: reduce` emulated, no element has a running CSS animation (`document.getAnimations().length === 0` once loaded).
- [ ] `statusColor` and `riskColor` return token references. axe-core reports no `color-contrast` violations on the Dashboard, Map and Inventory in **both** themes.

## AC-8: Dashboard rebuild (W-8, F-09, F-12, F-28)

- [ ] At 1440×900, Decisions (A) and the Situation map (B) are fully visible without scrolling, and the total page height is ≤ 2 viewports.
- [ ] The dashboard issues **≤ 4 API requests** on a production build (`/health`, `/auth/session`, `/dashboard/summary`, plus at most one more), measured with `performance.getEntriesByType('resource')`.
- [ ] Every decision card links to `/map?loc=…&route=…` and `/forecast?loc=…&sup=…`, and both links land with the selection applied.
- [ ] The status strip shows data age, with the `STALE` badge whenever forecasts are more than 7 days old. With today's data (46 days), the badge is visible.
- [ ] No string contains both "AI" and "NOT ML" (`grep` check). Section titles follow design spec §9.
- [ ] Every figure on the page has a unit and appears in the source API response (no client-fabricated numbers). Checked by an E2E test comparing rendered values with the JSON.
- [ ] Loading, empty, error, stale and waking states each have a visual test or a Playwright screenshot.

## AC-9: Polling (W-9, F-17)

- [ ] With the tab hidden for 60 s, no `/api/health` request is issued (test using a fake timer and `visibilitychange`).
- [ ] When the tab becomes visible again, a request goes out within 1 s.

## AC-10: CI parity (W-10, F-20)

- [ ] Every CI job uses Python 3.12, and the DB jobs use a PostGIS 17 image.
- [ ] The workflow passes on a branch push. The CI run URL goes in `PROGRESS.md`, and the merge itself is the operator's decision.

## Cross-cutting (every item)

- [ ] No secrets in diffs (gitleaks or a manual check), and no production command, migration or deploy run as part of the item.
- [ ] Existing API response keys are unchanged unless the item says otherwise (contract test).
- [ ] Keyboard-only walkthrough of any changed view: every control is reachable and the focus ring is visible.
- [ ] `PROGRESS.md` is updated with what was run and its actual results.
