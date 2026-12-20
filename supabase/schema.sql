-- AttendPulse schema for Supabase PostgreSQL
-- Apply before production startup. See DEPLOYMENT.md for access restrictions.

CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE IF NOT EXISTS institutions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    code CITEXT NOT NULL UNIQUE,
    institution_type TEXT NOT NULL DEFAULT 'COLLEGE' CHECK (institution_type IN ('SCHOOL', 'COLLEGE')),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('PENDING', 'ACTIVE', 'SUSPENDED')),
    plan TEXT NOT NULL DEFAULT 'PROFESSIONAL',
    address TEXT DEFAULT '',
    primary_color TEXT DEFAULT '#2563eb',
    logo_url TEXT DEFAULT '',
    timezone TEXT DEFAULT 'UTC',
    min_attendance_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.75,
    created_at TEXT NOT NULL
);

INSERT INTO institutions(
    id, name, code, institution_type, status, plan, address, primary_color, timezone, min_attendance_threshold, created_at
) VALUES (
    'inst-default', 'AttendPulse Demo Institute', 'DEMO', 'COLLEGE', 'ACTIVE', 'PROFESSIONAL', '', '#2563eb', 'UTC', 0.75, NOW()::text
) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email CITEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('STUDENT', 'FACULTY', 'ADMIN', 'SUPER_ADMIN')),
    avatar TEXT,
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    institution_id TEXT NOT NULL DEFAULT 'inst-default'
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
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

ALTER TABLE subjects ADD COLUMN IF NOT EXISTS syllabus TEXT;

CREATE TABLE IF NOT EXISTS faculty (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    department_id TEXT,
    employee_id CITEXT NOT NULL,
    designation TEXT NOT NULL DEFAULT 'Assistant Professor',
    avatar TEXT
);

CREATE TABLE IF NOT EXISTS students (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    roll_number TEXT NOT NULL,
    enrollment_number CITEXT NOT NULL,
    department_id TEXT,
    semester INTEGER NOT NULL,
    division TEXT NOT NULL,
    avatar TEXT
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
ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS effective_from TEXT;
ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS effective_to TEXT;
ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS suspended_from TEXT;
ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS suspended_to TEXT;

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    class_id TEXT NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    faculty_id TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'CLOSED')),
    topic TEXT,
    mode TEXT NOT NULL DEFAULT 'QR',
    require_location INTEGER NOT NULL DEFAULT 0,
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    radius_m INTEGER,
    term_id TEXT
);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS term_id TEXT;

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PRESENT', 'ABSENT', 'LATE', 'EXCUSED')),
    marked_at TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('QR', 'MANUAL', 'FACE')),
    confidence DOUBLE PRECISION,
    marked_by TEXT,
    face_distance DOUBLE PRECISION,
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
ALTER TABLE correction_requests ADD COLUMN IF NOT EXISTS original_status TEXT;
ALTER TABLE correction_requests ADD COLUMN IF NOT EXISTS audit_log_id TEXT;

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
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'CLOSED')),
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
    status TEXT NOT NULL CHECK (status IN ('CANCELLED', 'RESCHEDULED')),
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

ALTER TABLE users ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('STUDENT', 'FACULTY', 'ADMIN', 'SUPER_ADMIN'));
ALTER TABLE departments ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE subjects ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE faculty ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE students ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE face_profiles ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE classes ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE enrollment_suspensions ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE enrollment_periods ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE records ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE correction_requests ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE leave_applications ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE academic_events ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE extra_classes ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE substitutions ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE parent_tokens ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE academic_terms ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE cancelled_lectures ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';
ALTER TABLE lecture_overrides ADD COLUMN IF NOT EXISTS institution_id TEXT NOT NULL DEFAULT 'inst-default';

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_email_key;
ALTER TABLE faculty DROP CONSTRAINT IF EXISTS faculty_employee_id_key;
ALTER TABLE faculty DROP CONSTRAINT IF EXISTS faculty_user_id_key;
ALTER TABLE students DROP CONSTRAINT IF EXISTS students_enrollment_number_key;
ALTER TABLE students DROP CONSTRAINT IF EXISTS students_user_id_key;

CREATE UNIQUE INDEX IF NOT EXISTS uq_users_inst_email ON users(institution_id, LOWER(email));
CREATE UNIQUE INDEX IF NOT EXISTS uq_faculty_inst_emp ON faculty(institution_id, LOWER(employee_id));
CREATE UNIQUE INDEX IF NOT EXISTS uq_faculty_inst_user ON faculty(institution_id, user_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_students_inst_enroll ON students(institution_id, LOWER(enrollment_number));
CREATE UNIQUE INDEX IF NOT EXISTS uq_students_inst_user ON students(institution_id, user_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_departments_inst_code ON departments(institution_id, LOWER(code));
CREATE UNIQUE INDEX IF NOT EXISTS uq_subjects_inst_code ON subjects(institution_id, LOWER(code));

ALTER TABLE users ADD COLUMN IF NOT EXISTS custom_role_id TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_enabled INTEGER NOT NULL DEFAULT 0;
ALTER TABLE auth_tokens ADD COLUMN IF NOT EXISTS active_institution_id TEXT;

CREATE TABLE IF NOT EXISTS custom_roles (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL DEFAULT 'inst-default',
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    base_role TEXT NOT NULL CHECK (base_role IN ('ADMIN', 'FACULTY', 'STUDENT')),
    permissions TEXT NOT NULL DEFAULT '[]',
    is_system INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (institution_id, name)
);

CREATE TABLE IF NOT EXISTS institution_memberships (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('STUDENT', 'FACULTY', 'ADMIN', 'SUPER_ADMIN')),
    custom_role_id TEXT,
    department_id TEXT,
    is_default INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'SUSPENDED')),
    created_at TEXT NOT NULL,
    UNIQUE (user_id, institution_id)
);

CREATE TABLE IF NOT EXISTS institution_invites (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    code CITEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('STUDENT', 'FACULTY', 'ADMIN')),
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
    attendance_mode TEXT NOT NULL DEFAULT 'LECTURE' CHECK (attendance_mode IN ('LECTURE', 'PERIOD', 'DAILY')),
    allow_half_day INTEGER NOT NULL DEFAULT 0,
    half_day_credit DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    late_grace_minutes INTEGER NOT NULL DEFAULT 10,
    late_credit DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    excused_counts_as_present INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS session_type TEXT NOT NULL DEFAULT 'LECTURE';
ALTER TABLE records DROP CONSTRAINT IF EXISTS records_status_check;
ALTER TABLE records ADD CONSTRAINT records_status_check CHECK (status IN ('PRESENT', 'ABSENT', 'LATE', 'EXCUSED', 'HALF_DAY'));

CREATE TABLE IF NOT EXISTS cohort_assignments (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    department_id TEXT,
    term_id TEXT,
    semester INTEGER NOT NULL,
    division TEXT NOT NULL,
    faculty_id TEXT NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
    assignment_role TEXT NOT NULL CHECK (assignment_role IN ('CLASS_TEACHER', 'ACADEMIC_COORDINATOR')),
    effective_from TEXT,
    effective_to TEXT,
    ended_at TEXT,
    replaced_by_id TEXT,
    created_at TEXT NOT NULL
);

ALTER TABLE cohort_assignments ADD COLUMN IF NOT EXISTS term_id TEXT;
ALTER TABLE cohort_assignments ADD COLUMN IF NOT EXISTS effective_from TEXT;
ALTER TABLE cohort_assignments ADD COLUMN IF NOT EXISTS effective_to TEXT;
ALTER TABLE cohort_assignments ADD COLUMN IF NOT EXISTS ended_at TEXT;
ALTER TABLE cohort_assignments ADD COLUMN IF NOT EXISTS replaced_by_id TEXT;
ALTER TABLE cohort_assignments DROP CONSTRAINT IF EXISTS cohort_assignments_institution_id_semester_division_assignm_key;

CREATE TABLE IF NOT EXISTS syllabus_topics (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    department_id TEXT,
    term_id TEXT,
    unit_number INTEGER NOT NULL DEFAULT 1,
    chapter TEXT NOT NULL,
    topic TEXT NOT NULL,
    planned_hours DOUBLE PRECISION NOT NULL DEFAULT 1.0,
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
    status TEXT NOT NULL CHECK (status IN ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED')),
    duration_hours DOUBLE PRECISION NOT NULL DEFAULT 1.0,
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
    batch_type TEXT NOT NULL DEFAULT 'PRACTICAL' CHECK (batch_type IN ('PRACTICAL', 'LAB', 'TUTORIAL', 'WORKSHOP')),
    faculty_id TEXT,
    room TEXT DEFAULT '',
    day_of_week TEXT DEFAULT '',
    schedule_time TEXT DEFAULT '',
    duration_hours DOUBLE PRECISION NOT NULL DEFAULT 2.0,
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
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'COMPLETED')),
    conducted_date TEXT,
    notes TEXT,
    created_at TEXT NOT NULL
);

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS batch_id TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS component_type TEXT NOT NULL DEFAULT 'THEORY';
ALTER TABLE attendance_policies ADD COLUMN IF NOT EXISTS min_theory_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.75;
ALTER TABLE attendance_policies ADD COLUMN IF NOT EXISTS min_practical_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.80;
ALTER TABLE attendance_policies ADD COLUMN IF NOT EXISTS min_tutorial_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.75;
ALTER TABLE attendance_policies ADD COLUMN IF NOT EXISTS evaluate_components_independently INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS exams (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    term_id TEXT,
    name TEXT NOT NULL,
    exam_type TEXT NOT NULL CHECK (exam_type IN ('MIDTERM', 'PRACTICAL', 'INTERNAL', 'FINAL', 'SUPPLEMENTARY')),
    exam_date TEXT,
    cutoff_date TEXT,
    min_overall_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.75,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'FROZEN', 'PUBLISHED')),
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
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'RECOMMENDED', 'APPROVED', 'REJECTED')),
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
    attended_credit DOUBLE PRECISION NOT NULL,
    raw_ratio DOUBLE PRECISION,
    display_pct DOUBLE PRECISION,
    classes_needed INTEGER NOT NULL DEFAULT 0,
    decision TEXT NOT NULL CHECK (decision IN ('ELIGIBLE', 'SHORTAGE', 'PENDING_REVIEW', 'CONDONED', 'DETAINED', 'NO_RECORDS')),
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

ALTER TABLE eligibility_decisions ADD COLUMN IF NOT EXISTS student_name TEXT;
ALTER TABLE eligibility_decisions ADD COLUMN IF NOT EXISTS roll_number TEXT;
ALTER TABLE eligibility_decisions ADD COLUMN IF NOT EXISTS enrollment_number TEXT;
ALTER TABLE eligibility_decisions ADD COLUMN IF NOT EXISTS semester INTEGER;
ALTER TABLE eligibility_decisions ADD COLUMN IF NOT EXISTS division TEXT;
ALTER TABLE eligibility_decisions ADD COLUMN IF NOT EXISTS department_name TEXT;
ALTER TABLE eligibility_decisions DROP CONSTRAINT IF EXISTS eligibility_decisions_student_id_fkey;

CREATE TABLE IF NOT EXISTS faculty_leave_requests (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institutions(id) ON DELETE CASCADE,
    faculty_id TEXT NOT NULL REFERENCES faculty(id) ON DELETE CASCADE,
    leave_type TEXT NOT NULL CHECK (leave_type IN ('CASUAL', 'MEDICAL', 'ACADEMIC', 'EMERGENCY', 'OTHER')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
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

ALTER TABLE institutions ADD COLUMN IF NOT EXISTS logo_url TEXT DEFAULT '';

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
