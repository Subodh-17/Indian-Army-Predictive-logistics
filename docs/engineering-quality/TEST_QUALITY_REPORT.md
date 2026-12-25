# Predictive Logistics: tests

| Suite | Result |
|---|---|
| Backend, real PostGIS database | 764 passed, 3 skipped (nginx not installed, roles already present, Windows link rights) |
| Offline model tests | 14 passed |
| Front end | 46 of 46, type check and build clean |
| Browser: workflows v8 | 56 of 56 |
| Browser: v7 / v71 | 5 of 5 / 14 of 14 |
| Browser: security workflows v6 | 73 passed, 1 failed, 1 skipped. The failure is the cookie's Secure flag, which is off in local development over http |

Not run: e2e_playwright.py, e2e_ui_enhancements.py and e2e_v4_polish.py. Load with many users at once was not tested.

## Tests added or changed for each fix

| No. | Fault | Check |
|---|---|---|
| L1 | Visitors could not try a simulation | backend/tests/test_api.py, tests/e2e/e2e_v6_security_workflows.py |
| L2 | Forecast was tested on data made with its own formula | backend/tests/test_forecasting.py |
| L3 | Anyone could make the server train a model | backend/tests/test_api.py |
| L4 | Session token was also sent in the answer body | backend/tests/test_auth_api.py |
| L5 | Unused interface panels | type check and build |
| L6 | Old reports and contradictions in docs | backend/tests/test_repo_hygiene.py |

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed.
