# AttendPulse production deployment

Serve the built React application and FastAPI together behind HTTPS. The browser uses the same origin for /api requests. Use a private PostgreSQL connection from the backend. Keep credentials out of Git, Vite variables and build logs.

## Prepare the database

1. Use a separate production database. Back up existing data and grants. Test restoration on a disposable project first. Do not run the development server against production. Development startup can create tables and demo accounts.
2. Apply supabase/schema.sql as the schema owner in the public schema. Review existing tables for schema drift. CREATE TABLE IF NOT EXISTS does not migrate older columns.
3. Grant a dedicated backend login schema usage and SELECT, INSERT, UPDATE and DELETE on the 18 application tables only. Use a strong unique password, no DDL privileges and no browser access. If row-level security is enabled, provision policies for the backend role and verify reads and writes as that role.
4. On Supabase, review supabase/backend_only.sql before applying it as owner. It revokes direct table privileges from PUBLIC, anon and authenticated. Check for other applications relying on those grants first. Disable the Data API if unused. Audit any exposed views and functions separately. Recheck grants after migrations.
5. Provision a real administrator through a trusted database administrator. Generate the password hash from the backend directory with the following command, then insert it using a parameterized private database session along with a unique id, name, email, ADMIN role and UTC created_at. Never store the plaintext password in SQL. For existing installations, remove demo accounts or rotate their passwords and revoke old sessions before opening access.

```sh
python -c 'from getpass import getpass; from app.security import hash_password; print(hash_password(getpass()))'
```

## Build and start

Use Node 24 and Python 3.12 in a virtual environment. Run from the repository root.

```sh
npm ci
npm run build
python -m pip install -r backend/requirements.txt
python backend/check_database.py
./backend/start-production.sh
```

Set environment variables in the host's secret manager before running the database check or launcher.

- DATABASE_URL uses the Supabase Session Pooler connection URI with TLS enabled. Use the backend account and URL-encode special characters in its password.
- APP_SECRET should contain at least 32 random bytes, generated once and shared by all instances.
- PORT defaults to 8000. Restrict ingress to the TLS reverse proxy. Set HOST=127.0.0.1 for a local proxy.
- The launcher sets APP_ENV=production and COOKIE_SECURE=1. Leave CORS_ORIGINS empty and VITE_API_URL unset for same-origin hosting.

The launcher checks table presence and record count, skips automatic schema changes and seeding, and disables demo reset and demo passwords. For a dedicated demo database only, run `python backend/check_database.py --seed` to check all expected attendance IDs. This read-only check does not modify or resume a seed job.

## Before opening access

- Verify GET /api/health returns 200 and test admin, student and faculty sign-in over HTTPS. Confirm sign-out and role restrictions. Set request limits and shared login throttling at the proxy. In-process limits do not span workers.
- Test enrollment on one device and faculty verification on another using consenting participants. Check unknown faces, mixed captures and poor lighting. Review attendance manually during the pilot. Client-supplied landmarks cannot prove trusted camera capture. Offer a non-biometric alternative, restrict access and define deletion and retention rules.
- Monitor database connections, latency and failed requests. Keep logs free of photos, session tokens and biometric vectors.
- Keep the previous release and a verified database backup. On failure, stop traffic, restore the previous compatible release and review schema and grant changes separately. Never use demo reset for rollback.
