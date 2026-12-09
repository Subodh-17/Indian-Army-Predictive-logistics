# PHASE 5 — DATABASE AND GEOSPATIAL READINESS REPORT
**Project**: Predictive Logistics & Forward Supply Chain — SIH PS 26251  
**Database**: PostgreSQL 16+ with PostGIS 3.4+  
**ORM / Driver**: SQLAlchemy 2.0+ / Psycopg 3  
**Audit Date**: 2026-11-04  
**Verdict**: **PASS — FULLY VERIFIED & GEOSPATIALLY SECURE**  

---

## 1. PostGIS Extensions & Coordinate Systems

- **Required Extension**: `postgis` (`CREATE EXTENSION IF NOT EXISTS postgis;`).
- **Spatial Reference System**: WGS84 (EPSG:4326).
- **Geometry Definitions**:
  - `locations.geom`: `geometry(Point, 4326) NOT NULL` (depots and forward positions).
  - `routes.geom`: `geometry(LineString, 4326) NOT NULL` (road polylines).
- **Spatial Indexing**:
  - GiST index `locations_geom_gix` ON `locations USING GIST (geom)`.
  - GiST index `routes_geom_gix` ON `routes USING GIST (geom)`.
- **Geodetic Spatial Computations**:
  - PostGIS function `ST_Length(geography(geom))` measures true spheroid geodesic distances in kilometers.
  - Used in `backend/app/repository.py::route_geo_lengths()` for real physical distance calculations.

---

## 2. Schema Migrations Audit

All migrations reside in `db/migrations/` and execute sequentially inside dedicated database transactions guarded by PostgreSQL advisory lock `7262026251`:

| Version | File | Purpose | Destruction Risk |
|---|---|---|---|
| **0001** | `0001_baseline.sql` | PostGIS extension, core supply chain tables (`supplies`, `locations`, `depots`, `vehicles`, `routes`, `terrain`, `weather`, `consumption`, `inventory`), spatial GiST indexes. | **NONE** (`IF NOT EXISTS`) |
| **0002** | `0002_auth_audit.sql` | User accounts, role-based access control, immutable security audit log (`audit_log`), simulation scenarios (`simulation_runs`), telemetry (`iot_events`). | **NONE** (`IF NOT EXISTS`) |
| **0003** | `0003_integrity.sql` | Integrity constraints, cascade rules, `alerts`, `priority_scores`, `allocations`, and `forecasts` table with historical confidence horizons. | **NONE** (`IF NOT EXISTS`) |
| **0004** | `0004_event_idempotency.sql` | Unique idempotency indexes on IoT sensor events preventing duplicate writes. | **NONE** (`IF NOT EXISTS`) |

### Non-Destructive Invariants
- Migrations never drop tables or columns in production.
- If a pre-existing database is detected without a migration table (V5 baseline), `backend/app/migrate.py` *adopts* the schema safely without altering records.
- The `reset_database()` utility function explicitly raises `MigrationError` if `APP_ENV=production` or if the database name does not match `(dev|test|ci|scratch)`.

---

## 3. Data Initialization & Cold-Start Strategy

- **Bootstrap Lifecycle**: Managed by `backend/app/bootstrap.py::initialise()`.
- **Illustrative Scenario Seeding**:
  - Script: `db/seed.sql` (278 KB fictional scenario dataset).
  - Condition: Triggered only when `AUTO_SEED_SCENARIO=1` AND scenario tables are completely empty.
  - Guard: If scenario tables are partially populated, seeding halts and raises `MigrationError` rather than overwriting existing records.
- **Background Startup Resilience**:
  - If PostgreSQL cold starts slowly during cloud deployment, `bootstrap.start_background_retry()` launches a non-blocking thread retrying every 5 seconds.
  - Health endpoint `/health` stays responsive (HTTP 200), while `/ready` returns HTTP 503 until PostgreSQL is fully online and migrations are complete.

---

## 4. Cloud Database Provisioning Specifications (Render PostgreSQL)

- **Engine**: Render Managed PostgreSQL (Plan: Free / Basic 256MB).
- **PostGIS Availability**: Render PostgreSQL provides PostGIS; `CREATE EXTENSION IF NOT EXISTS postgis;` in migration 0001 activates it automatically.
- **Connection Configuration**:
  - `DATABASE_URL`: Injected via Render Blueprint `fromDatabase: { name: logistics-db, property: connectionString }`.
  - Normalization: Automatically converts `postgres://` or `postgresql://` to `postgresql+psycopg://`.
- **Pool Sizing**:
  - 5 connections pooled with 5 max overflow; statement timeout 30s; transaction timeout 60s. Fits easily within 50–100 connection limits of entry-tier cloud PostgreSQL instances.
