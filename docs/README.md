# Documentation Index

Start with the root [`README.md`](../README.md) for quickstart and project overview. All historical audit trails and phase reports are preserved under [`history/`](history/) without deletion.

## Active Architecture & Runbooks

| Document | Purpose |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | System architecture, components, and data flow |
| [`CONFIGURATION.md`](CONFIGURATION.md) | Environment variables and configuration reference |
| [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md) | Database tables, API fields, and domain definitions |
| [`DEPENDENCIES.md`](DEPENDENCIES.md) | Runtime and development dependency notes |
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | Local, Render, and Vercel deployment runbook |
| [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | Common operational issues and recovery steps |
| [`LIMITATIONS_AND_ASSUMPTIONS.md`](LIMITATIONS_AND_ASSUMPTIONS.md) | Known limits, synthetic scenario boundaries, and assumptions |
| [`ML_EVALUATION_REPORT.md`](ML_EVALUATION_REPORT.md) | Forecasting model evaluation metrics and methodology |
| [`SHORTAGE_MODEL_DECISION.md`](SHORTAGE_MODEL_DECISION.md) | Why the shortage-onset model is decoupled from inventory status |
| [`CHANGES_V7.md`](CHANGES_V7.md) | Changes from V6 to V7 |

## Security & Verification Reports

| Document | Purpose |
|---|---|
| [`SECURITY_REVIEW.md`](SECURITY_REVIEW.md) | V7.1 security review findings and mitigations |
| [`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) | V7.1 verification summary |
| [`antigravity-verification/`](antigravity-verification/) | Independent verification, regression/security report, change audit, upgrade report, and quality scorecard (5 docs) |
| [`engineering-quality/`](engineering-quality/) | Baseline, AI-slop, architecture, performance, security, test quality, and final quality reports (7 docs) |

## Archived Audit Trails & Phase Reports (`history/`)

See [`history/README.md`](history/README.md) for historical context.

- **Audits & Specs (`history/audits/`, `history/architecture/`, `history/design/`, `history/quality/`)**
  - `TARGET_ARCHITECTURE.md`, `PRODUCT_DESIGN_SPEC.md`, `ACCEPTANCE_CRITERIA.md`
  - `MASTER_ENGINEERING_AUDIT.md`, `PROGRESS.md`, `PROJECT_CONTEXT.md`, `TASK_PROMPT.md`, `UI_UX_VISUAL_QA_REPORT.md`
- **Release & Test Logs (`history/`)**
  - `CHANGES_V6.md`, `CHANGES_V7_1.md`, `TEST_RESULTS.md`, `V4_POLISH_NOTES.md`
  - `V7_2_CHANGELOG.md`, `V7_2_RELEASE_READINESS.md`, `V7_2_TEST_REPORT.md`, `V7_2_VISUAL_AUDIT.md`
  - `V8_0_CHANGELOG.md`, `V8_0_RELEASE_READINESS.md`, `V8_0_TEST_REPORT.md`, `V8_0_VISUAL_AUDIT.md`
- **Deployment Phase Reports (`history/reports/phases/`)**
  - `PHASE_0_REPOSITORY_AUDIT.md` through `PHASE_10_PRODUCTION_INTEGRATION_REPORT.md`
  - `FINAL_DEPLOYMENT_SUMMARY.md`, `FINAL_INDEPENDENT_RELEASE_AUDIT.md`

## E2E Script Matrix (`tests/e2e/`)

| Script | CI Status | Purpose |
|---|---|---|
| `common.py` | Library | Shared login, CSRF-aware API, preflight, `Reporter`, input/nav helpers, and user cleanup |
| `e2e_v6_security_workflows.py` | **CI (`security-e2e`)** | Auth, RBAC, user admin, session revocation, terminology, cookies, CSP, axe-core |
| `e2e_v8_operations.py` | **CI (`security-e2e`)** | Operations UI vs API parity, outage recovery, contrast, responsive viewports, dialogs |
| `e2e_sih_acceptance.py` | **CI (`security-e2e`)** | End-to-end SIH 26251 acceptance journey |
| `e2e_v71_gis_resilience.py` | Manual / regression | Blocked-corridor explanation, tile-failure degradation, focus & reload persistence |
| `e2e_v7_workflows.py` | Manual / regression | Saved-scenario comparison, operator RBAC, persistence across reload |
| `e2e_playwright.py` | Broken: waits for page content that has moved or gone. Use `e2e_v8_operations.py` | Historical V1–V3 Playwright checks |
| `e2e_ui_enhancements.py` | Broken: waits for page content that has moved or gone. Use `e2e_v8_operations.py` | Historical UI/UX enhancement pass checks |
| `e2e_v4_polish.py` | Broken: waits for page content that has moved or gone. Use `e2e_v8_operations.py` | Historical V4 polish pass checks |
