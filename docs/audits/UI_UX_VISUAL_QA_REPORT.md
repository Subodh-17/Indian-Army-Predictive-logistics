# Independent Frontend Visual QA & Polish Report (W-6 – W-8)

**Date:** 2026-12-09
**Branch:** `feat/ui-ux-w6-w8`
**Worktree:** a separate git worktree of `feat/ui-ux-w6-w8`, outside the main checkout
**Audit Base HEAD:** `6cee698` (`tests/docs: align Security E2E selectors and document W-6..W-8 progress`)
**Tooling:** Headless Google Chrome via Playwright, `axe-core` (isolated temp install outside repo), live FastAPI backend + Vite dev server against ephemeral PostGIS 17-3.5 container (`0001`–`0006` migrations + `seed-scenario`).

---

## 1. Screens Inspected

All 8 canonical application screens plus error/modal states were verified live in headless Chrome across both **dark** and **light** themes:

1. **Dashboard** (`/dashboard`) — KPI strip, prioritized decision cards (`A`), interactive situation map (`B`), risk heat matrix (`C`), vehicle fleet (`D`), recent inventory events (`E`)
2. **Map** (`/map`) — Leaflet scenario network map, selected/alternative routes, `Reset view`, `Layers`, location status, `Why at risk`, route comparison table
3. **Forecast** (`/forecast`) — Location/Supply/Horizon controls, statistical baseline attribution, 6 KPIs, historical + forecast Recharts chart, model roles/evaluation summary
4. **Inventory** (`/inventory`) — Filters, text search, 14-day projection chart, risk basis disclosure, inventory position table, IoT flow diagram, simulated ESP32/RFID scanner, recent telemetry table, destructive `RESET INVENTORY` typed confirmation dialog
5. **Simulation** (`/simulation`) — 4 scenario sliders (`Demand increase`, `Weather severity`, `Road condition`, `Vehicle availability`), `RUN SIMULATION`, `APPLY TO ALL SCREENS`, `RESET`, Before vs After & saved scenario comparison
6. **Models** (`/models`) — Benchmark research notice, 7-step System Decision Flow, Model Registry, 3 evaluation benchmark tables
7. **System** (`/system`) — Service metadata, DB connection & schema version, Data coverage, Forecasting model status, operational counters, signed-in identity, `Change password` form
8. **User Administration** (`/admin/users`) — Users table with role selectors and activation/password-reset controls, Add user form, Audit trail table; plus viewer RBAC denial check (`403` / alert)
9. **Overlays & Edge Views** — Sign-in modal (`/dashboard` unauthenticated), Mobile More Navigation Sheet (`375×812`), Unknown route (`404` / `NotFound` at `/no-such-route-qa`)

---

## 2. Viewports & Themes Tested

All 8 canonical routes were measured for overflow, clipping, text size (`>= 12px`), touch-target size, element overlaps, semantic `<h1>` structure, map canvas sizing, and Recharts wrappers in **both dark and light themes** at:

- `1440×900` (desktop + full-page viewport screenshots + `axe-core`)
- `1280×800` (laptop desktop)
- `768×1024` (tablet)
- `375×812` (mobile + dark screenshots)

---

## 3. Screenshot Evidence Paths (Scratch QA Artifacts)

Screenshots and automated DOM/Axe JSON reports were generated cleanly outside the repository under the conversation scratch folder:

- **Pass 1 (Pre-fix baseline, 27 PNGs + `audit_report.json`):**
  `ui_qa_pass1/` in the QA run's scratch directory (outside the repository, not committed)
  - Desktop Dark & Light (`1440×900`): `1440_{dark,light}_{dash,gis,fc,inv,sim,mdl,sys,usr}.png`, `1440_dark_login_modal.png`, `1440_dark_404.png`
  - Mobile Dark (`375×812`): `375_dark_{dash,gis,fc,inv,sim,mdl,sys,usr,more_sheet}.png`
- **Pass 3 (Post-final-fix verification, 28 PNGs + `audit_report.json`):**
  `ui_qa_pass3/` in the same scratch directory (not committed)
  - Same full matrix plus `1440_dark_inv_reset_dialog.png`

---

## 4. Visual, Layout & Accessibility Defects Found (Pass 1)

1. **Map route badges overlapping each other and forward-base marker (`LogisticsMap.tsx`, Pass 1 `1440_dark_gis.png`, `1440_light_gis.png`, `375_dark_gis.png`):**
   - Both selected (`R03`) and alternative (`R08`) routes rendered static badge markers at fixed path fraction `0.42` with `zIndexOffset={500}`, colliding with each other and painting on top of the green `O` base marker (`Base_05`, `zIndexOffset={300}`).
   - Even after removing alternative badges, fixed fraction `0.42` landed directly on top of `Base_05` (`O` obscured `R03 · risk 55 · 6.3 h`).
2. **Mobile map bottom-left watermark crowding attribution (`LogisticsMap.tsx`, Pass 1 `375_dark_gis.png`):**
   - `Fictional positions · illustrative scenario` sat at `bottom-2.5` directly against Leaflet's bottom attribution strip at `375px` width.
3. **Mobile map corner buttons below touch-friendly target size (`LogisticsMap.tsx`, Pass 1 layout audit):**
   - `Reset view` (`79×26 px`) and `Layers ▾` (`70×26 px`) measured `< 30 px` height on `375×812`.
4. **Mobile header critical-status button below touch-friendly target size (`App.tsx`, Pass 1 layout audit):**
   - `▲ 2 CRITICAL` button (`data-testid="critical-chip"`) measured `97×22 px` on `375×812`.
5. **Mobile Dashboard KPI unit orphan line-wrap (`Dashboard.tsx`, Pass 1 `375_dark_dash.png`):**
   - `14-day shortfall` formatted `1,44,595 u` inside the single large `text-num` span, wrapping the single character `u` onto an orphan second line in the 2-column `375px` grid.
6. **Mobile `System` Database target clipping (`ui.tsx`, Pass 1 `375_dark_sys.png`):**
   - `KV` grid used `grid-cols-[minmax(130px,auto)_1fr]` without `min-w-0` / `overflow-wrap: anywhere`, pushing long unbroken database target strings (`127.0.0.1:.../logistics_ui_qa`) into the card's `overflow-hidden` right edge.
7. **Dark-theme selected-row critical badge contrast (`index.css`, Pass 1 `axe-core` serious):**
   - On `/inventory` dark theme, `.sel` selected row (`#342e31`) paired with `--cr` (`rgb(240, 106, 96)`, `#f06a60`) yielded contrast `4.38:1` (< WCAG AA `4.5:1`).
8. **Duplicate `region` landmark names across multi-table screens (`ui.tsx` + pages, Pass 1 `axe-core` moderate):**
   - `DataTable` defaulted `role="region"` and `aria-label="Data table"` on every table, triggering `landmark-unique` violations on `/dashboard`, `/map`, `/inventory`, `/models`, and `/admin/users` (both themes).
9. **Mobile "More" navigation sheet lacked dialog ARIA semantics & focus return (`App.tsx`):**
   - `moreOpen` overlay lacked `role="dialog"`, `aria-modal="true"`, `aria-label`, initial focus placement into the sheet, and focus restoration back to the `More` button on close/`Escape`.
10. **Missing favicon triggering `404` console error (`index.html`, Pass 1 console):**
    - Browser requested `/favicon.ico` and logged a `404 (Not Found)` error in the console.

---

## 5. Fixes Applied

All fixes are minimal, surgical, preserve API contracts and the flat command-and-control design system, and introduce zero gradients, glow effects, or extra KPI cards:

- `frontend/index.html`: Added inline `data:image/svg+xml` `<link rel="icon">` eliminating `/favicon.ico` `404` console noise without network calls.
- `frontend/src/index.css`: Adjusted dark-theme `--cr` token from `240 106 96` (`#f06a60`) to `247 128 118` (`#f78076`, `5.25:1` contrast against selected-row `#342e31` and `6.99:1` against `#14191e`).
- `frontend/src/components/ui.tsx`:
  - Updated `DataTable` to accept optional `label?: string` and apply `role="region"` + `aria-label={label}` only when a distinct label is provided.
  - Updated `KV` grid to `grid-cols-[minmax(115px,auto)_minmax(0,1fr)]` with `min-w-0 break-words [overflow-wrap:anywhere]` on `<dd>`.
- `frontend/src/pages/Dashboard.tsx`, `Gis.tsx`, `Inventory.tsx`, `Models.tsx`, `Users.tsx`: Added explicit unique `label` props to multi-table `<DataTable>` instances (`Vehicle fleet capacity`, `Recent inventory events`, `Location supply status`, `Corridor routes`, `Inventory position`, `Recent simulated telemetry events`, `Demand forecast benchmark metrics`, `Illustrative scenario rolling-origin holdout`, `Shortage-onset risk benchmark metrics`, `User accounts`, `Security audit trail`).
- `frontend/src/pages/Dashboard.tsx`: Passed `unit="units"` via `Metric`'s built-in `unit` slot on `14-day shortfall` and `Transport short`, matching `Forecast.tsx` and eliminating orphan `"u"` wrapping at `375px`.
- `frontend/src/components/LogisticsMap.tsx`:
  - Show permanent route label badge only for the primary selected route (`isSel`); alternatives retain sticky hover `<Tooltip>` and `<Popup>`.
  - Added `labelAlong(coords, locs)` selecting from candidate path fractions (`0.24, 0.76, 0.35, 0.65`) whichever point stays farthest from forward/depot markers (`Base_05` clearance verified in Pass 3).
  - Raised forward marker `zIndexOffset={on ? 700 : 600}` above selected route labels (`500`).
  - Positioned `map-watermark` at `bottom-7 sm:bottom-2.5 left-2.5` with `min-h-[32px]` on `Reset view` and `Layers ▾`.
- `frontend/src/App.tsx`:
  - Added `min-h-[32px]` to header `critical-chip` button.
  - Added `role="dialog"`, `aria-modal="true"`, `aria-label="More navigation and settings"`, initial button focus on open, and focus restoration on close/`Escape` to the mobile `More` sheet.

---

## 6. Functional & Keyboard Interaction Checks (Pass 3)

| Workflow / Check | Result | Observed Evidence (Pass 3 `audit_report.json`) |
|---|---|---|
| Login modal & `Escape` dismiss + Admin login | PASS | `esc_closed: true`; signed in as `qa_admin` (`ADMIN`) |
| Desktop sidebar collapse/expand & Back/Forward history | PASS | `sidebar_collapse_expand: true`; `/map` -> `/forecast` -> Back (`/map`) -> Forward (`/forecast`) |
| Direct nested route + reload query preservation | PASS | `/forecast?loc=Base_04&sup=Medical&h=30` preserved across full reload |
| Forecast filters (`Location`, `Supply`, `Horizon`) | PASS | Selecting `Base_01` + `30-day` updated URL to `/forecast?loc=Base_01&sup=Medical&h=30` |
| Unknown route (`404`) handling | PASS | `/no-such-route-qa` rendered `NotFound` with "Return to Dashboard" |
| Dashboard decision selection | PASS (corrected) | Decision cards (top 7 by default) rendered; a card's `Map →` / `Forecast →` opened `/map?loc=&route=` / `/forecast?loc=&sup=`. *Correction:* the original entry said "14 rows" and that dashboard selection reached the URL; this code had neither. Dashboard selection now lives in the URL (see §11). |
| Map marker/route interaction & query survival | PASS | Selecting row/marker propagated `loc` (`Base_04`) across navigation |
| Inventory `?status=CRITICAL` filter & typed Reset dialog | PASS | Filtered view + `alertdialog` opened via `RESET INVENTORY` + `Escape` closed |
| Simulation sliders, `RUN SIMULATION`, `APPLY TO ALL SCREENS`, `RESET` | PASS | 4 sliders; scenario banner persisted to `/dashboard?scenario=...`; `Clear` & `RESET` restored baseline |
| Models / System / Admin Users rendering | PASS | 3 evaluation tables on `/models`; System DB/coverage rendered; 6 audit/user rows rendered |
| Theme persistence across reload | PASS | `data-theme="light"` survived full page reload and toggled cleanly back to `"dark"` |
| Keyboard Tab reachability & visible focus ring | PASS | All 18 sampled controls (Skip link, sidebar nav, header alert, decision card actions) had `outlineStyle: "solid"`, `outlineWidth: "2px"` |
| Mobile bottom navigation & More dialog | PASS | Visible at `375×812`; navigated to `/inventory`; `More` opened dialog, focused inside dialog, closed on `Escape`, and restored focus to `More` |
| Viewer RBAC enforcement | PASS | `qa_view` (`viewer`): `Users` nav link hidden (`0` count); `/admin/users` rendered denial alert `"User administration requires the admin role."` |

---

## 7. Accessibility Findings (`axe-core`)

`axe-core` ran against all **17** rendered route/theme states (`8` canonical routes × `dark` + `light` at `1440×900`, plus `/no-such-route-qa` dark) using tags `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, and `best-practice`:

- **Pass 1:** `11` total violation entries (`1` serious `color-contrast` on dark `/inventory` `.sel` critical tag; `10` moderate `landmark-unique` on multi-table views).
- **Pass 3 (Post-fix):** **`0` violations across all 17 checks** (`color-contrast`, `landmark-unique`, headings, accessible button names, form labels, and table headers all clear).

*Note:* Keyboard navigation (`Tab`, `Escape`), `prefers-reduced-motion`, and dialog focus move/restore were additionally exercised in Playwright; no WCAG "certification" is claimed beyond tested views/states.

---

## 8. Browser Console & Network Audit (Pass 3)

- **Uncaught JavaScript / Page Errors:** `0`
- **Console Errors:** `0` (Pass 1 `/favicon.ico` 404 eliminated)
- **Failed HTTP / API Requests (`>= 400`):** `0`
- **Direct Requests to External Render Origin:** `0`
- **Same-Origin `/api/*` Proxy Routing:** Confirmed across all 24 observed API routes (`/api/health`, `/api/auth/*`, `/api/dashboard/summary`, `/api/locations*`, `/api/routes*`, `/api/inventory*`, `/api/forecast`, `/api/ml/*`, `/api/simulation/*`, `/api/users`, `/api/audit-log`).
- **Terminology / Scenario Labelling:** `python scripts/audit_terminology.py --dist` reported `0 match(es) in 116 files scanned`; persistent scenario watermarks, disclaimers, and benchmark notices remain intact.

---

## 9. Final Verification Results

All checks below ran after the final frontend edit:

- `cd frontend && npm run typecheck`: **PASS** (`tsc -b --noEmit`, exit `0`)
- `cd frontend && npm test`: **PASS** (`16/16` unit tests across `helpers.test.mjs`, `guards.test.mjs`, `polling.test.mjs`, `router.test.mjs`; `0` failures, `0` skipped)
- `cd frontend && npm run build`: **PASS** (`vite build`, `722` modules transformed, clean bundle)
- `ruff check backend`: **PASS** (`All checks passed!`)
- `pytest backend/tests` (with `APP_ENV=test` and no `DATABASE_URL` pointing at a test DB): **`312 passed, 207 skipped`** (`0` failures; Postgres/PostGIS DB-dependent suites skipped with `PostgreSQL/PostGIS test database not reachable or DATABASE_URL not set`; live DB behavior was separately exercised via Pass 3 end-to-end tests against migrated + seeded PostGIS 17-3.5).
- `python scripts/audit_terminology.py --dist`: **PASS** (`0 match(es) in 116 files scanned`)
- Pass 3 Chromium 4-Viewport / 2-Theme Audit (`ui_qa_pass3`): **PASS** (`0` console errors, `0` page errors, `0` failed requests, `0` `axe-core` violations, `0` unintended overlaps/clipping/tiny-text/small-targets/horizontal-overflow; `mobile375 /dashboard` intentionally collapses the preview map behind "Preview map" so embedded map width reads `0×0` until toggled). *Correction:* the map was not checked after toggling; it rendered broken (markers stacked in the top-left corner, one tile loaded). Fixed in §11.

---

## 10. Remaining Issues & Repository State

- **Non-blocking observations:**
  - `pytest backend/tests` skipped `207` DB-dependent tests in offline test mode when run standalone without `DATABASE_URL`; live stack end-to-end API flows passed in Pass 3 against ephemeral `postgis/postgis:17-3.5` (container & volume cleaned up).
  - Scratch QA scripts and screenshots (`ui_qa_pass1..3`) live solely under the conversation scratch directory and were not added to the git repository.
- **Worktree Safety Confirmed:**
  - The main checkout (`feat/audit-w1-w4`) remains clean at `e1fad76`.
  - The `feat/audit-w5-snapshot-cache` worktree remains clean at `17483d2`.
  - Focused fixes and this report are committed only on `feat/ui-ux-w6-w8` (audit base `6cee698`; see `git log -1` on `feat/ui-ux-w6-w8` for the post-fix commit SHA).

---

## 11. Post-review corrections (independent code review of `7f441dc`)

An independent review of the full `feat/audit-w5-snapshot-cache...feat/ui-ux-w6-w8` diff found defects this QA pass missed. The following were fixed on this branch:

- **Simulation preview no longer applies a scenario.** `RUN SIMULATION` used to write `?scenario=` into the URL, and `?scenario=` means "applied to every screen". Pressing Back to that page, reloading it or sharing the link therefore turned on the scenario banner and scenario-weighted figures everywhere, without `APPLY TO ALL SCREENS`. A run now records its slider values under `?preview=`, which only the Simulation page reads. `RESET` clears it.
- **Mobile dashboard map preview.** The Leaflet map was created while hidden (0×0) and never re-measured. The map now watches its container and re-measures and re-fits when the container becomes visible or changes size.
- **Dashboard deep links.** `/dashboard?loc=&route=` is now the dashboard's selection state. Opening such a link filters the decisions; clicking a marker or route, `Clear filter` and `Escape` update the URL. Unknown ids in the URL are ignored.
- **This report.** Local machine paths were removed, and the two inaccurate entries above were corrected.

Regression coverage added: `frontend/tests/router.test.mjs` (preview vs applied scenario), `frontend/tests/mapViewport.test.mjs` (hidden → visible re-fit decision), `backend/tests/test_repo_hygiene.py` (no local machine paths in committed Markdown), and checks in `tests/e2e/e2e_v6_security_workflows.py` (Back after a simulation run, dashboard deep link and marker selection, mobile map preview geometry).
