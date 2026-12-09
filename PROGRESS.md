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
