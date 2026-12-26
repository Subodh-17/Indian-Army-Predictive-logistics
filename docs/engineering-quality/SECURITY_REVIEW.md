# Predictive Logistics: security review

Threats considered: a stranger on the public site, a signed-in user with the wrong role, a stolen page script, and an application account with too many database rights.

- Sign-in uses an HttpOnly cookie, and requests that change data are checked for their origin.
- Database row-level security and separate database roles are tested against a real PostgreSQL server.
- No secret was found in tracked files (pattern search; matches in tests are made-up values).
- 35 pinned Python packages were checked against the OSV database. One advisory applies: LightGBM 4.7.0 (GHSA-fhjh-xqqj-cjf5, crafted model files). The app never opens a model file from a user and does not use the affected SHAP function. No fixed version is published yet.
- npm audit: 0 known issues.

## Findings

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

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed. This was a code review with tests, not a penetration test. Nothing was attacked in production.
