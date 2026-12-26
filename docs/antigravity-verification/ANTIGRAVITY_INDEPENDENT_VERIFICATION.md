# Antigravity Independent Verification Report — Predictive Logistics

**Date:** 2026-12-26
**Branch audited:** `fix/engineering-excellence` @ `6520abf` (pre-Claude base `c09c43c`)
**Upgrade branch:** `audit/antigravity-excellence` (branched off `6520abf`; `fix/engineering-excellence` left untouched)
**Final verdict:** **VERIFIED WITH LIMITATIONS**

> Independent verification of Claude's commits (`cf1bf5a`, `4fe4b9c`, `6520abf`) found **zero P0/P1 regressions or security holes**, strong test discipline, and genuine improvements (public read-only simulation preview, removal of public RF training endpoint and `scikit-learn` runtime dependency, HttpOnly-only browser sign-in response, and weekly seasonality learning). However, it uncovered **4 confirmed P2 defects** — most notably that the committed `ml/reports/forecast_stress_eval.json` and related docs did **not** match the output of `ml/stress_statistical_forecast.py` (off by up to **+0.46 pp** on the combined stress case), plus a 3-day holdout boundary peek in `weekly_profile()`, a capped `runs.length` assertion in `e2e_v6_security_workflows.py`, and stale claims in `docs/SECURITY_REVIEW.md`. All 4 P2 defects were fixed with regression tests on `audit/antigravity-excellence`.

## Summary Table

| Metric | Claude Claimed (`6520abf`) | Antigravity Independent (`6520abf`) | Antigravity Post-Fix (`audit/antigravity-excellence`) |
|---|---:|---:|---:|
| Quality score (0–100) | 84.0 (from 78.0) | **80.5** | **82.5** |
| AI-slop score (0–100, lower better) | 23 (from 31) | **26** | **22** |
| Backend `pytest` (`REQUIRE_DB=1`) | 764 passed, 3 skipped | **765 passed, 2 skipped** (767 collected, 261.45 s) | **225 passed, 1 skipped** targeted re-run (90.77 s, exit 0) |
| Offline ML `pytest` | 14 passed | **14 passed** (11.87 s) | Unchanged |
| Frontend `npm test` | 46/46 | **46/46** (44.86 s wall / 37.63 s runner) | Unchanged |
| Frontend `typecheck` / `build` | Clean | Clean (6.04 s / 23.70 s total; 19.14 s Vite) | Unchanged |
| `npm audit` (prod / full) | 0 known issues | **0 / 0 vulnerabilities** | Unchanged |
| Live Vercel `/` | Operational | HTTP 200 (724 ms) | Read-only |
| Live `/api/health` | Sleeps ~33 s | 1st call HTTP 429 (156 ms); 2nd call HTTP 200 (~40 s wake), running older `main` SHA `a349ed3a` | Read-only |

## Verification Environment & Safety Constraints

- Read-only primary workspaces (`logistics` and `honest-core`) were **never modified**.
- Disposable database: **PostgreSQL 18.6 + PostGIS 3.6.2** in `%TEMP%\pg_log_ag_e` on `127.0.0.1:54440` (`logistics_ag_test`).
  - **Note on port:** Requested port `55440` lies inside Windows Hyper-V/WinNAT TCP excluded port range `55399–55498` (`Permission denied` on bind), so unexcluded loopback port `54440` was used instead. The pre-existing `postgresql-x64-18` Windows service was untouched.
  - All 6 migrations (`0001 baseline` through `0006 supabase_rls_and_role_hardening`) applied cleanly.
  - Disposable cluster and log were stopped and deleted after verification, and port `54440` verified closed.
- No pushes, merges, force-pushes, resets, or production DB/infra edits were performed.

## Exact Commands & Measurements

### Backend & PostGIS
- Full suite at `6520abf`: `REQUIRE_DB=1` `pytest -q` (Python 3.11.0, PG 18.6 + PostGIS 3.6.2, Git `bin` + PG18 `bin` on `PATH`)
  - Exit code: `0`, duration: `261,454 ms` (`261.45 s`).
  - Result: **765 passed, 2 skipped** (767 collected across 31 files).
  - Skips: `tests/test_deployment_config.py:266` (`nginx not installed`), `tests/test_ml_v6.py:190` (`Windows SeCreateSymbolicLinkPrivilege required`).
  - Note: Fresh DB caused the role-creation test that Claude saw skipped (`roles already present`) to execute and pass.
  - Printed PostGIS cache timing: `[W-5 PostGIS timing] median of 6 passes x 5 GETs: uncached=177.6ms cached=61.1ms ratio=2.9x`.
- Direct PostGIS query timings:
  - `SELECT ST_AsText(ST_Centroid(ST_Collect(geom))) FROM locations;` -> `6.509 ms`
  - `SELECT id, ROUND((ST_Length(geom::geography)/1000.0)::numeric, 2) AS km FROM routes ORDER BY id;` -> `25.354 ms`
- API startup + lifespan (with both LightGBM artefacts loaded): `2,287.0 ms`.
- 28 read routes (20 calls each after 1 warmup, local `TestClient` + PG 18.6):
  - `/api/forecast?horizon=30`: **117.6 ms median / 121.0 ms p95**
  - `/api/forecast`: **81.3 ms median / 83.0 ms p95**
  - `/api/dashboard`: **21.5 ms median / 22.2 ms p95**
  - `/api/dashboard/summary`: **20.4 ms median / 21.0 ms p95**
  - `/api/health/detail`: **12.0 ms median / 12.9 ms p95**
  - `/api/ml/evaluation`: **8.2 ms median / 8.4 ms p95**
  - `/api/simulation/preview?demand=0.3&weather=0.5&road=0.4&vehicles=0.8`: **7.4 ms median / 7.8 ms p95**
  - `/api/routes`: **7.2 ms median / 8.1 ms p95**
  - `/api/locations/Base_04`: **7.0 ms median / 7.7 ms p95**
  - `/api/routes/compare?destination=Base_04`: **7.0 ms median / 8.2 ms p95**
  - Fastest: `/api/health/live` at **1.2 ms median**
- Edge-case probes on `GET /api/simulation/preview`:
  - `demand=nan`, `demand=inf`, `demand=-0.1`, `weather=1.5`, `road=2`, `vehicles=0.1` -> **all HTTP 422**.

### Offline ML
- `pytest ml/tests -v`: **14 passed in 11.87 s** (exit `0`).
- `python ml/stress_statistical_forecast.py` at `6520abf`: **did NOT match** committed `ml/reports/forecast_stress_eval.json` (see `CLAUDE_CHANGE_AUDIT.md` and `ENGINEERING_UPGRADE_REPORT.md`).

### Frontend
- `npm test`: **46/46 passed**, exit `0`, `44,860 ms` wall (`37,630 ms` node test runner).
- `npm run typecheck`: exit `0`, `6,042 ms`.
- `npm run build`: exit `0`, `23,697 ms` total (`19.14 s` Vite).
  - Key assets: `index.html` (880 B), `index-CWo3Y1Tj.js` (52.91 kB / 17.92 kB gzip), `index-B7fZQ_ge.css` (47.27 kB / 13.28 kB gzip), `map-CmbhoiVt.js` (297.15 kB / 90.87 kB gzip), `charts-D_PhhCV3.js` (415.90 kB / 112.13 kB gzip), `Simulation-AxhKr1ne.js` (14.26 kB / 5.49 kB gzip).
- `npm audit --omit=dev` and `npm audit`: **0 vulnerabilities** (0 info/low/moderate/high/critical).

### Live Deployment (Read-Only)
- `GET https://predictive-logistics-sih-26251.vercel.app`: HTTP **200** (`724 ms`, 864 B HTML).
- `GET https://predictive-logistics-sih-26251.vercel.app/api/health`:
  - Call 1: HTTP **429 Too Many Requests** (`156 ms`, transient edge/proxy response).
  - Call 2: HTTP **200** (~40 s total wake from cold Render instance). Payload reports `status: "ok"`, `database.connected: true`, `startup.status: "complete"`, `forecast_model.status: "statistical_selected"`, `shortage_model.status: "loaded"`, `build.git_sha: "a349ed3a457f7366325d2122f9cd6cb26797a05a"`, `api_version: "8.0.0"`.
  - Confirms live production still serves older `main` code, **not** `6520abf`.

## Limitations & Why Verdict Is "VERIFIED WITH LIMITATIONS"

1. Production runs older `main` code (`a349ed3a`), and DB hardening migrations `0005`/`0006` are not applied in production (owner-paused).
2. No real-world demand dataset exists; forecast accuracy is evaluated solely on synthetic/simulated series.
3. Playwright browser suites were not re-executed in this verification pass (no local nginx/app stack booted); `e2e_v6_security_workflows.py` was inspected and syntax-checked via `py_compile`.
4. `pip-audit` is not installed in the local Python 3.11 environment, so Python advisories were not re-queried against OSV in this session.
5. No multi-user concurrency load test was run; rate limits and lockouts remain per-process in memory.
6. No `LICENSE` file exists in the repository root (owner decision).
