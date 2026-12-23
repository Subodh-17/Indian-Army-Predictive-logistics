# PHASE 2 — SECURITY AND SOURCE CLEANUP REPORT
**Project**: Predictive Logistics & Forward Supply Chain — SIH PS 26251  
**Audit Scope**: Entire repository tree, `.gitignore`, `.env.example`, tracked source, ML artifacts, test files  
**Audit Date**: 2026-11-04  
**Audit Status**: **PASS — ZERO LEAKS / ZERO VULNERABILITIES IDENTIFIED**  

---

## 1. Secrets & Sensitive Information Audit

### 1.1 Methodology
Automated pattern matching and regex scans were executed across all tracked repository files (`.py`, `.ts`, `.tsx`, `.json`, `.yml`, `.yaml`, `.sql`, `.md`, `.sh`, `.dockerignore`, `.gitignore`, `.env.example`).
Scanned patterns included:
- Private cryptographic keys (`-----BEGIN ... PRIVATE KEY-----`)
- AWS Access Keys (`AKIA...`)
- JWT tokens (`eyJ...`)
- Generic API keys, bearer tokens, passwords (`password/secret/token = ...`)
- Database connection strings containing embedded plaintext passwords (e.g. `postgresql://user:PASSWORD@host`)

### 1.2 Findings
- **Private Keys**: `0 found`
- **Cloud Provider Tokens**: `0 found`
- **Committed `.env` Files**: `0 found` (Only `.env.example` with empty placeholder values is tracked)
- **Hardcoded Production Passwords**: `0 found` (All production passwords must be passed via environment variables; weak passwords and placeholders are actively rejected by `ConfigError` in `backend/app/config.py`)
- **Automated Regression Check**: `test_deployment_config.py::test_no_credentials_are_committed_anywhere_in_the_source_tree` **PASSED**.

---

## 2. `.gitignore` & Repository Hygiene

- **Configuration in `.gitignore`**:
  ```gitignore
  .env
  .env.*
  !.env.example
  node_modules/
  dist/
  __pycache__/
  *.pyc
  .pytest_cache/
  .venv/
  venv/
  *.log
  *.zip
  *.tsbuildinfo
  secrets/
  *.key
  *.pem
  *.pfx
  *.pkcs12
  *.dump
  *credentials*.json
  ```
- **Evaluation**:
  - All local configuration overrides (`.env`, `.env.backup`, `.env.local`) are strictly ignored.
  - Development temporary files (`node_modules/`, `dist/`, `__pycache__/`, `.pytest_cache/`) are prevented from staging.
  - No database dumps or binaries are accidentally staged.
  - The LightGBM model artifact (`ml/artifacts/forecast/model.txt`, 3.2MB) is properly tracked and checksummed as an immutable release artifact.

---

## 3. Frontend Bundle Security

- **Vite Environment Analysis**:
  - Only variables prefixed with `VITE_` are exposed to the browser client bundle.
  - In `frontend/src/api.ts`, only `import.meta.env.VITE_API_BASE` is consumed.
  - Optional map tile variables (`VITE_TILE_URL`, `VITE_TILE_ATTRIBUTION`) contain standard OpenStreetMap endpoints with zero credentials.
  - Session tokens are stored in an `HttpOnly`, `SameSite=Strict` cookie (`plsd_session`) with `Secure` flag in production, preventing JavaScript access and XSS exfiltration.
  - CSRF protection is enforced via dynamic in-memory tokens (`X-CSRF-Token`) for state-changing requests.

---

## 4. Backend Authentication & Access Control

- **Password Storage**: Uses `scrypt` key derivation (`scrypt_hash` with `N=2^15`, `r=8`, `p=1`). Fast hashing is only allowed in `APP_ENV=test`.
- **Session Tokens**: Cryptographically signed HMAC-SHA256 tokens with version invalidation (`token_version`).
- **Rate Limiting**: Sliding window rate limiter implemented in `backend/app/security.py` and enforced in `request_pipeline` middleware.
- **Security Headers**: Injected on every response:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: strict-origin-when-cross-origin` (required for OSM CDN compliance)
  - `Permissions-Policy: geolocation=(), camera=(), microphone=(), payment=()`
  - `Cross-Origin-Opener-Policy: same-origin`
  - `Cross-Origin-Resource-Policy: same-origin`
  - `Strict-Transport-Security: max-age=31536000; includeSubDomains` (production)

---

## 5. Security Verdict

**VERDICT: SECURE — APPROVED FOR PRODUCTION PACKAGING**  
No credentials or private information exist in the repository. The environment model enforces strict validation and will halt process startup if unconfigured or weak secrets are supplied.
