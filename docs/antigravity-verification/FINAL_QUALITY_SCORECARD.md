# Final Quality Scorecard — Predictive Logistics

Independent rubric scoring without copying Claude's self-assessment.

| Dimension | Max | Claude Before (`c09c43c`) | Claude After (`6520abf`) | Antigravity (`6520abf`) | Antigravity (`audit/antigravity-excellence`) | Basis |
|---|---:|---:|---:|---:|---:|---|
| Functional correctness | 20 | 15.5 | 17.0 | 16.0 | **16.5** | Verified core flows on real PG 18.6 + PostGIS 3.6.2; fixed stale stress-eval artifact & holdout boundary peek (+0.5); no real demand data exists. |
| Security and privacy | 15 | 12.5 | 13.5 | 13.0 | **13.0** | Solid RBAC/CSRF/HttpOnly/Origin/scrypt/validation, zero secrets, 0 npm vulns; `0005`/`0006` still unapplied in prod, per-process rate limits, unpatched LightGBM advisory (low exposure), live prod on older `main`. |
| Reliability and fault tolerance | 15 | 12.0 | 12.5 | 12.0 | **12.0** | Strong local transaction/cache/readiness design; free Render host ~40 s cold wake + transient 429; no backups/load test. |
| Architecture and maintainability | 15 | 12.0 | 12.5 | 12.5 | **12.5** | Clean layering, small files (largest 562 lines), lazy-loaded frontend chunks, runtime `scikit-learn` removed; ML model remains preview-only. |
| Test quality and verification | 15 | 12.0 | 12.5 | 12.0 | **12.5** | 765/765 executed backend tests pass (2 skipped), 14/14 ML, 46/46 frontend; added drift guard, zero-peek, and edge-422 tests (+0.5); browser E2E not re-run in this pass. |
| Performance and resources | 10 | 8.0 | 8.5 | 8.5 | **8.5** | Verified 28 GET routes locally (`/api/forecast` 81.3 ms, `/api/forecast?horizon=30` 117.6 ms, `/api/simulation/preview` 7.4 ms, others ≤21.5 ms), W-5 PostGIS 2.9x speedup; ~40 s cold wake remains. |
| Simplicity (low AI slop) | 5 | 3.0 | 4.0 | 3.5 | **4.0** | History archive, dead code removal, and clean import pruning; restored from 3.5 after fixing stale artifact/doc drift (+0.5). |
| Documentation and operation | 5 | 3.0 | 3.5 | 3.0 | **3.5** | Reconciled `SECURITY_REVIEW.md`, `LIMITATIONS_AND_ASSUMPTIONS.md`, and `README.md` (+0.5); still missing `LICENSE` and backup/restore runbook. |
| **Total** | **100** | **78.0** | **84.0** | **80.5** | **82.5** | **-3.5 pts vs Claude self-score at `6520abf`; +2.0 pts after P2 upgrades.** |

## AI-Slop Score (0–100, lower is better)

| Sub-category | Max | Claude Before | Claude After | Antigravity (`6520abf`) | Antigravity (`audit/antigravity-excellence`) |
|---|---:|---:|---:|---:|---:|
| Look and wording | 15 | 4.0 | 4.0 | 4.0 | 4.0 |
| Substance behind claims | 25 | 6.0 | 4.5 | 6.0 | 4.0 |
| Code | 20 | 6.0 | 4.0 | 4.0 | 3.5 |
| Documents | 15 | 7.0 | 4.0 | 5.0 | 4.0 |
| Usefulness | 15 | 6.0 | 5.0 | 5.0 | 5.0 |
| Engineering habits | 10 | 2.0 | 1.5 | 2.0 | 1.5 |
| **Total (lower better)** | **100** | **31.0** | **23.0** | **26.0** | **22.0** |

## Final Verdict

**VERIFIED WITH LIMITATIONS** — `fix/engineering-excellence` @ `6520abf` has no P0/P1 regressions and delivers worthwhile engineering upgrades; `audit/antigravity-excellence` closes all 4 confirmed P2 defects (stale stress-eval artifact/docs, holdout boundary peek, capped E2E run-count assertion, stale security doc statements) plus extra 422 edge-case tests. Remaining blockers to full production excellence are owner-controlled (merging/deploying to Render & Vercel, applying `0005`/`0006`, adding a `LICENSE`, real-world demand validation, and multi-user load testing).
