# Predictive Logistics: AI slop

**Before 31, after 23** (0 is clean, 100 is worst). AI slop means code, text or claims that add volume but no value.

| Part | Most possible | Before | After |
|---|---|---|---|
| Look and wording | 15 | 4 | 4 |
| Substance behind the claims | 25 | 6 | 4.5 |
| Code | 20 | 6 | 4 |
| Documents | 15 | 7 | 4 |
| Usefulness | 15 | 6 | 5 |
| Engineering habits | 10 | 2 | 1.5 |

## Findings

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

### L10. No licence (Medium, open)

- **Files:** repository root
- **Cause:** The owner has not chosen one.
- **Status:** Owner's decision.

Safety checks, validation, tests and useful documents were not removed to lower the score.

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed. The score is a judgement; allow about 7 points either way. Unused imports were found with ruff.
