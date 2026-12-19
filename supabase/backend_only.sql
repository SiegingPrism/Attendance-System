-- Apply as the owner after provisioning the dedicated backend role.
-- The API uses PostgreSQL directly. Browser roles need no table grants.
BEGIN;
REVOKE ALL PRIVILEGES ON TABLE
  public.users,
  public.institutions,
  public.auth_tokens,
  public.departments,
  public.subjects,
  public.faculty,
  public.students,
  public.face_profiles,
  public.classes,
  public.enrollments,
  public.sessions,
  public.records,
  public.correction_requests,
  public.leave_applications,
  public.academic_events,
  public.extra_classes,
  public.announcements,
  public.settings,
  public.notifications,
  public.audit_logs,
  public.substitutions,
  public.parent_tokens,
  public.academic_terms,
  public.cancelled_lectures,
  public.lecture_overrides,
  public.enrollment_suspensions,
  public.enrollment_periods,
  public.custom_roles,
  public.institution_memberships,
  public.institution_invites,
  public.import_batches,
  public.attendance_policies
FROM PUBLIC, anon, authenticated;
COMMIT;
