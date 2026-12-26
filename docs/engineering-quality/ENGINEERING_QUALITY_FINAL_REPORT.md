# Predictive Logistics: final quality report

**Quality 78 → 84 of 100. AI slop 31 → 23** (lower is better). 6 findings fixed, 4 left. Critical left: 0. High left: 0.

| Dimension | Points | Before | After | Reason |
|---|---|---|---|---|
| Functional correctness | 20 | 15.5 | 17 | Dispatch plan, stock and simulation work and are tested against a real PostGIS database. The forecast is judged on simulated demand only, because no real demand data exists. |
| Security and privacy | 15 | 12.5 | 13.5 | Roles, row-level security, rate limits and audit log. A browser sign-in no longer hands the session token to page scripts, and an open route that let anyone make the server train a model is gone. |
| Reliability and fault tolerance | 15 | 12 | 12.5 | Transactions, readiness check and clear errors. Two database-hardening migrations are written but not applied in production. |
| Architecture and maintainability | 15 | 12 | 12.5 | Clear layers and small files (largest 562 lines). A second model path that no page used was removed. |
| Test quality and verification | 15 | 12 | 12.5 | 764 backend tests with real role checks, plus browser suites. Some suites need a prepared database and do not all run by default. |
| Performance and resources | 10 | 8 | 8.5 | Every read route answers in under 0.1 s locally. The API no longer loads scikit-learn. The free host needs about 33 s to wake. |
| Simplicity (little AI slop) | 5 | 3 | 4 | Unused panels, model and old process reports are gone or moved. |
| Documentation and operation | 5 | 3 | 3.5 | Documents corrected against the code. No licence. |
| **Total** | **100** | **78** | **84** | |

Both scores use the same scale. Allow about 5 points either way. The same reviewer fixed the code and scored it, so an outside check would add confidence.

## Hosting

**Operational with free-tier limitations.** Page, API and database answer. The API sleeps and needs about 33 s to wake. The live site still runs older code from the main branch, where one vehicle can appear on two routes and critical items can be left unserved. Those are fixed in open pull requests, not in production.

## Fixed

### L1. Visitors could not try a simulation (Medium, fixed)

- **Files:** backend/app/routers/simulation.py, frontend/src/pages/Simulation.tsx
- **Cause:** The only simulation route stored its result, so it was limited to operators.
- **Fix:** New GET /api/simulation/preview runs a scenario for anyone and stores nothing.
- **Check:** backend/tests/test_api.py, tests/e2e/e2e_v6_security_workflows.py

### L2. Forecast was tested on data made with its own formula (Medium, fixed)

- **Files:** backend/app/services/forecasting.py, ml/stress_statistical_forecast.py
- **Cause:** The scenario generator and the forecast shared the same weekday curve, so the test could not fail.
- **Fix:** The forecast now learns weekday factors when history clearly differs. A stress test measures it on demand the formula did not generate (see performance report).
- **Check:** backend/tests/test_forecasting.py

### L3. Anyone could make the server train a model (Medium, fixed)

- **Files:** backend/app/services/challenger.py (removed), backend/app/routers/forecast.py
- **Cause:** A public route trained a Random Forest on request. No page used it.
- **Fix:** Route, service and scikit-learn removed from the running API. The offline model scripts keep them.
- **Check:** backend/tests/test_api.py

### L4. Session token was also sent in the answer body (Low, fixed)

- **Files:** backend/app/auth.py
- **Cause:** One response shape served browsers and API clients.
- **Fix:** Requests from a browser get only the HttpOnly cookie. API clients still get the token.
- **Check:** backend/tests/test_auth_api.py

### L5. Unused interface panels (Low, fixed)

- **Files:** frontend/src/components/Panels.tsx
- **Cause:** Left over from an earlier layout.
- **Fix:** Removed.
- **Check:** type check and build

### L6. Old reports and contradictions in docs (Medium, fixed)

- **Files:** docs/
- **Cause:** Each development phase left its own report beside the current documents.
- **Fix:** Old reports moved to docs/history with a warning. Limitations, security, architecture and deployment pages corrected.
- **Check:** backend/tests/test_repo_hygiene.py

## Not fixed

### L7. Database hardening is not applied in production (Medium, open)

- **Files:** database/migrations 0005 and 0006
- **Cause:** Applying them needs a production change, and that work is paused by the owner.
- **Status:** Nothing changed. Needs the owner's approval and a backup.

### L8. Stock typed in by a person is stored as "simulated" (Low, open)

- **Files:** database schema, CHECK (simulated)
- **Cause:** The schema was written for scenario data only.
- **Status:** Needs a production migration.

### L9. Rate limits count per server process (Low, open)

- **Files:** backend/app
- **Cause:** Counters live in memory.
- **Status:** Correct while there is one free instance. Move the counters to the database before adding a second.

### L10. No licence (Medium, open)

- **Files:** repository root
- **Cause:** The owner has not chosen one.
- **Status:** Owner's decision.

## Remaining risks

The live site needs the open pull requests merged. No load test. No real demand data.

## Tests

| Suite | Result |
|---|---|
| Backend, real PostGIS database | 764 passed, 3 skipped (nginx not installed, roles already present, Windows link rights) |
| Offline model tests | 14 passed |
| Front end | 46 of 46, type check and build clean |
| Browser: workflows v8 | 56 of 56 |
| Browser: v7 / v71 | 5 of 5 / 14 of 14 |
| Browser: security workflows v6 | 73 passed, 1 failed, 1 skipped. The failure is the cookie's Secure flag, which is off in local development over http |

Not run: e2e_playwright.py, e2e_ui_enhancements.py and e2e_v4_polish.py. Load with many users at once was not tested.

## Commits

- `cf1bf5a` fix: visitors can try simulations, forecast learns weekly patterns, drop unused challenger model
- `4fe4b9c` refactor: remove unused imports

62 files changed, 278 insertions(+), 216 deletions(-). The list of files: `git diff --stat c09c43c..4fe4b9c`.

See also: [before](ENGINEERING_QUALITY_BASELINE.md), [AI slop](AI_SLOP_AUDIT.md), [security](SECURITY_REVIEW.md), [architecture](ARCHITECTURE_REVIEW.md), [performance](PERFORMANCE_REVIEW.md), [tests](TEST_QUALITY_REPORT.md).

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed.
