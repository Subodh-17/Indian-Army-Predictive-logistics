# Task Prompt: Principal Engineering and Product Design Audit

**Issued:** 2026-12-09
**Repository:** `Subodh-17/Indian-Army-Predictive-logistics`. The git remote currently resolves to `Subodh-17/Predictive_Logistics_SIH_26251`; see `PROJECT_CONTEXT.md` §1.
**Roles assumed:** principal software architect, senior product designer, backend engineer, security reviewer.

## Objective

Carry out an evidence-based audit of the whole system and prepare an implementation programme that can start today.

## Scope

1. Product UX and visual design, across every frontend route.
2. Frontend architecture, component quality, accessibility and performance.
3. FastAPI backend: API contracts, validation, error handling and concurrency.
4. PostgreSQL/PostGIS: schema, queries, indexing and transaction safety.
5. Authentication, authorization, RLS, CSRF, CORS and security boundaries.
6. Render and Vercel: deployment, health checks, reliability and observability.
7. Domain workflows: GIS, forecasting, inventory, simulation and analytics.

## Design requirements

The product must feel like a professionally designed logistics command-and-control system, not a generic AI-generated SaaS dashboard. The design must define:

- user roles and primary workflows;
- information architecture and navigation;
- typography, spacing, colour and component standards;
- dashboard hierarchy and data density;
- map and geospatial interaction standards;
- loading, empty, stale, offline and degraded states;
- desktop, tablet and mobile behaviour.

Avoid gradient cards, meaningless metrics, excess decoration, repetitive layouts and fabricated data.

## Engineering rules (binding)

- Inspect existing code before proposing changes.
- Do not rewrite functioning modules without evidence.
- Preserve API compatibility unless a change is justified.
- Preserve local work and existing branches.
- Never expose secrets.
- Never run production migrations or modify production credentials.
- Never deploy without separate authorization.
- Never claim tests pass without actually running them.

## Deliverables

| File | Purpose |
|---|---|
| `PROJECT_CONTEXT.md` | System, environment and repository facts as observed today |
| `TASK_PROMPT.md` | This brief |
| `PROGRESS.md` | What was done, what was verified, what remains |
| `docs/audits/MASTER_ENGINEERING_AUDIT.md` | Ranked findings (severity, impact, effort, dependency), each marked as verified, hypothesis or operator decision |
| `docs/design/PRODUCT_DESIGN_SPEC.md` | Roles, workflows, information architecture, visual system, map standards, states, responsive behaviour |
| `docs/architecture/TARGET_ARCHITECTURE.md` | Target frontend, backend, data, security and deployment architecture, with migration steps |
| `docs/quality/ACCEPTANCE_CRITERIA.md` | Testable acceptance criteria for every work item in today's programme |

Every finding is ranked by severity, impact, effort and dependency, and today's implementation sequence is ordered to match. Verified findings, hypotheses and decisions needing operator approval are kept clearly separate.
