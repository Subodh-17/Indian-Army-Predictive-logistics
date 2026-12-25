# Predictive Logistics: architecture review

React/Vite front end, FastAPI back end, PostgreSQL with PostGIS, offline model scripts in ml/.

**Good:** routers, services and repository are separate; files stay small; database rules live in the database.

**Weak:** the trained LightGBM model decides nothing, because it did not beat the statistical forecast. That is honest and documented, but it means the machine-learning part is an experiment, not a feature. The route score counts some factors twice, which is now documented.

## Findings

### L7. Database hardening is not applied in production (Medium, open)

- **Files:** database/migrations 0005 and 0006
- **Cause:** Applying them needs a production change, and that work is paused by the owner.
- **Status:** Nothing changed. Needs the owner's approval and a backup.

### L9. Rate limits count per server process (Low, open)

- **Files:** backend/app
- **Cause:** Counters live in memory.
- **Status:** Correct while there is one free instance. Move the counters to the database before adding a second.

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed.
