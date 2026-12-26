# Engineering Upgrade Report (`audit/antigravity-excellence`)

All fixes were applied strictly on the new local branch **`audit/antigravity-excellence`** created off **`6520abf`**, leaving Claude's `fix/engineering-excellence` @ `6520abf` untouched.

## Confirmed Defects Fixed (All P2)

| ID | Severity | Defect | Fix | Files Changed |
|---|---|---|---|---|
| AG-1 | P2 | `ml/reports/forecast_stress_eval.json` was stale vs `ml/stress_statistical_forecast.py` (off by up to **+0.46 pp** on combined stress case: `16.21%` saved vs `16.67%` actual; `4.14%` vs `4.20%` on weekly pattern). API caveat, README, and limitations doc repeated the stale rounded figures. | Re-ran `ml/stress_statistical_forecast.py` after AG-2; updated `README.md`, `backend/app/routers/forecast.py`, and `docs/LIMITATIONS_AND_ASSUMPTIONS.md`; added drift-guard test `test_committed_forecast_stress_report_matches_current_forecaster`. | `ml/reports/forecast_stress_eval.json`, `backend/app/routers/forecast.py`, `README.md`, `docs/LIMITATIONS_AND_ASSUMPTIONS.md`, `backend/tests/test_forecasting.py` |
| AG-2 | P2 | `weekly_profile()` in `backend/app/services/forecasting.py` passed `(base, 0, n - 21)` to `_weekday_means`, allowing its 7-day centered moving average at `d = n-24..n-22` to read 3 days into the 21-day validation holdout (`base[n-21..n-19]`). | Sliced `base[:n - 21]` before calling `_weekday_means` so candidate fitting cannot read holdout days; added spy regression test `test_weekly_profile_does_not_peek_into_holdout_when_fitting_candidate`. | `backend/app/services/forecasting.py`, `backend/tests/test_forecasting.py` |
| AG-3 | P2 | `tests/e2e/e2e_v6_security_workflows.py` asserted `runs.length == n_saved` on `/api/simulation/runs?limit=100`, which would silently pass if 100 runs already existed in the DB even if a new run were saved. | Changed probe to compare `[r.length, r.length ? r[0].id : null]`. Syntax-checked via `py_compile`. | `tests/e2e/e2e_v6_security_workflows.py` |
| AG-4 | P2 | `docs/SECURITY_REVIEW.md` still stated "all `/api/*` except health probes, the session probe and login require sign-in" and reported 5 high-severity `braces` issues from V7.1, contradicting current evaluator-mode public reads and fresh `npm audit` (0 vulnerabilities). | Reconciled row 13 and updated dependency table + historical note for `braces` to match verified Dec 2026 state. | `docs/SECURITY_REVIEW.md` |
| AG-5 | P2 (test) | `test_anyone_can_preview_a_simulation_and_nothing_is_saved` checked `demand=0.9` only, without locking in `nan`/`inf`/negative/other-field 422 rejections. | Added assertions for `demand=nan`, `demand=inf`, `demand=-0.1`, `weather=1.5`, `road=2`, `vehicles=0.1` returning HTTP 422. | `backend/tests/test_api.py` |

## Explicitly Deferred (Out of Scope / Owner Decision)

- Applying migrations `0005`/`0006` in production (owner-paused).
- Adding a `LICENSE` file (owner decision).
- Replacing per-process in-memory rate limiters with DB/Redis-backed counters (low risk while single instance).
- Eliminating the `+0.383 pp` in-sample `backtest()` optimism when `weekly_profile()` fires (requires O(n²) causal refit per history day; 0/50 seed series affected; already noted by `# shortcut:`).
- Deploying latest branches to Render/Vercel production.
- Editing Claude's `docs/engineering-quality/*.md` reports (preserved intact as audit baseline).

## Post-Fix Verification

- Targeted backend suite (`test_forecasting.py`, `test_api.py`, `test_auth_api.py`, `test_terminology.py`, `test_repo_hygiene.py`, `test_deployment_config.py`) with `REQUIRE_DB=1` against disposable PostgreSQL 18.6 + PostGIS 3.6.2: **225 passed, 1 skipped** (`nginx not installed`), exit `0`, `90.77 s`.
- `python -m py_compile tests/e2e/e2e_v6_security_workflows.py`: exit `0`.
- `python ml/stress_statistical_forecast.py`: matches committed `ml/reports/forecast_stress_eval.json` identically (enforced by `test_committed_forecast_stress_report_matches_current_forecaster`).
