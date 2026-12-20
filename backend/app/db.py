"""Database storage: SQLite (default local) and PostgreSQL / Supabase support."""
from __future__ import annotations

import json
import queue
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

from .config import PROJECT_DIR, settings

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - optional until psycopg[binary] is installed
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]

DEFAULT_INSTITUTION_ID = "inst-default"

SCHEMA = """
CREATE TABLE IF NOT EXISTS institutions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE COLLATE NOCASE,
    institution_type TEXT NOT NULL DEFAULT 'COLLEGE' CHECK (institution_type IN ('SCHOOL','COLLEGE')),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('PENDING','ACTIVE','SUSPENDED')),
    plan TEXT NOT NULL DEFAULT 'PROFESSIONAL',
    address TEXT DEFAULT '',
    primary_color TEXT DEFAULT '#2563eb',
    logo_url TEXT DEFAULT '',
    timezone TEXT DEFAULT 'UTC',
    min_attendance_threshold REAL NOT NULL DEFAULT 0.75,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE,
    role TEXT NOT NULL CHECK (role IN ('STUDENT','FACULTY','ADMIN','SUPER_ADMIN')),
    avatar TEXT,
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    institution_id TEXT NOT NULL DEFAULT 'inst-default',
    custom_role_id TEXT,
    totp_secret TEXT,
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    UNIQUE (institution_id, email)
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    active_institution_id TEXT
);

CREATE TABLE IF NOT EXISTS departments (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subjects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    code TEXT NOT NULL,
    credits INTEGER NOT NULL DEFAULT 3,
    department_id TEXT,
    semester INTEGER,
    syllabus TEXT
);

CREATE TABLE IF NOT EXISTS faculty (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    department_id TEXT,
    employee_id TEXT NOT NULL COLLATE NOCASE,
    designation TEXT NOT NULL DEFAULT 'Assistant Professor',
    avatar TEXT,
    institution_id TEXT NOT NULL DEFAULT 'inst-default',
    UNIQUE (institution_id, employee_id),
    UNIQUE (institution_id, user_id)
);

CREATE TABLE IF NOT EXISTS students (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    enrollment_number TEXT NOT NULL COLLATE NOCASE,
    department_id TEXT,
    semester INTEGER NOT NULL,
    division TEXT NOT NULL,
    avatar TEXT,
    institution_id TEXT NOT NULL DEFAULT 'inst-default',
    UNIQUE (institution_id, enrollment_number),
    UNIQUE (institution_id, user_id)
);

-- Face embeddings: one row per student, several 128-D samples each.
CREATE TABLE IF NOT EXISTS face_profiles (
    student_id TEXT PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
    enrolled_at TEXT NOT NULL,
    enrolled_by TEXT,
    photo_url TEXT,
    descriptors TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS students_details (
    person_id TEXT PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
    institution_id TEXT NOT NULL,
    details TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS faculty_details (
    person_id TEXT PRIMARY KEY REFERENCES faculty(id) ON DELETE CASCADE,
    institution_id TEXT NOT NULL,
    details TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS classes (
    id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL,
    faculty_id TEXT NOT NULL DEFAULT '',
    semester INTEGER NOT NULL,
    division TEXT NOT NULL,
    room TEXT NOT NULL DEFAULT '',
    schedule_time TEXT NOT NULL DEFAULT '',
    day_of_week TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS enrollments (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    effective_from TEXT,
    effective_to TEXT,
    suspended_from TEXT,
    suspended_to TEXT,
    UNIQUE (student_id, class_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    faculty_id TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE','CLOSED')),
    topic TEXT,
    mode TEXT NOT NULL DEFAULT 'QR',
    require_location INTEGER NOT NULL DEFAULT 0,
    latitude REAL,
    longitude REAL,
    radius_m INTEGER,
    term_id TEXT,
    batch_id TEXT,
    component_type TEXT NOT NULL DEFAULT 'THEORY',
    session_type TEXT NOT NULL DEFAULT 'LECTURE'
);

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PRESENT','ABSENT','LATE','EXCUSED','HALF_DAY')),
    marked_at TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('QR','MANUAL','FACE')),
    confidence REAL,
    marked_by TEXT,
    face_distance REAL,
    liveness TEXT,
    UNIQUE (session_id, student_id)
);
CREATE INDEX IF NOT EXISTS idx_records_student ON records(student_id);
CREATE INDEX IF NOT EXISTS idx_records_class ON records(class_id);

CREATE TABLE IF NOT EXISTS correction_requests (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    student_name TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    session_id TEXT,
    class_id TEXT NOT NULL,
    subject_name TEXT NOT NULL,
    date TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    faculty_comment TEXT,
    reviewed_by TEXT,
    created_at TEXT NOT NULL,
    original_status TEXT,
    audit_log_id TEXT
);

CREATE TABLE IF NOT EXISTS leave_applications (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    student_name TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    leave_type TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    document_name TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING',
    faculty_comment TEXT,
    reviewed_by TEXT,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS academic_events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    type TEXT NOT NULL,
    affects_attendance INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS extra_classes (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    faculty_id TEXT NOT NULL,
    date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    room TEXT NOT NULL,
    topic TEXT NOT NULL,
    reason TEXT NOT NULL,
    is_conducted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS announcements (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    date TEXT NOT NULL,
    category TEXT NOT NULL,
    author TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Outbox of attendance warning notices (email is sent when SMTP is configured).
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL,
    recipient TEXT NOT NULL,
    channel TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    created_at TEXT NOT NULL,
    claimed_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    actor_name TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    student_id TEXT,
    session_id TEXT,
    class_id TEXT,
    old_status TEXT,
    new_status TEXT,
    reason TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS substitutions (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    original_faculty_id TEXT NOT NULL,
    substitute_faculty_id TEXT NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS parent_tokens (
    token_hash TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    label TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS academic_terms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE','CLOSED')),
    closed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cancelled_lectures (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    reason TEXT,
    cancelled_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (class_id, date)
);

CREATE TABLE IF NOT EXISTS lecture_overrides (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    original_date TEXT NOT NULL,
    original_schedule_time TEXT,
    original_room TEXT,
    status TEXT NOT NULL CHECK (status IN ('CANCELLED','RESCHEDULED')),
    new_date TEXT,
    new_schedule_time TEXT,
    new_room TEXT,
    reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (class_id, original_date)
);

CREATE TABLE IF NOT EXISTS enrollment_suspensions (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    suspended_from TEXT NOT NULL,
    suspended_to TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS enrollment_periods (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    effective_from TEXT NOT NULL,
    effective_to TEXT,
    created_at TEXT NOT NULL,
    institution_id TEXT NOT NULL DEFAULT 'inst-default'
);

CREATE TABLE IF NOT EXISTS custom_roles (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL DEFAULT 'inst-default',
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    base_role TEXT NOT NULL CHECK (base_role IN ('ADMIN','FACULTY','STUDENT')),
    permissions TEXT NOT NULL DEFAULT '[]',
    is_system INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (institution_id, name)
);

CREATE TABLE IF NOT EXISTS institution_memberships (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('STUDENT','FACULTY','ADMIN','SUPER_ADMIN')),
    custom_role_id TEXT,
    department_id TEXT,
    is_default INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','SUSPENDED')),
    created_at TEXT NOT NULL,
    UNIQUE (user_id, institution_id)
);

CREATE TABLE IF NOT EXISTS institution_invites (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    code TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role TEXT NOT NULL CHECK (role IN ('STUDENT','FACULTY','ADMIN')),
    custom_role_id TEXT,
    expires_at TEXT NOT NULL,
    max_uses INTEGER NOT NULL DEFAULT 25,
    uses_count INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_batches (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    created_ids TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    rolled_back_at TEXT
);

CREATE TABLE IF NOT EXISTS attendance_policies (
    institution_id TEXT PRIMARY KEY REFERENCES institutions(id) ON DELETE CASCADE,
    attendance_mode TEXT NOT NULL DEFAULT 'LECTURE' CHECK (attendance_mode IN ('LECTURE','PERIOD','DAILY')),
    allow_half_day INTEGER NOT NULL DEFAULT 0,
    half_day_credit REAL NOT NULL DEFAULT 0.5,
    late_grace_minutes INTEGER NOT NULL DEFAULT 10,
    late_credit REAL NOT NULL DEFAULT 1.0,
    excused_counts_as_present INTEGER NOT NULL DEFAULT 1,
    min_theory_threshold REAL NOT NULL DEFAULT 0.75,
    min_practical_threshold REAL NOT NULL DEFAULT 0.80,
    min_tutorial_threshold REAL NOT NULL DEFAULT 0.75,
    evaluate_components_independently INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cohort_assignments (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    department_id TEXT,
    term_id TEXT,
    semester INTEGER NOT NULL,
    division TEXT NOT NULL,
    faculty_id TEXT NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
    assignment_role TEXT NOT NULL CHECK (assignment_role IN ('CLASS_TEACHER','ACADEMIC_COORDINATOR')),
    effective_from TEXT,
    effective_to TEXT,
    ended_at TEXT,
    replaced_by_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS syllabus_topics (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    department_id TEXT,
    term_id TEXT,
    unit_number INTEGER NOT NULL DEFAULT 1,
    chapter TEXT NOT NULL,
    topic TEXT NOT NULL,
    planned_hours REAL NOT NULL DEFAULT 1.0,
    sequence_order INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lecture_progress (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL REFERENCES syllabus_topics(id) ON DELETE CASCADE,
    faculty_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('NOT_STARTED','IN_PROGRESS','COMPLETED')),
    duration_hours REAL NOT NULL DEFAULT 1.0,
    is_revision INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    homework TEXT,
    recorded_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, topic_id)
);

CREATE TABLE IF NOT EXISTS class_batches (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    term_id TEXT,
    name TEXT NOT NULL,
    batch_type TEXT NOT NULL DEFAULT 'PRACTICAL' CHECK (batch_type IN ('PRACTICAL','LAB','TUTORIAL','WORKSHOP')),
    faculty_id TEXT,
    room TEXT DEFAULT '',
    day_of_week TEXT DEFAULT '',
    schedule_time TEXT DEFAULT '',
    duration_hours REAL NOT NULL DEFAULT 2.0,
    capacity INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batch_memberships (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL REFERENCES class_batches(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    effective_from TEXT,
    effective_to TEXT,
    UNIQUE (batch_id, student_id)
);

CREATE TABLE IF NOT EXISTS batch_experiments (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    batch_id TEXT REFERENCES class_batches(id) ON DELETE CASCADE,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    experiment_number INTEGER NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','COMPLETED')),
    conducted_date TEXT,
    notes TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exams (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    term_id TEXT,
    name TEXT NOT NULL,
    exam_type TEXT NOT NULL CHECK (exam_type IN ('MIDTERM','PRACTICAL','INTERNAL','FINAL','SUPPLEMENTARY')),
    exam_date TEXT,
    cutoff_date TEXT,
    min_overall_threshold REAL NOT NULL DEFAULT 0.75,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','FROZEN','PUBLISHED')),
    frozen_at TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS condonation_requests (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    exam_id TEXT REFERENCES exams(id) ON DELETE SET NULL,
    term_id TEXT,
    reason TEXT NOT NULL,
    document_name TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','RECOMMENDED','APPROVED','REJECTED')),
    faculty_recommendation TEXT,
    admin_comment TEXT,
    reviewed_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eligibility_decisions (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    exam_id TEXT NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    conducted INTEGER NOT NULL,
    attended_credit REAL NOT NULL,
    raw_ratio REAL,
    display_pct REAL,
    classes_needed INTEGER NOT NULL DEFAULT 0,
    decision TEXT NOT NULL CHECK (decision IN ('ELIGIBLE','SHORTAGE','PENDING_REVIEW','CONDONED','DETAINED','NO_RECORDS')),
    reason TEXT,
    decided_by TEXT,
    decided_at TEXT,
    student_name TEXT,
    roll_number TEXT,
    enrollment_number TEXT,
    semester INTEGER,
    division TEXT,
    department_name TEXT,
    UNIQUE (exam_id, student_id)
);

CREATE TABLE IF NOT EXISTS faculty_leave_requests (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    faculty_id TEXT NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
    leave_type TEXT NOT NULL CHECK (leave_type IN ('CASUAL','MEDICAL','ACADEMIC','EMERGENCY','OTHER')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED')),
    admin_comment TEXT,
    reviewed_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Phase 9.7: Student & Faculty Document Management (privacy-first)
CREATE TABLE IF NOT EXISTS document_requirements (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    owner_type TEXT NOT NULL CHECK (owner_type IN ('STUDENT','FACULTY')),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL CHECK (category IN ('ADMISSION','EMPLOYMENT','IDENTITY','MEDICAL','LEAVE','CONDONATION','OTHER')),
    is_required INTEGER NOT NULL DEFAULT 1,
    expires INTEGER NOT NULL DEFAULT 0,
    retention_days INTEGER,
    is_sensitive INTEGER NOT NULL DEFAULT 0,
    requires_consent INTEGER NOT NULL DEFAULT 0,
    allowed_mime_types TEXT NOT NULL DEFAULT 'application/pdf,image/jpeg,image/png,image/webp',
    max_size_mb INTEGER NOT NULL DEFAULT 5,
    created_at TEXT NOT NULL,
    UNIQUE (institution_id, owner_type, code)
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    requirement_id TEXT,
    owner_type TEXT NOT NULL CHECK (owner_type IN ('STUDENT','FACULTY')),
    owner_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('ADMISSION','EMPLOYMENT','IDENTITY','MEDICAL','LEAVE','CONDONATION','OTHER')),
    title TEXT NOT NULL,
    file_name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    storage_backend TEXT NOT NULL CHECK (storage_backend IN ('PRIVATE_LOCAL','SUPABASE_PRIVATE')),
    storage_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','VERIFIED','REJECTED','EXPIRED')),
    reviewer_id TEXT,
    review_comment TEXT,
    reviewed_at TEXT,
    expires_at TEXT,
    retention_until TEXT,
    consent_given INTEGER NOT NULL DEFAULT 0,
    consent_by TEXT,
    consent_at TEXT,
    is_sensitive INTEGER NOT NULL DEFAULT 0,
    linked_entity_type TEXT,
    linked_entity_id TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    previous_document_id TEXT,
    deleted_at TEXT,
    uploaded_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_access_logs (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('UPLOAD','VIEW','DOWNLOAD','VERIFY','REJECT','RESUBMIT','DELETE','CONSENT_UPDATE')),
    reason TEXT,
    created_at TEXT NOT NULL
);

-- Phase 9.8: Academic Performance & Examination Results
CREATE TABLE IF NOT EXISTS grading_scales (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    scale_type TEXT NOT NULL DEFAULT 'GPA_10' CHECK (scale_type IN ('GPA_10','GPA_4','PERCENTAGE')),
    bands_json TEXT NOT NULL,
    pass_percentage REAL NOT NULL DEFAULT 40.0,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_assessments (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    exam_id TEXT NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    term_id TEXT,
    internal_max REAL NOT NULL DEFAULT 0,
    external_max REAL NOT NULL DEFAULT 100,
    practical_max REAL NOT NULL DEFAULT 0,
    pass_percentage REAL NOT NULL DEFAULT 40.0,
    credits REAL NOT NULL DEFAULT 4.0,
    created_at TEXT NOT NULL,
    UNIQUE (institution_id, exam_id, subject_id)
);

CREATE TABLE IF NOT EXISTS exam_marks (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    assessment_id TEXT NOT NULL REFERENCES exam_assessments(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    internal_marks REAL NOT NULL DEFAULT 0,
    external_marks REAL NOT NULL DEFAULT 0,
    practical_marks REAL NOT NULL DEFAULT 0,
    total_marks REAL NOT NULL,
    max_marks REAL NOT NULL,
    percentage REAL NOT NULL,
    grade TEXT NOT NULL,
    grade_point REAL NOT NULL,
    is_pass INTEGER NOT NULL,
    is_absent INTEGER NOT NULL DEFAULT 0,
    is_supplementary INTEGER NOT NULL DEFAULT 0,
    entered_by TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (institution_id, assessment_id, student_id)
);

CREATE TABLE IF NOT EXISTS exam_results_status (
    exam_id TEXT PRIMARY KEY REFERENCES exams(id) ON DELETE CASCADE,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','APPROVED','PUBLISHED')),
    approved_by TEXT,
    approved_at TEXT,
    published_by TEXT,
    published_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revaluation_requests (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    mark_id TEXT NOT NULL REFERENCES exam_marks(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    request_type TEXT NOT NULL CHECK (request_type IN ('REVALUATION','SUPPLEMENTARY')),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED','COMPLETED')),
    revised_total REAL,
    admin_comment TEXT,
    reviewed_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Phase 9.9: Guardian Email Ownership Verification & Automated Monthly Reports
CREATE TABLE IF NOT EXISTS guardian_verifications (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    guardian_email TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','VERIFIED','REVOKED')),
    expires_at TEXT NOT NULL,
    verified_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS monthly_report_schedules (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    scope_key TEXT NOT NULL DEFAULT '__ALL__',
    department_id TEXT,
    day_of_month INTEGER NOT NULL DEFAULT 1,
    include_attendance INTEGER NOT NULL DEFAULT 1,
    include_marks INTEGER NOT NULL DEFAULT 1,
    include_workload INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    require_admin_approval INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (institution_id, scope_key)
);

CREATE TABLE IF NOT EXISTS monthly_report_batches (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    scope_key TEXT NOT NULL DEFAULT '__ALL__',
    department_id TEXT,
    report_month TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','APPROVED','DISTRIBUTED')),
    summary_json TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT,
    distributed_by TEXT,
    distributed_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (institution_id, scope_key, report_month)
);

CREATE TABLE IF NOT EXISTS monthly_report_deliveries (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES monthly_report_batches(id) ON DELETE CASCADE,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    guardian_email TEXT,
    notification_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('QUEUED','SENT','SKIPPED_UNVERIFIED','FAILED')),
    error TEXT,
    pdf_sha256 TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (batch_id, student_id)
);

CREATE TABLE IF NOT EXISTS school_diary_entries (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    semester INTEGER NOT NULL,
    division TEXT NOT NULL,
    subject_id TEXT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    due_date TEXT,
    entry_type TEXT NOT NULL DEFAULT 'HOMEWORK' CHECK (entry_type IN ('HOMEWORK','NOTICE','REMARK')),
    created_by TEXT NOT NULL,
    created_by_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS college_od_requests (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'EVENT' CHECK (category IN ('EVENT','HACKATHON','INTERNSHIP','SPORTS','CONFERENCE','OTHER')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SUBMITTED' CHECK (status IN ('SUBMITTED','FACULTY_APPROVED','HOD_APPROVED','APPROVED','REJECTED')),
    faculty_reviewer_id TEXT,
    faculty_reviewed_at TEXT,
    hod_reviewer_id TEXT,
    hod_reviewed_at TEXT,
    admin_reviewer_id TEXT,
    admin_reviewed_at TEXT,
    last_comment TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    """Server-local wall-clock time (no offset), matching how lecture dates are compared."""
    return datetime.now().isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def use_postgres() -> bool:
    url = settings.database_url or ""
    is_pg = url.startswith("postgres://") or url.startswith("postgresql://")
    if settings.require_postgres and not is_pg:
        raise RuntimeError("REQUIRE_POSTGRES=1 is set, but DATABASE_URL is missing or not a PostgreSQL URL.")
    return is_pg


def _translate_sql(sql: str) -> str:
    """Adapt SQLite-flavored SQL statements for PostgreSQL/Supabase."""
    out = re.sub(r"\s+COLLATE\s+NOCASE\b", "", sql, flags=re.IGNORECASE)
    if re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", out, flags=re.IGNORECASE):
        out = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", out, flags=re.IGNORECASE)
        out = f"{out.rstrip().rstrip(';')} ON CONFLICT DO NOTHING"

    # Replace ? placeholders and :named parameters outside single-quoted string literals.
    result: list[str] = []
    in_quote = False
    i = 0
    n = len(out)
    while i < n:
        ch = out[i]
        if ch == "'":
            if in_quote and i + 1 < n and out[i + 1] == "'":
                result.append("''")
                i += 2
                continue
            in_quote = not in_quote
            result.append(ch)
        elif not in_quote and ch == ":" and i + 1 < n and out[i + 1] == ":":
            result.append("::")
            i += 2
            continue
        elif (
            not in_quote
            and ch == ":"
            and i + 1 < n
            and (out[i + 1].isalpha() or out[i + 1] == "_")
            and (i == 0 or not (out[i - 1].isalnum() or out[i - 1] == "_" or out[i - 1] == ":"))
        ):
            j = i + 1
            while j < n and (out[j].isalnum() or out[j] == "_"):
                j += 1
            result.append(f"%({out[i + 1:j]})s")
            i = j
            continue
        elif ch == "?" and not in_quote:
            result.append("%s")
        else:
            result.append(ch)
        i += 1
    return "".join(result)


class _PgRow(dict):
    """dict subclass that also supports positional indexing like sqlite3.Row."""

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _pg_row_factory(cursor: Any) -> Any:
    if cursor.description is None:
        return lambda values: values
    cols = [d.name for d in cursor.description]

    def make_row(values: tuple[Any, ...]) -> _PgRow:
        return _PgRow(zip(cols, values))

    return make_row


_PG_POOL: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=8)


class _PgConnection:
    """Thin wrapper over a pooled psycopg.Connection matching sqlite3.Connection."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn
        self._broken = False

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        try:
            return self._conn.execute(_translate_sql(sql), params)
        except Exception as exc:
            if psycopg is not None and isinstance(exc, psycopg.OperationalError):
                self._broken = True
            raise

    def executemany(self, sql: str, seq_of_params: Any) -> Any:
        try:
            with self._conn.cursor() as cur:
                cur.executemany(_translate_sql(sql), seq_of_params)
                return cur
        except Exception as exc:
            if psycopg is not None and isinstance(exc, psycopg.OperationalError):
                self._broken = True
            raise

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        if not self._conn.closed:
            self._conn.rollback()

    def close(self) -> None:
        conn = self._conn
        if conn is None:
            return
        self._conn = None
        if self._broken or conn.closed:
            try:
                conn.close()
            except Exception:
                pass
            return
        try:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            _PG_POOL.put_nowait(conn)
        except Exception:
            try:
                conn.close()
            except Exception:
                pass


def connect() -> Any:
    if use_postgres():
        if psycopg is None:
            raise RuntimeError("psycopg[binary] is required when DATABASE_URL is set. Run: pip install -r backend/requirements.txt")
        while True:
            try:
                pooled = _PG_POOL.get_nowait()
            except queue.Empty:
                pooled = None
            if pooled is None:
                break
            if not pooled.closed:
                return _PgConnection(pooled)
        return _PgConnection(psycopg.connect(settings.database_url, row_factory=_pg_row_factory, connect_timeout=10))
    conn = sqlite3.connect(settings.db_path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


@contextmanager
def transaction(write: bool = True) -> Iterator[Any]:
    """Open a connection; for writes take the lock up front so check-then-insert is atomic."""
    conn = connect()
    if use_postgres():
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


# Columns added after the first release; created on older databases at startup.
_INST_COL = {"institution_id": "TEXT NOT NULL DEFAULT 'inst-default'"}
_ADDED_COLUMNS = {
    "institutions": {"logo_url": "TEXT DEFAULT ''"},
    "users": {**_INST_COL, "custom_role_id": "TEXT", "totp_secret": "TEXT", "totp_enabled": "INTEGER NOT NULL DEFAULT 0"},
    "auth_tokens": {"active_institution_id": "TEXT"},
    "departments": {**_INST_COL},
    "subjects": {"syllabus": "TEXT", **_INST_COL},
    "faculty": {**_INST_COL},
    "students": {**_INST_COL},
    "face_profiles": {**_INST_COL},
    "classes": {**_INST_COL},
    "enrollments": {"effective_from": "TEXT", "effective_to": "TEXT", "suspended_from": "TEXT", "suspended_to": "TEXT", **_INST_COL},
    "enrollment_suspensions": {**_INST_COL},
    "enrollment_periods": {**_INST_COL},
    "sessions": {"term_id": "TEXT", "session_type": "TEXT NOT NULL DEFAULT 'LECTURE'", "batch_id": "TEXT", "component_type": "TEXT NOT NULL DEFAULT 'THEORY'", **_INST_COL},
    "records": {"face_distance": "REAL", "liveness": "TEXT", **_INST_COL},
    "correction_requests": {"original_status": "TEXT", "audit_log_id": "TEXT", **_INST_COL},
    "leave_applications": {**_INST_COL},
    "academic_events": {**_INST_COL},
    "extra_classes": {**_INST_COL},
    "announcements": {**_INST_COL},
    "notifications": {"claimed_at": "TEXT", **_INST_COL},
    "audit_logs": {**_INST_COL},
    "substitutions": {**_INST_COL},
    "parent_tokens": {**_INST_COL},
    "academic_terms": {**_INST_COL},
    "cancelled_lectures": {**_INST_COL},
    "lecture_overrides": {**_INST_COL},
    "attendance_policies": {
        "min_theory_threshold": "REAL NOT NULL DEFAULT 0.75",
        "min_practical_threshold": "REAL NOT NULL DEFAULT 0.80",
        "min_tutorial_threshold": "REAL NOT NULL DEFAULT 0.75",
        "evaluate_components_independently": "INTEGER NOT NULL DEFAULT 0",
    },
    "eligibility_decisions": {
        "student_name": "TEXT",
        "roll_number": "TEXT",
        "enrollment_number": "TEXT",
        "semester": "INTEGER",
        "division": "TEXT",
        "department_name": "TEXT",
    },
    "cohort_assignments": {
        "term_id": "TEXT",
        "effective_from": "TEXT",
        "effective_to": "TEXT",
        "ended_at": "TEXT",
        "replaced_by_id": "TEXT",
    },
}

_INST_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_users_inst ON users(institution_id)",
    "CREATE INDEX IF NOT EXISTS idx_students_inst ON students(institution_id)",
    "CREATE INDEX IF NOT EXISTS idx_faculty_inst ON faculty(institution_id)",
    "CREATE INDEX IF NOT EXISTS idx_classes_inst ON classes(institution_id)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_inst ON sessions(institution_id)",
    "CREATE INDEX IF NOT EXISTS idx_records_inst ON records(institution_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_inst ON audit_logs(institution_id)",
)


def ensure_default_institution(conn: Any) -> None:
    conn.execute(
        """INSERT OR IGNORE INTO institutions(id, name, code, institution_type, status, plan, address, primary_color, timezone, min_attendance_threshold, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            DEFAULT_INSTITUTION_ID,
            "AttendPulse Demo Institute",
            "DEMO",
            "COLLEGE",
            "ACTIVE",
            "PROFESSIONAL",
            "",
            "#2563eb",
            "UTC",
            0.75,
            now_iso(),
        ),
    )


def _table_sql(conn: sqlite3.Connection, table: str) -> str:
    r = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    return (r[0] or "") if r else ""


def _migrate_legacy_sqlite_tables(conn: sqlite3.Connection) -> None:
    """Rebuild legacy SQLite tables that still carry pre-multi-institution constraints."""
    users_sql = _table_sql(conn, "users")
    faculty_sql = _table_sql(conn, "faculty")
    students_sql = _table_sql(conn, "students")

    records_sql = _table_sql(conn, "records")
    cohort_sql = _table_sql(conn, "cohort_assignments")
    elig_sql = _table_sql(conn, "eligibility_decisions")

    rebuild_users = bool(users_sql) and ("SUPER_ADMIN" not in users_sql or "UNIQUE (institution_id, email)" not in users_sql)
    rebuild_faculty = bool(faculty_sql) and ("UNIQUE (institution_id, employee_id)" not in faculty_sql or "UNIQUE (institution_id, user_id)" not in faculty_sql)
    rebuild_students = bool(students_sql) and ("UNIQUE (institution_id, enrollment_number)" not in students_sql or "UNIQUE (institution_id, user_id)" not in students_sql)
    rebuild_records = bool(records_sql) and ("HALF_DAY" not in records_sql)
    rebuild_cohorts = bool(cohort_sql) and ("UNIQUE (institution_id, semester, division, assignment_role)" in cohort_sql)
    rebuild_elig = bool(elig_sql) and ("students(id) ON DELETE CASCADE" in elig_sql)
    if not (rebuild_users or rebuild_faculty or rebuild_students or rebuild_records or rebuild_cohorts or rebuild_elig):
        return

    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if rebuild_users:
                conn.execute("DROP TABLE IF EXISTS _new_users")
                conn.execute("""
                    CREATE TABLE _new_users (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        email TEXT NOT NULL COLLATE NOCASE,
                        role TEXT NOT NULL CHECK (role IN ('STUDENT','FACULTY','ADMIN','SUPER_ADMIN')),
                        avatar TEXT,
                        password_hash TEXT NOT NULL,
                        must_change_password INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        institution_id TEXT NOT NULL DEFAULT 'inst-default',
                        custom_role_id TEXT,
                        totp_secret TEXT,
                        totp_enabled INTEGER NOT NULL DEFAULT 0,
                        UNIQUE (institution_id, email)
                    )
                """)
                user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
                custom_role_expr = "custom_role_id" if "custom_role_id" in user_cols else "NULL"
                totp_secret_expr = "totp_secret" if "totp_secret" in user_cols else "NULL"
                totp_enabled_expr = "COALESCE(totp_enabled, 0)" if "totp_enabled" in user_cols else "0"
                conn.execute(f"""
                    INSERT INTO _new_users (id, name, email, role, avatar, password_hash, must_change_password, created_at, institution_id, custom_role_id, totp_secret, totp_enabled)
                    SELECT id, name, email, role, avatar, password_hash, must_change_password, created_at,
                           COALESCE(institution_id, 'inst-default'), {custom_role_expr}, {totp_secret_expr}, {totp_enabled_expr}
                    FROM users
                """)
                conn.execute("DROP TABLE users")
                conn.execute("ALTER TABLE _new_users RENAME TO users")

        if rebuild_faculty:
            conn.execute("DROP TABLE IF EXISTS _new_faculty")
            conn.execute("""
                CREATE TABLE _new_faculty (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    department_id TEXT,
                    employee_id TEXT NOT NULL COLLATE NOCASE,
                    designation TEXT NOT NULL DEFAULT 'Assistant Professor',
                    avatar TEXT,
                    institution_id TEXT NOT NULL DEFAULT 'inst-default',
                    UNIQUE (institution_id, employee_id),
                    UNIQUE (institution_id, user_id)
                )
            """)
            conn.execute("""
                INSERT INTO _new_faculty (id, user_id, name, email, department_id, employee_id, designation, avatar, institution_id)
                SELECT id, user_id, name, email, department_id, employee_id, designation, avatar,
                       COALESCE(institution_id, 'inst-default')
                FROM faculty
            """)
            conn.execute("DROP TABLE faculty")
            conn.execute("ALTER TABLE _new_faculty RENAME TO faculty")

        if rebuild_students:
            conn.execute("DROP TABLE IF EXISTS _new_students")
            conn.execute("""
                CREATE TABLE _new_students (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    roll_number TEXT NOT NULL,
                    enrollment_number TEXT NOT NULL COLLATE NOCASE,
                    department_id TEXT,
                    semester INTEGER NOT NULL,
                    division TEXT NOT NULL,
                    avatar TEXT,
                    institution_id TEXT NOT NULL DEFAULT 'inst-default',
                    UNIQUE (institution_id, enrollment_number),
                    UNIQUE (institution_id, user_id)
                )
            """)
            conn.execute("""
                INSERT INTO _new_students (id, user_id, name, email, roll_number, enrollment_number, department_id, semester, division, avatar, institution_id)
                SELECT id, user_id, name, email, roll_number, enrollment_number, department_id, semester, division, avatar,
                       COALESCE(institution_id, 'inst-default')
                FROM students
            """)
            conn.execute("DROP TABLE students")
            conn.execute("ALTER TABLE _new_students RENAME TO students")

        if rebuild_records:
            conn.execute("DROP TABLE IF EXISTS _new_records")
            conn.execute("""
                CREATE TABLE _new_records (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                    class_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('PRESENT','ABSENT','LATE','EXCUSED','HALF_DAY')),
                    marked_at TEXT NOT NULL,
                    method TEXT NOT NULL CHECK (method IN ('QR','MANUAL','FACE')),
                    confidence REAL,
                    marked_by TEXT,
                    face_distance REAL,
                    liveness TEXT,
                    institution_id TEXT NOT NULL DEFAULT 'inst-default',
                    UNIQUE (session_id, student_id)
                )
            """)
            conn.execute("""
                INSERT INTO _new_records (id, session_id, student_id, class_id, status, marked_at, method, confidence, marked_by, face_distance, liveness, institution_id)
                SELECT id, session_id, student_id, class_id, status, marked_at, method, confidence, marked_by, face_distance, liveness,
                       COALESCE(institution_id, 'inst-default')
                FROM records
            """)
            conn.execute("DROP TABLE records")
            conn.execute("ALTER TABLE _new_records RENAME TO records")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_records_student ON records(student_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_records_class ON records(class_id)")

        if rebuild_cohorts:
            conn.execute("DROP TABLE IF EXISTS _new_cohort_assignments")
            conn.execute("""
                CREATE TABLE _new_cohort_assignments (
                    id TEXT PRIMARY KEY,
                    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
                    department_id TEXT,
                    term_id TEXT,
                    semester INTEGER NOT NULL,
                    division TEXT NOT NULL,
                    faculty_id TEXT NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
                    assignment_role TEXT NOT NULL CHECK (assignment_role IN ('CLASS_TEACHER','ACADEMIC_COORDINATOR')),
                    effective_from TEXT,
                    effective_to TEXT,
                    ended_at TEXT,
                    replaced_by_id TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                INSERT INTO _new_cohort_assignments
                    (id, institution_id, department_id, term_id, semester, division, faculty_id, assignment_role, effective_from, effective_to, ended_at, replaced_by_id, created_at)
                SELECT id, institution_id, department_id, NULL, semester, division, faculty_id, assignment_role, NULL, NULL, NULL, NULL, created_at
                FROM cohort_assignments
            """)
            conn.execute("DROP TABLE cohort_assignments")
            conn.execute("ALTER TABLE _new_cohort_assignments RENAME TO cohort_assignments")

        if rebuild_elig:
            conn.execute("DROP TABLE IF EXISTS _new_eligibility_decisions")
            conn.execute("""
                CREATE TABLE _new_eligibility_decisions (
                    id TEXT PRIMARY KEY,
                    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
                    exam_id TEXT NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
                    student_id TEXT NOT NULL,
                    conducted INTEGER NOT NULL,
                    attended_credit REAL NOT NULL,
                    raw_ratio REAL,
                    display_pct REAL,
                    classes_needed INTEGER NOT NULL DEFAULT 0,
                    decision TEXT NOT NULL CHECK (decision IN ('ELIGIBLE','SHORTAGE','PENDING_REVIEW','CONDONED','DETAINED','NO_RECORDS')),
                    reason TEXT,
                    decided_by TEXT,
                    decided_at TEXT,
                    student_name TEXT,
                    roll_number TEXT,
                    enrollment_number TEXT,
                    semester INTEGER,
                    division TEXT,
                    department_name TEXT,
                    UNIQUE (exam_id, student_id)
                )
            """)
            conn.execute("""
                INSERT INTO _new_eligibility_decisions
                    (id, institution_id, exam_id, student_id, conducted, attended_credit, raw_ratio, display_pct, classes_needed, decision, reason, decided_by, decided_at, student_name, roll_number, enrollment_number, semester, division, department_name)
                SELECT id, institution_id, exam_id, student_id, conducted, attended_credit, raw_ratio, display_pct, classes_needed, decision, reason, decided_by, decided_at, student_name, roll_number, enrollment_number, semester, division, department_name
                FROM eligibility_decisions
            """)
            conn.execute("DROP TABLE eligibility_decisions")
            conn.execute("ALTER TABLE _new_eligibility_decisions RENAME TO eligibility_decisions")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def ensure_user_memberships(conn: Any) -> None:
    """Backfill institution_memberships for any users lacking a row for their home institution."""
    missing = conn.execute(
        """SELECT u.id, u.institution_id, u.role, u.custom_role_id, u.created_at
           FROM users u
           WHERE NOT EXISTS (
               SELECT 1 FROM institution_memberships m
               WHERE m.user_id = u.id AND m.institution_id = COALESCE(u.institution_id, 'inst-default')
           )"""
    ).fetchall()
    for r in missing:
        conn.execute(
            """INSERT OR IGNORE INTO institution_memberships
               (id, user_id, institution_id, role, custom_role_id, is_default, status, created_at)
               VALUES (?,?,?,?,?,1,'ACTIVE',?)""",
            (
                new_id("mem"),
                r["id"],
                r["institution_id"] or DEFAULT_INSTITUTION_ID,
                r["role"],
                r["custom_role_id"],
                r["created_at"] or now_iso(),
            ),
        )


def init_schema() -> None:
    if use_postgres():
        schema_path = PROJECT_DIR / "supabase" / "schema.sql"
        ddl = schema_path.read_text(encoding="utf-8")
        with transaction(write=True) as conn:
            for stmt in ddl.split(";"):
                stmt = stmt.strip()
                if stmt:
                    conn._conn.execute(stmt)
            ensure_default_institution(conn)
            ensure_user_memberships(conn)
        return

    conn = connect()
    try:
        conn.executescript(SCHEMA)
        for table, cols in _ADDED_COLUMNS.items():
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        _migrate_legacy_sqlite_tables(conn)
        for idx_sql in _INST_INDEXES:
            conn.execute(idx_sql)
        ensure_default_institution(conn)
        ensure_user_memberships(conn)
    finally:
        conn.close()


def row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


def rows(rs: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rs]


def get_setting(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value)),
    )
