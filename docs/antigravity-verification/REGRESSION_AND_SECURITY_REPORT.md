# Regression and Security Verification Report

## Security Assessment

| Control / Surface | Verification Result | Status |
|---|---|---|
| Public simulation preview (`GET /api/simulation/preview`) | Read-only via `snapshot_cache.get_snapshot(db)`; zero DB writes; does not insert arbitrary query floats into `_results` cache; `demand=nan`, `demand=inf`, `demand=-0.1`, `weather=1.5`, `road=2`, `vehicles=0.1` all return HTTP 422; subject to `request_pipeline` IP rate limit (~7.4 ms median). | **PASS** |
| Browser sign-in token exposure (`backend/app/auth.py`) | `_set_session` omits `access_token` and `token_type` whenever `Origin` header is present. Browsers forbid page scripts from removing `Origin` on POST requests (`login`, `change-password`), keeping session tokens strictly inside HttpOnly/SameSite=Strict cookies. `Cache-Control: no-store` enforced on `/api/*`. | **PASS** |
| Challenger RF DoS endpoint removal | `/api/forecast/challenger` and `backend/app/services/challenger.py` removed along with `scikit-learn`, `joblib`, and `threadpoolctl` from `backend/requirements.*`. Verified zero remaining references across runtime and scripts. | **PASS** |
| Secret & hygiene scan (`c09c43c..6520abf`) | Regex scan across full diff found zero API keys, private keys, tokens, or real DB credentials (only test placeholders and documentation prose). `test_repo_hygiene.py` confirms zero local machine paths in tracked Markdown. | **PASS** |
| `npm audit` (production & full) | Re-executed cleanly: **0 vulnerabilities** (`info=0, low=0, moderate=0, high=0, critical=0`) for both `--omit=dev` and full trees. | **PASS** |
| Python advisories | `pip-audit` not installed in local Python 3.11 environment (unverified in this session). Prior review flagged LightGBM 4.7.0 (`GHSA-fhjh-xqqj-cjf5`, crafted model files; no user-supplied model files accepted, SHAP path unused, no fixed version yet). | **PARTIAL** |
| Database hardening (`0005` / `0006`) | Migrations `0001..0006` execute cleanly on fresh disposable PostgreSQL 18.6 + PostGIS 3.6.2 and pass all RLS/least-privilege tests. **Still unapplied in production** (owner-paused). | **OPEN (Owner approval)** |
| Rate limits & lockouts | In-memory per-process `SlidingWindowLimiter`. Safe on single instance; must move to shared store before multi-replica scaling. | **OPEN (Low)** |
| Live production code | `/api/health` returned `git_sha: a349ed3a457f7366325d2122f9cd6cb26797a05a` (older `main`, not `6520abf`). First request returned transient HTTP 429; second returned HTTP 200 after ~40 s cold wake. | **OPEN (Release pending)** |

## Regression Assessment

### Forecasting (`backend/app/services/forecasting.py`)
Pre-Claude baseline (`weekly_season` only) vs Claude (`6520abf`) vs Antigravity no-peek fix (`audit/antigravity-excellence`), deterministic `ml/stress_statistical_forecast.py` (200 series, h=1–14 WAPE, lower is better):

| Stress Case | Pre-Claude Baseline | `6520abf` (Actual) | Claude Saved JSON | `audit/antigravity-excellence` | Same Day Last Week | 28-Day Mean |
|---|---:|---:|---:|---:|---:|---:|
| As the application generates it | 3.99% | 3.99% | 3.99% | **3.99%** | 5.45% | 6.82% |
| Different weekly pattern | 11.24% | 4.20% | *4.14% (stale)* | **4.21%** | 5.43% | 10.92% |
| Weather affects demand differently | 4.25% | 4.25% | *4.26% (stale)* | **4.26%** | 5.85% | 7.33% |
| Weather outlook is wrong | 4.51% | 4.51% | 4.51% | **4.51%** | 5.38% | 6.80% |
| Sudden lasting change in demand | 10.01% | 10.01% | 10.01% | **10.01%** | 11.32% | 16.29% |
| One-day spikes | 10.10% | 10.10% | 10.10% | **10.10%** | 11.00% | 9.68% |
| All of these together | 20.20% | 16.67% | *16.21% (stale)* | **16.65%** | 16.75% | 21.13% |

- **Zero regression on seed data:** `0/50` seed series trigger `weekly_profile()`.
- **Holdout boundary peek check:** Current code (`_weekday_means(base, 0, n - 21)`) peeked 3 days into the 21-day holdout (`base[n-21..n-19]`); `0/50` triggering decisions changed, and fixing via `base[:n - 21]` yielded `-0.02 pp` on the combined stress case and `+0.01 pp` on two others.
- **In-sample backtest optimism (documented limitation):** Over 50 synthetic `week` series, `backtest()` 60-day MAPE averaged **3.492%** (current, full-history `weekly_profile`) vs **3.875%** (strictly causal per-day refit) — a **+0.383 pp optimism bias** honestly noted by `# shortcut:` in `forecasting.py`.

### Test Assertion Integrity (`c09c43c..6520abf`)
- No unrelated assertions were weakened or deleted.
- Only deleted test (`test_challenger_endpoint_concurrent_requests_compute_once` in `test_api_hardening.py`) and deleted check (`ch = client.get("/api/forecast/challenger")` in `test_api.py`) targeted the removed endpoint.
- Weak assertion found in Claude's new check in `tests/e2e/e2e_v6_security_workflows.py` (`runs.length` with `?limit=100`): fixed on `audit/antigravity-excellence`.
