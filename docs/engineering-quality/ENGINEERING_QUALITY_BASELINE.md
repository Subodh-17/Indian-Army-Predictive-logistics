# Predictive Logistics: quality before the work

**78 of 100.** This is the newest code at the start (`c09c43c`), including open pull requests. The public main branch is older and has more faults.

| Dimension | Points | Score |
|---|---|---|
| Functional correctness | 20 | 15.5 |
| Security and privacy | 15 | 12.5 |
| Reliability and fault tolerance | 15 | 12 |
| Architecture and maintainability | 15 | 12 |
| Test quality and verification | 15 | 12 |
| Performance and resources | 10 | 8 |
| Simplicity (little AI slop) | 5 | 3 |
| Documentation and operation | 5 | 3 |

Points are given for behaviour that was seen to work, not because a test, document or library exists. Allow about 5 points either way.

## What was wrong

| No. | Severity | Finding | Files |
|---|---|---|---|
| L1 | Medium | Visitors could not try a simulation | backend/app/routers/simulation.py, frontend/src/pages/Simulation.tsx |
| L2 | Medium | Forecast was tested on data made with its own formula | backend/app/services/forecasting.py, ml/stress_statistical_forecast.py |
| L3 | Medium | Anyone could make the server train a model | backend/app/services/challenger.py (removed), backend/app/routers/forecast.py |
| L4 | Low | Session token was also sent in the answer body | backend/app/auth.py |
| L5 | Low | Unused interface panels | frontend/src/components/Panels.tsx |
| L6 | Medium | Old reports and contradictions in docs | docs/ |
| L7 | Medium | Database hardening is not applied in production | database/migrations 0005 and 0006 |
| L8 | Low | Stock typed in by a person is stored as "simulated" | database schema, CHECK (simulated) |
| L9 | Low | Rate limits count per server process | backend/app |
| L10 | Medium | No licence | repository root |

Causes and results are in the [final report](ENGINEERING_QUALITY_FINAL_REPORT.md).

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed.
