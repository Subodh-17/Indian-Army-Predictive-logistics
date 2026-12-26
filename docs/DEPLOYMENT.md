# Deployment

**The live site uses Vercel + Render + Supabase: see [section 8](#8-hosted-release-vercel-render-supabase).** Sections 1 to 7 describe the self-hosted stack and were written for V7.1.

## Status at a glance (V7.1)
| Path | Status | Evidence / blocker |
|---|---|---|
| Local production-profile stack without containers (`scripts/local_stack.sh`): API `APP_ENV=production`, real nginx template, PostgreSQL/PostGIS, **same role design as Compose** (admin initialises roles + PostGIS with the real `db/init/10-roles.sh`; non-superuser owner migrates/seeds; API runs as a data-only role) | **executed** (fresh database, clean restart, outage recovery, browser suites, walkthrough) | `VERIFICATION_REPORT.md` |
| Docker image builds, `docker compose up`, container health checks, persistence across `docker compose down/up` | **blocked, not executed** | no `docker`/`podman` binary in the verification environment, and `registry-1.docker.io`, `auth.docker.io` and `ghcr.io` are unreachable from it (HTTP 000), so the base images (`python:3.12-slim`, `node:22-alpine`, `nginxinc/nginx-unprivileged`, `postgis/postgis`) cannot be pulled. Exact commands for a Docker host are in section 1. |
| `docker-compose.yml` against the compose-spec JSON schema | **executed (static)** | `check-jsonschema --builtin-schema vendor.compose-spec` -> ok |
| Dockerfiles linted | **executed (static)** | hadolint 2.12.0: frontend clean; backend one warning DL3008 (unpinned `libgomp1`), accepted |
| nginx template syntax | **executed (static)** | `nginx -t` in `test_deployment_config.py` |
| Render blueprint (`render.yaml`; not what the live site uses) | **audited statically, not deployed** | `render.yaml` parsed and checked by tests; no Render account/network |

## 1. Docker Compose (run these on a machine with Docker; none of this has been executed here)
```bash
python scripts/generate_env.py            # .env with random POSTGRES/OWNER_DB/APP_DB passwords, JWT secret, first-admin password (printed once)
docker compose config -q                  # validates the file and that required secrets are set
docker compose up --build -d              # db -> migrate (one-shot) -> backend -> frontend ; UI on http://localhost:8080
docker compose ps                         # expect: db healthy, migrate exited 0, backend healthy, frontend healthy
curl -fsS http://localhost:8080/api/health/ready      # {"status":"ready",...}
# sign in at http://localhost:8080 with the printed admin account, then:
docker compose exec -T backend python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/api/health/live').read())"
# persistence: users and saved scenarios must survive a restart
docker compose down && docker compose up -d && curl -fsS http://localhost:8080/api/health/ready
# restricted role check (must print: permission denied)
docker compose exec -T db psql -U plsd_app -d logistics -c "CREATE TABLE should_fail (i int)"
docker compose down -v                    # removes the data volume (destructive)
```
**Roles.** `plsd_admin` (the image's administrative user) is used only by the one-time init script `db/init/10-roles.sh`, which creates two non-superuser roles and the PostGIS extension: `plsd_owner` (owns the database; used only by the one-shot `migrate` service for `migrate`, `grant-app-role`, `seed-scenario`) and `plsd_app` (what the API connects as: data access only; the API holds no owner credentials; `AUTO_MIGRATE=0` makes it verify the schema version read-only). The init script runs only when the data volume is first created; to rotate a role password later, change `.env` and re-run `docker compose exec db sh /docker-entrypoint-initdb.d/10-roles.sh` (idempotent), then restart the services. Migrations run on every `up` (no-op when current); the scenario is loaded only into an empty database and never overwritten.

**Known unverified risks in the Compose path** (reasoned from the files, not observed): the `postgis/postgis` image's init-script environment handling, the nginx-unprivileged image's template rendering into `/etc/nginx/conf.d`, `read_only: true` with `tmpfs: /tmp`, and the `service_completed_successfully` ordering. All have a documented fallback: `docker compose logs <service>`.

## 2. Without Docker
Requirements: Python 3.12, Node 22 (>= 22.12 for Vite 7), PostgreSQL 16 + PostGIS 3.4, nginx.
```bash
pip install -r backend/requirements.txt && (cd frontend && npm ci && npm run build)
export APP_ENV=production JWT_SECRET=... CORS_ORIGINS=https://your.host        # docs/CONFIGURATION.md
export DATABASE_URL=postgresql+psycopg://plsd_app:...@host/logistics MIGRATION_DATABASE_URL=postgresql+psycopg://plsd_owner:...@host/logistics AUTO_MIGRATE=0
(cd backend && python -m app.cli check-config && python -m app.cli migrate && python -m app.cli grant-app-role plsd_app && python -m app.cli seed-scenario)   # release step
BOOTSTRAP_ADMIN_USERNAME=admin BOOTSTRAP_ADMIN_PASSWORD='<long password>' uvicorn app.main:app --host 127.0.0.1 --port 8000   # first start; run from backend/
```
Create the database, the two roles and `CREATE EXTENSION postgis` once, with an administrator (`db/init/10-roles.sh` shows exactly what to run). Serve `frontend/dist` and proxy `/api` with `frontend/nginx.conf.template` (variables `BACKEND_HOSTPORT`, `NGINX_LOCAL_RESOLVERS`, `TRUSTED_PROXY_CIDR`; `scripts/local_stack.sh` renders it). Terminate TLS in front: production cookies are `Secure`.

## 3. Reverse proxies and client addresses
**Supported topologies:**
* **Bundled nginx (`docker-compose.yml` / `render.yaml`):** `nginx` overwrites `X-Forwarded-For` with the peer IP and `TRUSTED_PROXY_HOPS=1` reads that single trusted hop (plus RFC 7239 `Forwarded` fallback if XFF is absent; malformed non-IP tokens fall back to the socket peer).
* **Vercel Edge Proxy -> Render API (`vercel.json`):** traffic crosses two proxies (Vercel edge + Render proxy), so set `TRUSTED_PROXY_HOPS=2` on the API service to resolve the client IP without trusting attacker-supplied left-hand `X-Forwarded-For` entries. For production database least-privilege hardening (`db/migrations/0005_production_least_privilege.sql`), run migrations out-of-band as owner, switch `DATABASE_URL` to `plsd_app`, and set `AUTO_MIGRATE=0`.

nginx overwrites `X-Forwarded-For` with the client address it sees and the API trusts exactly one hop (`TRUSTED_PROXY_HOPS=1`). If another proxy or cloud load balancer sits **in front of nginx**, set `TRUSTED_PROXY_CIDR` on the web container to that proxy's address range: nginx then takes the client address from `X-Forwarded-For` (only when the TCP peer is in the range, `real_ip_recursive on`). Without it every client shares the load balancer's address, so the per-address rate limits and sign-in lock-outs apply to everyone at once. Executed locally: with the peer listed, a request carrying `X-Forwarded-For: 203.0.113.7` was recorded in the audit log as `203.0.113.7`; with a different range listed the same header was ignored and the peer address was recorded. The correct range for a hosted platform was **not** verified.

## 4. Upgrading from V6/V7
Back up the database, then run the release step (`python -m app.cli migrate`; applies `0004_event_idempotency` if missing) and `grant-app-role` again. V7 -> V7.1 adds no migration. Existing users and data are kept. A V7 Compose volume has the single `logistics` superuser role and no `plsd_*` roles: create the two roles by running `db/init/10-roles.sh` with the superuser (it is idempotent), run the release step as `plsd_owner`, and switch `DATABASE_URL` to `plsd_app`; or dump/restore into a new V7.1 stack.

**Release order.** `lead_days` and `days_cover` can be `null` since this release. The web client before it cannot read that: its map page goes blank for a location without a usable route. Therefore:
* release the web client first, then the API;
* roll back the API first, then the web client. Do not roll back the web client alone;
* reload browser tabs that were opened before the release.

## 5. Render (audit only; nothing was deployed)
`render.yaml` defines a PostgreSQL database, a private service `api` (Docker, `backend/Dockerfile`) and a public Docker web service `web` (nginx + frontend). Audited against the real configuration:
| Item | Finding |
|---|---|
| Build/start commands, versions | Docker runtime: Python 3.12 and Node 22 come from the Dockerfiles; no separate Render build command is needed. |
| Database URL | Render's `connectionString` (`postgresql://...`) is accepted: V7.1 normalises `postgres://` and `postgresql://` to the psycopg 3 driver (tested). Password strength rules apply; Render-generated passwords are expected to pass (not verified). |
| Migration strategy | `AUTO_MIGRATE` is on by default, so the API migrates at start-up using the only role Render provides (the owner). **Least-privilege separation is therefore not in effect on Render by default**; to get it, create a second role by hand, run `grant-app-role`, and set `MIGRATION_DATABASE_URL` (owner) / `DATABASE_URL` (data-only) / `AUTO_MIGRATE=0`. |
| PostGIS | Migration 0001 runs `CREATE EXTENSION IF NOT EXISTS postgis`; whether Render's database user may do so was **not verified**. |
| Health checks | `web`: `/healthz` (nginx). `api`: `/api/health/ready`; whether Render honours health checks for private services was **not verified**. |
| Frontend API URL and CORS | The browser only talks to `web` (same origin); `/api` is proxied, so no cross-origin calls and no CORS needed, but `CORS_ORIGINS` is still required in production (set it to the public `https://...onrender.com` URL). |
| Cookies, HTTPS | Production cookies are `Secure`, SameSite=Strict: they work because users reach the app over Render's HTTPS on a single origin. |
| Proxy trust | See section 3: `TRUSTED_PROXY_CIDR` on `web` must be set to Render's proxy range (left unset in the blueprint: `sync: false`). |
| Secrets | `JWT_SECRET` is generated by Render; the first-admin variables are `sync: false` (enter once, remove afterwards). Nothing secret is in the archive. |
| Persistent storage | None needed by the services (stateless; database on Render Postgres). Model artefacts are baked into the image. |
| Resources | LightGBM needs roughly 300-400 MB of RAM in the API process (observed ~290 MB RSS locally); choose a plan accordingly. |
| Debug settings | API docs are off and debug features absent in production. |
Deployment checklist for a person with a Render account: create the Blueprint; set `CORS_ORIGINS`, the first-admin variables and `TRUSTED_PROXY_CIDR`; wait for `api` and `web` to be live; open the `web` URL; sign in; run the evaluator walkthrough against it; then remove `BOOTSTRAP_ADMIN_PASSWORD`.

## 6. Health, restart and recovery
`/api/health/live` (process), `/api/health/ready` (database + start-up complete; use for probes), `/api/health` (components), `/api/health/detail` (models, data coverage, counters; host name for administrators only). Executed in V7.1 (local stack, API as the data-only role): clean restart keeps users, data and saved scenario runs; with PostgreSQL stopped `ready` returns 503 and data endpoints a generic 503, and everything recovers when PostgreSQL returns, without restarting the API.

## 7. Not covered
Automatic backups (manual ones: section 8.6), TLS termination, log shipping, horizontal scaling (limits and lock-outs are per process), zero-downtime migrations.

## 8. Hosted release (Vercel, Render, Supabase)

| Part | Runs | Released by |
|---|---|---|
| Web client | Vercel, `vercel.json` (also forwards `/api/*` to Render, so the browser sees one origin) | automatically, on every merge to `main` |
| API | Render web service, `backend/Dockerfile`, context `.` | by hand; auto-deploy is off |
| Database | Supabase PostgreSQL 17 + PostGIS | by hand, with `python -m app.cli migrate` |

The API can lag behind the web client. The System page and the page footer show both commits (`web` and `api`).

### 8.1 Release the API without touching the database
Use this while the database is at schema `0004`. Migrations `0005` and `0006` only change roles, grants and row-level security; the API runs without them.

1. In Render, set `DEFER_HARDENING_MIGRATIONS=1`. **Do this before the deploy.** Without it the API either applies `0005` and `0006` by itself at start-up (`AUTO_MIGRATE` is on by default) or never becomes ready (`AUTO_MIGRATE=0`).
2. Check that these are set: `APP_ENV=production`, `DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS` (the exact web origin), `TRUSTED_PROXY_HOPS=2`. A missing or weak one stops the process with a message that lists every problem. `DATABASE_URL` needs `sslmode=verify-full&sslrootcert=/etc/secrets/<file>`, with the Supabase CA certificate added as a Render secret file.
3. Set the health check path to `/api/health/live`. Never use `/api/health/ready`: after a refused database login the API waits 180 s, longer than Render's restart limit.
4. Point the service at `main` and deploy the commit you want.
5. Verify (section 8.3).

### 8.2 Apply the database hardening later
Do this only with a restorable backup and a maintenance window.

1. Suspend the Render service.
2. As the owner: `MIGRATION_DATABASE_URL=<owner URL> python -m app.cli migrate`. This applies `0005` and `0006`.
3. Create the login role `plsd_app` with a random password (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`), then run `python -m app.cli grant-app-role plsd_app`.
4. In Render, change `DATABASE_URL` to `plsd_app`, set `AUTO_MIGRATE=0`, and remove `DEFER_HARDENING_MIGRATIONS`. Resume the service.
5. Verify (section 8.3), then sign in and save one simulation.

### 8.3 Verify
```bash
python scripts/smoke_test.py --url https://predictive-logistics-sih-26251.vercel.app --timeout 90
```
`HTTP 429` from a script means that the host's bot protection answered, not the application: open the site in a browser. The System page must show the same commit for `web` and `api`, and the dashboard must not show the "Compatibility mode" notice.

### 8.4 Roll back
* **API:** in Render, use "Rollback" on the previous deploy. The schema does not change in 8.1, so nothing else is needed.
* **Web client:** in Vercel, promote the previous deployment. Follow the release order in section 4: API first, then the web client.
* **Database hardening:** `db/rollback/rollback_0005_0006_safe.sql`; read its header first. It is tested in CI (`backend/tests/test_rollback_artifact.py`) and has never been run on the live database.

### 8.5 Monitoring and what to expect
* `.github/workflows/uptime.yml` checks the site, the API and the database every six hours; GitHub e-mails a failed run. A run is green only when all three were verified. A failed run says `DOWN` (a real failure) or `INCONCLUSIVE` (only HTTP 429 answers, so the health is unknown; run it again or open the site in a browser).
* `/api/health` reports the database, start-up and both models. Signed-in users see error counters and the schema version on the System page. Render keeps the structured request log.
* If the database is briefly unreachable, the API answers 503 and recovers by itself. The web client says what is unavailable and offers a retry.
* Render's free plan stops the API after about 15 minutes without traffic. The next visitor waits up to a minute. There is one instance and no failover, so expect short outages at each deploy.

### 8.6 Back up and restore
The free Supabase plan makes no backups, so take one before every database change. `pg_dump` must be version 17 or newer. `$OWNER_URL` is the owner's direct or session-pooler address, not the transaction pooler (port 6543).
```bash
pg_dump --format=custom --no-owner --schema=public --schema=app_internal --file=logistics.dump "$OWNER_URL"
```
The file holds password hashes and the audit log: keep it private and out of Git. A backup counts only after a test restore into an empty database that is not the live one:
```bash
psql "$TEST_URL" -c 'CREATE EXTENSION postgis'
pg_restore --list logistics.dump | grep -vE ' SCHEMA - public | COMMENT - SCHEMA public ' > logistics.list
pg_restore --exit-on-error --no-owner --use-list=logistics.list --dbname="$TEST_URL" logistics.dump
```
Without the edited list the restore stops at "schema public already exists". The roles named in the grants (`plsd_*`) must exist on the target; migration `0005` creates them. Tried on 2026-12-26 on a local PostgreSQL 18: with the example scenario at schema `0006` all 18 tables had identical content after the restore; at schema `0004`, without data, the same tables, indexes and policies came back. One thing is not carried over: the policy that `0006` puts on `spatial_ref_sys`, the public reference table of PostGIS. It was not run against Supabase.
