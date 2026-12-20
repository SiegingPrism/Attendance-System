"""Granular permission catalog and role-permission resolution."""
from __future__ import annotations

PERMISSION_CATALOG: list[dict[str, str]] = [
    {"key": "students.view", "label": "View Students", "category": "Students"},
    {"key": "students.manage", "label": "Add, Edit & Transfer Students", "category": "Students"},
    {"key": "faculty.view", "label": "View Faculty & Staff", "category": "Staff"},
    {"key": "faculty.manage", "label": "Manage Faculty & Substitutions", "category": "Staff"},
    {"key": "classes.view", "label": "View Classes & Timetables", "category": "Academics"},
    {"key": "classes.manage", "label": "Manage Classes, Subjects & Syllabi", "category": "Academics"},
    {"key": "attendance.take", "label": "Start Sessions & Mark Attendance", "category": "Attendance"},
    {"key": "attendance.edit", "label": "Review Corrections & Leaves", "category": "Attendance"},
    {"key": "reports.view", "label": "View Attendance Reports", "category": "Reporting"},
    {"key": "reports.export", "label": "Export Reports & Backups", "category": "Reporting"},
    {"key": "terms.manage", "label": "Manage Academic Terms", "category": "Governance"},
    {"key": "settings.manage", "label": "Manage Thresholds & Notices", "category": "Governance"},
    {"key": "audit.view", "label": "View Audit Logs", "category": "Governance"},
    {"key": "roles.manage", "label": "Manage Custom Roles & Invites", "category": "Governance"},
    {"key": "documents.view", "label": "View & Download Documents", "category": "Documents"},
    {"key": "documents.manage", "label": "Verify, Delete & Manage Documents", "category": "Documents"},
]

ALL_PERMISSION_KEYS: set[str] = {p["key"] for p in PERMISSION_CATALOG}

DEFAULT_ROLE_PERMISSIONS: dict[str, set[str]] = {
    "SUPER_ADMIN": set(ALL_PERMISSION_KEYS),
    "ADMIN": set(ALL_PERMISSION_KEYS),
    "FACULTY": {"students.view", "classes.view", "attendance.take", "attendance.edit", "reports.view"},
    "STUDENT": {"classes.view", "reports.view"},
}

ROLE_PRESETS: list[dict[str, object]] = [
    {
        "name": "Auditor",
        "description": "Read-only oversight of reports, exports, and audit logs.",
        "base_role": "ADMIN",
        "permissions": ["students.view", "faculty.view", "classes.view", "reports.view", "reports.export", "audit.view"],
    },
    {
        "name": "HOD",
        "description": "Department-level management of students, faculty, classes, and reports.",
        "base_role": "ADMIN",
        "permissions": [
            "students.view", "students.manage", "faculty.view", "faculty.manage",
            "classes.view", "classes.manage", "attendance.take", "attendance.edit",
            "reports.view", "reports.export", "audit.view", "documents.view", "documents.manage",
        ],
    },
    {
        "name": "Academic Coordinator",
        "description": "Timetable, subject, syllabus, and term administration.",
        "base_role": "ADMIN",
        "permissions": ["students.view", "faculty.view", "classes.view", "classes.manage", "terms.manage", "reports.view"],
    },
    {
        "name": "Class Teacher",
        "description": "Section attendance, leave/correction review, and student reports.",
        "base_role": "FACULTY",
        "permissions": ["students.view", "classes.view", "attendance.take", "attendance.edit", "reports.view"],
    },
]


def resolve_permissions(base_role: str, custom_permissions: list[str] | None = None) -> set[str]:
    if custom_permissions is not None:
        return set(custom_permissions) & ALL_PERMISSION_KEYS
    return set(DEFAULT_ROLE_PERMISSIONS.get(base_role, set()))
