# Phase 10 — Production Readiness & Deployment Checklist

Last audited: 2026-12-20 at commit `254afea`.

## Verified Automatically
- [x] **GitHub Actions CI**: Passing on `430a09f`, `e257fa5`, and `254afea` ([latest run](https://github.com/SiegingPrism/Attendance-System/actions/runs/50652156490)).
- [x] **Frontend build & lint**: `npm run build` passed (`built in 456ms`); `npm run lint` passed with `0 errors` (`66 warnings`).
- [x] **Live Supabase PostgreSQL security**: `56` tables in `public`, `0` grants to `anon`/`authenticated`, `0` tables with RLS disabled.
- [x] **Guardian verification token exposure check**: Live `public.guardian_verifications` checked (`pending=0`, `verified=0`). Student `GET /api/state` uses an explicit channel allowlist blocking `GUARDIAN_VERIFY`, `PARENT_COMMUNICATION`, `MONTHLY_REPORT`, and `FACULTY_LEAVE_STATUS`.
- [x] **Dependency completeness**: `python-multipart>=0.0.9` declared in `backend/requirements.txt`.
- [x] **Privacy & authorization hardening**:
  - Private document storage enforces consent, magic-byte validation, linked-entity validation, verified deletion (`502` on unconfirmed removal), scoped retention cleanup, and unconditional background cleanup worker.
  - Granular permissions (`documents.view`, `documents.manage`, `reports.view`, `classes.manage`, `settings.manage`) enforced across document management, examination results, revaluations, and monthly reports.
  - Published results are immutable through ordinary status updates; editing approved marks resets status to `DRAFT`; rejected revaluations cannot modify marks.
  - Automated monthly reports execute via the background worker, require admin approval before distribution, deliver strictly to verified guardian emails, and propagate delivery outcomes back to `monthly_report_deliveries` for retry.

## Manual Infrastructure Steps Required Before Live Launch
- [ ] **Private Supabase Storage**:
  1. Create a **private** bucket named `attendpulse-private-docs` in Supabase Storage (disable public access).
  2. Set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `SUPABASE_STORAGE_BUCKET=attendpulse-private-docs` in Render / production env.
  3. Run a disposable PDF upload → authenticated download → delete check and confirm the file is gone from the bucket.
- [ ] **Live SMTP / Webhook delivery**:
  1. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` (or `ALERT_WEBHOOK_URL`) in production env.
  2. Send a guardian verification email to a test inbox, confirm ownership, approve a draft monthly report, and verify delivery and retry.
- [ ] **Error Monitoring**:
  1. Set `SENTRY_DSN` in production env and confirm a test event arrives in Sentry.
- [ ] **PostgreSQL Backup & Restore Drill**:
  1. Run `pg_dump "$DATABASE_URL" -Fc -f backup.dump`.
  2. Restore into a disposable database with `pg_restore --clean --if-exists -d "$SCRATCH_URL" backup.dump`.
  3. Verify row counts for `users`, `institutions`, `students`, `faculty`, `enrollments`, `sessions`, `records`, and `documents`.
- [ ] **Interactive Browser E2E Walkthrough**:
  - Test Student, Faculty, HOD, Admin, Super Admin, and Parent Portal flows at desktop and mobile widths, including offline roll-call sync and PWA install.
