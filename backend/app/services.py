"""Attendance business rules shared by several routes, plus row serializers."""
from __future__ import annotations

from datetime import datetime, timedelta
from email.message import EmailMessage
import json
import math
import smtplib
import sqlite3
from typing import Any
import urllib.request

from .config import settings
from .db import DEFAULT_INSTITUTION_ID, get_setting, new_id, now_iso, row, rows, transaction

# ── Serializers (shape matches src/types/index.ts) ───────────────────────────


def student_out(r: dict[str, Any], face: dict[str, Any] | None, include_face_detail: bool = False) -> dict[str, Any]:
    out = dict(r)
    out["face_registered"] = face is not None
    if face:
        out["face_photo"] = face.get("photo_url")
        if include_face_detail:
            out["face_profile"] = {
                "student_id": r["id"],
                "enrolled_at": face["enrolled_at"],
                "photo_url": face.get("photo_url") or "",
                "sample_count": face["sample_count"],
            }
    return out


def session_out(r: dict[str, Any]) -> dict[str, Any]:
    out = {k: r[k] for k in ("id", "class_id", "faculty_id", "start_time", "end_time", "status", "topic", "mode")}
    out["session_type"] = r.get("session_type") or "LECTURE"
    out["batch_id"] = r.get("batch_id")
    out["component_type"] = r.get("component_type") or "THEORY"
    out["term_id"] = r.get("term_id")
    out["require_location"] = bool(r.get("require_location"))
    # QR codes are fetched from /api/sessions/{id}/qr by the session owner only.
    out["qr_token"] = ""
    out["token_generated_at"] = 0
    out["expires_at"] = 0
    out["token_refresh_interval_sec"] = settings.qr_interval_sec
    return out


def bools(items: list[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
    for it in items:
        for k in keys:
            it[k] = bool(it[k])
    return items


# ── Enrollment ───────────────────────────────────────────────────────────────


def sample_entity_ids(conn: sqlite3.Connection, institution_id: str) -> tuple[set[str], set[str]]:
    """Return (sample_class_ids, sample_student_ids) belonging to active SAMPLE_DATA batches."""
    sample_classes: set[str] = set()
    sample_students: set[str] = set()
    for r in conn.execute(
        "SELECT created_ids FROM import_batches WHERE institution_id = ? AND entity_type = 'SAMPLE_DATA' AND rolled_back_at IS NULL",
        (institution_id,),
    ).fetchall():
        try:
            data = json.loads(r[0] or "{}")
            sample_classes.update(data.get("classes", []))
            sample_students.update(data.get("students", []))
        except (TypeError, ValueError):
            pass
    return sample_classes, sample_students


def non_sample_class_ids_for_cohort(conn: sqlite3.Connection, institution_id: str, semester: int, division: str) -> list[str]:
    """Return IDs of genuine (non-sample) classes matching a cohort."""
    sample_classes, _ = sample_entity_ids(conn, institution_id)
    rows = conn.execute(
        "SELECT id FROM classes WHERE semester = ? AND UPPER(division) = UPPER(?) AND institution_id = ?",
        (semester, division, institution_id),
    ).fetchall()
    return [r[0] for r in rows if r[0] not in sample_classes]


def assert_not_mixing_sample_data(
    conn: sqlite3.Connection,
    institution_id: str,
    *,
    student_id: str,
    class_ids: list[str] | tuple[str, ...],
) -> None:
    """Raise ValueError if a student/class operation would mix training sample data with regular records."""
    sample_classes, sample_students = sample_entity_ids(conn, institution_id)
    stu_is_sample = student_id in sample_students
    for cid in class_ids:
        if cid and ((cid in sample_classes) != stu_is_sample):
            raise ValueError("Cannot mix training sample data with regular academic records.")


def enroll_student_in_cohort(conn: sqlite3.Connection, student: dict[str, Any]) -> int:
    """Enroll a student in every non-sample class of their semester + division within the same institution."""
    inst_id = student.get("institution_id") or DEFAULT_INSTITUTION_ID
    sample_classes, sample_students = sample_entity_ids(conn, inst_id)
    if student["id"] in sample_students:
        return 0
    rows = conn.execute(
        "SELECT id FROM classes WHERE semester = ? AND UPPER(division) = UPPER(?) AND institution_id = ?",
        (student["semester"], student["division"], inst_id),
    ).fetchall()
    added = 0
    for r in rows:
        cid = r[0]
        if cid in sample_classes:
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO enrollments(id, student_id, class_id, institution_id) VALUES (?,?,?,?)",
            (f"enr-{student['id']}-{cid}", student["id"], cid, inst_id),
        )
        added += cur.rowcount
    return added


def enroll_cohort_in_class(conn: sqlite3.Connection, cls: dict[str, Any]) -> int:
    """Enroll every non-sample student of the class's semester + division."""
    return len(enroll_cohort_in_class_ids(conn, cls))


def enroll_cohort_in_class_ids(conn: sqlite3.Connection, cls: dict[str, Any]) -> list[str]:
    """Enroll every non-sample student of the class's semester + division; return newly created enrollment IDs."""
    inst_id = cls.get("institution_id") or DEFAULT_INSTITUTION_ID
    sample_classes, sample_students = sample_entity_ids(conn, inst_id)
    if cls["id"] in sample_classes:
        return []
    rows = conn.execute(
        "SELECT id FROM students WHERE semester = ? AND UPPER(division) = UPPER(?) AND institution_id = ?",
        (cls["semester"], cls["division"], inst_id),
    ).fetchall()
    created_ids: list[str] = []
    for r in rows:
        sid = r[0]
        if sid in sample_students:
            continue
        eid = f"enr-{sid}-{cls['id']}"
        cur = conn.execute(
            "INSERT OR IGNORE INTO enrollments(id, student_id, class_id, institution_id) VALUES (?,?,?,?)",
            (eid, sid, cls["id"], inst_id),
        )
        if cur.rowcount:
            created_ids.append(eid)
    return created_ids


def is_enrolled(conn: sqlite3.Connection, student_id: str, class_id: str, *, on_date: str | None = None) -> bool:
    check_date = on_date or now_iso()[:10]
    in_base = conn.execute(
        """SELECT 1 FROM enrollments e
           WHERE e.student_id = ? AND e.class_id = ?
             AND (e.effective_from IS NULL OR e.effective_from <= ?)
             AND (e.effective_to IS NULL OR e.effective_to >= ?)
             AND NOT (e.suspended_from IS NOT NULL AND e.suspended_to IS NOT NULL AND e.suspended_from <= ? AND e.suspended_to >= ?)
             AND NOT EXISTS (
                 SELECT 1 FROM enrollment_suspensions es
                 WHERE es.student_id = e.student_id AND es.class_id = e.class_id
                   AND es.suspended_from <= ? AND es.suspended_to >= ?
             )""",
        (student_id, class_id, check_date, check_date, check_date, check_date, check_date, check_date),
    ).fetchone() is not None
    if in_base:
        return True
    return conn.execute(
        """SELECT 1 FROM enrollment_periods
           WHERE student_id = ? AND class_id = ?
             AND effective_from <= ?
             AND (effective_to IS NULL OR effective_to >= ?)""",
        (student_id, class_id, check_date, check_date),
    ).fetchone() is not None


def enrolled_student_ids(
    conn: sqlite3.Connection,
    class_id: str,
    *,
    on_date: str | None = None,
    batch_id: str | None = None,
) -> list[str]:
    check_date = on_date or now_iso()[:10]
    base_ids = [
        r[0]
        for r in conn.execute(
            """SELECT e.student_id FROM enrollments e
               WHERE e.class_id = ?
                 AND (e.effective_from IS NULL OR e.effective_from <= ?)
                 AND (e.effective_to IS NULL OR e.effective_to >= ?)
                 AND NOT (e.suspended_from IS NOT NULL AND e.suspended_to IS NOT NULL AND e.suspended_from <= ? AND e.suspended_to >= ?)
                 AND NOT EXISTS (
                     SELECT 1 FROM enrollment_suspensions es
                     WHERE es.student_id = e.student_id AND es.class_id = e.class_id
                       AND es.suspended_from <= ? AND es.suspended_to >= ?
                 )""",
            (class_id, check_date, check_date, check_date, check_date, check_date, check_date),
        )
    ]
    period_ids = [
        r[0]
        for r in conn.execute(
            """SELECT student_id FROM enrollment_periods
               WHERE class_id = ?
                 AND effective_from <= ?
                 AND (effective_to IS NULL OR effective_to >= ?)""",
            (class_id, check_date, check_date),
        )
    ]
    combined = list(dict.fromkeys([*base_ids, *period_ids]))
    if not batch_id:
        return combined
    batch_sids = {
        r[0]
        for r in conn.execute(
            """SELECT student_id FROM batch_memberships
               WHERE batch_id = ?
                 AND (effective_from IS NULL OR effective_from <= ?)
                 AND (effective_to IS NULL OR effective_to >= ?)""",
            (batch_id, check_date, check_date),
        ).fetchall()
    }
    return [sid for sid in combined if sid in batch_sids]


def is_in_batch(conn: sqlite3.Connection, student_id: str, batch_id: str, *, on_date: str | None = None) -> bool:
    check_date = on_date or now_iso()[:10]
    return conn.execute(
        """SELECT 1 FROM batch_memberships
           WHERE batch_id = ? AND student_id = ?
             AND (effective_from IS NULL OR effective_from <= ?)
             AND (effective_to IS NULL OR effective_to >= ?)""",
        (batch_id, student_id, check_date, check_date),
    ).fetchone() is not None


# ── Leave ────────────────────────────────────────────────────────────────────


def has_approved_leave(conn: sqlite3.Connection, student_id: str, day: str) -> bool:
    return conn.execute(
        """SELECT 1 FROM leave_applications WHERE student_id = ? AND status = 'APPROVED'
           AND start_date <= ? AND end_date >= ? LIMIT 1""",
        (student_id, day, day),
    ).fetchone() is not None


def apply_leave_to_records(conn: sqlite3.Connection, leave: dict[str, Any]) -> int:
    """Turn absences that fall inside an approved leave into EXCUSED."""
    cur = conn.execute(
        """UPDATE records SET status = 'EXCUSED' WHERE student_id = ? AND status = 'ABSENT'
           AND session_id IN (SELECT id FROM sessions WHERE substr(start_time, 1, 10) BETWEEN ? AND ?)""",
        (leave["student_id"], leave["start_date"], leave["end_date"]),
    )
    return cur.rowcount


# ── Sessions & records ───────────────────────────────────────────────────────


def upsert_record(
    conn: sqlite3.Connection,
    session: dict[str, Any],
    student_id: str,
    status: str,
    method: str,
    marked_by: str | None,
    confidence: float | None = None,
) -> dict[str, Any]:
    existing = row(conn.execute(
        "SELECT * FROM records WHERE session_id = ? AND student_id = ?", (session["id"], student_id)
    ).fetchone())
    ts = now_iso()
    if existing:
        conn.execute(
            # A new mark replaces any earlier face evidence (face_mark re-adds its own).
            "UPDATE records SET status = ?, method = ?, marked_at = ?, marked_by = ?, confidence = ?,"
            " face_distance = NULL, liveness = NULL WHERE id = ?",
            (status, method, ts, marked_by, confidence, existing["id"]),
        )
        existing.update(status=status, method=method, marked_at=ts, marked_by=marked_by, confidence=confidence)
        return existing
    inst_id = session.get("institution_id") or DEFAULT_INSTITUTION_ID
    rec = {
        "id": new_id("rec"), "session_id": session["id"], "student_id": student_id,
        "class_id": session["class_id"], "status": status, "marked_at": ts, "method": method,
        "confidence": confidence, "marked_by": marked_by, "institution_id": inst_id,
    }
    conn.execute(
        """INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method, confidence, marked_by, institution_id)
           VALUES (:id, :session_id, :student_id, :class_id, :status, :marked_at, :method, :confidence, :marked_by, :institution_id)""",
        rec,
    )
    return rec


def finalize_absences(
    conn: sqlite3.Connection,
    session: dict[str, Any],
    out_marked: list[tuple[str, str]] | None = None,
) -> int:
    """Every enrolled student without a record gets ABSENT (or EXCUSED if on approved leave)."""
    day = session["start_time"][:10]
    have = {r[0] for r in conn.execute("SELECT student_id FROM records WHERE session_id = ?", (session["id"],))}
    count = 0
    inst_id = session.get("institution_id") or DEFAULT_INSTITUTION_ID
    for sid in enrolled_student_ids(conn, session["class_id"], on_date=day, batch_id=session.get("batch_id")):
        if sid in have:
            continue
        status = "EXCUSED" if has_approved_leave(conn, sid, day) else "ABSENT"
        conn.execute(
            "INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method, institution_id) VALUES (?,?,?,?,?,?, 'MANUAL', ?)",
            (new_id("rec"), session["id"], sid, session["class_id"], status, now_iso(), inst_id),
        )
        if out_marked is not None:
            out_marked.append((sid, status))
        count += 1
    return count


def deliver_alert(
    to_email: str,
    subject: str,
    body: str,
    *,
    student_id: str | None = None,
    channel: str = "EMAIL",
    idempotency_key: str | None = None,
) -> tuple[str, str | None]:
    """Deliver an alert via SMTP email and/or ALERT_WEBHOOK_URL (WhatsApp/SMS gateway)."""
    webhook_headers = {"Content-Type": "application/json"}
    if idempotency_key:
        webhook_headers["Idempotency-Key"] = idempotency_key
    webhook_payload = {
        "channel": channel,
        "student_id": student_id,
        "recipient": to_email,
        "subject": subject,
        "body": body,
        **({"idempotency_key": idempotency_key} if idempotency_key else {}),
    }

    if channel in ("SMS", "WHATSAPP"):
        if not settings.alert_webhook_url:
            return "QUEUED", None
        try:
            req = urllib.request.Request(
                settings.alert_webhook_url,
                data=json.dumps(webhook_payload).encode(),
                headers=webhook_headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
            return "SENT", None
        except Exception as exc:  # noqa: BLE001
            return "FAILED", str(exc)[:300]

    # EMAIL / EARLY_WARNING: send via SMTP if configured, and optionally ping webhook.
    status, error = "QUEUED", None
    if settings.smtp_host:
        try:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to_email, subject
            if idempotency_key:
                msg["Message-ID"] = f"<{idempotency_key}@attendpulse.local>"
            msg.set_content(body)
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password or "")
                smtp.send_message(msg)
            status = "SENT"
        except Exception as exc:  # noqa: BLE001
            status, error = "FAILED", str(exc)[:300]
    if settings.alert_webhook_url:
        try:
            req = urllib.request.Request(
                settings.alert_webhook_url,
                data=json.dumps(webhook_payload).encode(),
                headers=webhook_headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
            if status == "QUEUED":
                status = "SENT"
        except Exception as exc:  # noqa: BLE001
            if status == "QUEUED":
                status, error = "FAILED", str(exc)[:300]
    return status, error


def get_institution_threshold(conn: sqlite3.Connection, institution_id: str) -> float:
    r = conn.execute("SELECT min_attendance_threshold FROM institutions WHERE id = ?", (institution_id,)).fetchone()
    if r and r[0] is not None:
        return float(r[0])
    return float(get_setting(conn, "min_attendance_threshold", 0.75))


def get_institution_policy(conn: sqlite3.Connection, institution_id: str) -> dict[str, Any]:
    """Return the institution's attendance policy (sensible defaults based on SCHOOL vs COLLEGE mode)."""
    r = row(conn.execute("SELECT * FROM attendance_policies WHERE institution_id = ?", (institution_id,)).fetchone())
    if r:
        return {
            "institution_id": institution_id,
            "attendance_mode": r["attendance_mode"],
            "allow_half_day": bool(r["allow_half_day"]),
            "half_day_credit": float(r["half_day_credit"]),
            "late_grace_minutes": int(r["late_grace_minutes"]),
            "late_credit": float(r["late_credit"]),
            "excused_counts_as_present": bool(r["excused_counts_as_present"]),
            "min_theory_threshold": float(r.get("min_theory_threshold") or 0.75),
            "min_practical_threshold": float(r.get("min_practical_threshold") or 0.80),
            "min_tutorial_threshold": float(r.get("min_tutorial_threshold") or 0.75),
            "evaluate_components_independently": bool(r.get("evaluate_components_independently")),
            "updated_at": r.get("updated_at"),
        }
    inst = row(conn.execute("SELECT institution_type FROM institutions WHERE id = ?", (institution_id,)).fetchone())
    is_school = bool(inst and inst.get("institution_type") == "SCHOOL")
    return {
        "institution_id": institution_id,
        "attendance_mode": "DAILY" if is_school else "LECTURE",
        "allow_half_day": is_school,
        "half_day_credit": 0.5,
        "late_grace_minutes": 10,
        "late_credit": 1.0,
        "excused_counts_as_present": True,
        "min_theory_threshold": 0.75,
        "min_practical_threshold": 0.80,
        "min_tutorial_threshold": 0.75,
        "evaluate_components_independently": False,
        "updated_at": None,
    }


def status_credit(status: str, policy: dict[str, Any]) -> float:
    if status == "PRESENT":
        return 1.0
    if status == "HALF_DAY":
        return float(policy.get("half_day_credit", 0.5))
    if status == "LATE":
        return float(policy.get("late_credit", 1.0))
    if status == "EXCUSED":
        return 1.0 if policy.get("excused_counts_as_present", True) else 0.0
    return 0.0


def active_term(conn: sqlite3.Connection, institution_id: str) -> dict[str, Any] | None:
    return row(
        conn.execute(
            "SELECT * FROM academic_terms WHERE status = 'ACTIVE' AND institution_id = ? ORDER BY start_date DESC, created_at DESC LIMIT 1",
            (institution_id,),
        ).fetchone()
    )


def active_term_id(conn: sqlite3.Connection, institution_id: str) -> str | None:
    term = active_term(conn, institution_id)
    return term["id"] if term else None


def resolve_term_id_for_date(conn: sqlite3.Connection, lecture_date: str, institution_id: str) -> str | None:
    """Return the term containing lecture_date (YYYY-MM-DD) for the institution, preferring an ACTIVE term on overlap."""
    r = conn.execute(
        """SELECT id FROM academic_terms
           WHERE institution_id = ? AND start_date <= ? AND end_date >= ?
           ORDER BY CASE WHEN status = 'ACTIVE' THEN 0 ELSE 1 END, start_date DESC, created_at DESC
           LIMIT 1""",
        (institution_id, lecture_date, lecture_date),
    ).fetchone()
    return r[0] if r else None


def term_record_filter(
    conn: sqlite3.Connection,
    record_alias: str = "r",
    session_alias: str = "s",
    *,
    institution_id: str,
) -> tuple[str, tuple[Any, ...]]:
    """SQL predicate + params scoping attendance records to the active term when terms are configured."""
    term = active_term(conn, institution_id)
    if term is not None:
        return (
            f"({session_alias}.term_id = ? OR ({session_alias}.term_id IS NULL "
            f"AND substr(COALESCE({session_alias}.start_time, {record_alias}.marked_at), 1, 10) BETWEEN ? AND ?))",
            (term["id"], term["start_date"], term["end_date"]),
        )
    if conn.execute("SELECT 1 FROM academic_terms WHERE institution_id = ? LIMIT 1", (institution_id,)).fetchone() is not None:
        return ("1 = 0", ())
    return ("1 = 1", ())


def check_early_warnings(
    conn: sqlite3.Connection,
    class_id: str,
    *,
    pending_out: list[dict[str, Any]] | None = None,
) -> int:
    """Queue automated early-warning notices for enrolled students below threshold + 5%."""
    cls_row = conn.execute("SELECT institution_id FROM classes WHERE id = ?", (class_id,)).fetchone()
    inst_id = cls_row[0] if cls_row else DEFAULT_INSTITUTION_ID
    sids = enrolled_student_ids(conn, class_id)
    if not sids:
        return 0
    threshold = get_institution_threshold(conn, inst_id)
    policy = get_institution_policy(conn, inst_id)
    warn_cutoff = threshold + 0.05
    placeholders = ", ".join("?" for _ in sids)
    term_clause, term_params = term_record_filter(conn, "r", "s", institution_id=inst_id)
    raw_records = conn.execute(
        f"""SELECT r.student_id, r.status
            FROM records r
            LEFT JOIN sessions s ON s.id = r.session_id
            WHERE r.student_id IN ({placeholders}) AND {term_clause}""",
        (*sids, *term_params),
    ).fetchall()
    stats_map: dict[str, list[float]] = {}
    for rec in raw_records:
        sid = rec["student_id"]
        bucket = stats_map.setdefault(sid, [0.0, 0.0])
        bucket[0] += status_credit(rec["status"], policy)
        bucket[1] += 1.0
    stats = [{"student_id": sid, "attended": vals[0], "total": vals[1]} for sid, vals in stats_map.items()]

    recent_cutoff = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
    recent = {
        r[0]
        for r in conn.execute(
            f"SELECT DISTINCT student_id FROM notifications WHERE channel = 'EARLY_WARNING' AND created_at >= ? AND student_id IN ({placeholders})",
            (recent_cutoff, *sids),
        ).fetchall()
    }
    students_by_id = {
        r["id"]: r
        for r in rows(
            conn.execute(f"SELECT id, name, email FROM students WHERE id IN ({placeholders})", tuple(sids)).fetchall()
        )
    }

    queued = 0
    target_pct = round(threshold * 100)
    for st in stats:
        sid = st["student_id"]
        total = int(st["total"] or 0)
        attended = round(float(st["attended"] or 0.0), 2)
        if total < 5 or sid in recent:
            continue
        ratio = attended / total
        if ratio >= warn_cutoff:
            continue
        stu = students_by_id.get(sid)
        if not stu:
            continue
        pct = round(ratio * 100, 1)
        att_fmt = f"{int(attended)}" if float(attended).is_integer() else f"{attended:g}"
        if ratio < threshold:
            subject = f"Attendance Alert: {pct}% (below {target_pct}%)"
            if threshold >= 1.0 - 1e-9:
                body = (
                    f"Hi {stu['name']}, your overall attendance has dropped to {pct}% ({att_fmt}/{total}), "
                    f"below the {target_pct}% requirement."
                )
            else:
                needed = max(1, math.ceil((threshold * total - attended) / (1 - threshold) - 1e-9))
                body = (
                    f"Hi {stu['name']}, your overall attendance has dropped to {pct}% ({att_fmt}/{total}). "
                    f"Attend the next {needed} consecutive classes to recover to {target_pct}%."
                )
        else:
            subject = f"Early Warning: Attendance at {pct}% (nearing {target_pct}%)"
            body = (
                f"Hi {stu['name']}, your overall attendance is {pct}% ({att_fmt}/{total}), "
                f"close to the {target_pct}% minimum. Avoid missing upcoming lectures."
            )
        ntf_id = new_id("ntf")
        conn.execute(
            "INSERT INTO notifications(id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ntf_id, sid, stu["email"], "EARLY_WARNING", subject, body, "QUEUED", None, now_iso(), inst_id),
        )
        if pending_out is not None:
            pending_out.append({
                "id": ntf_id,
                "student_id": sid,
                "email": stu["email"],
                "subject": subject,
                "body": body,
            })
        queued += 1
    return queued


def flush_queued_alerts(pending: list[dict[str, Any]] | None = None, *, claim_ttl_seconds: int = 300) -> None:
    """Atomically claim and deliver queued or stale SENDING early-warning alerts.

    Reuses the same notification ID (`idempotency_key`) on retry. Webhook providers
    can deduplicate via `Idempotency-Key`; SMTP `Message-ID` is best-effort only, so
    recovering an expired `SENDING` claim can send a duplicate email if the prior
    worker crashed after SMTP handoff but before persisting `SENT`.
    """
    if not settings.smtp_host and not settings.alert_webhook_url:
        return
    stale_cutoff = (datetime.now() - timedelta(seconds=claim_ttl_seconds)).isoformat(timespec="seconds")
    if pending is None:
        with transaction(write=False) as conn:
            pending = [
                {
                    "id": r["id"],
                    "student_id": r["student_id"],
                    "email": r["recipient"],
                    "subject": r["subject"],
                    "body": r["body"],
                    "channel": r["channel"],
                }
                for r in rows(
                    conn.execute(
                        """SELECT id, student_id, recipient, channel, subject, body
                           FROM notifications
                           WHERE channel IN ('EARLY_WARNING', 'FACULTY_LEAVE_STATUS', 'PARENT_COMMUNICATION', 'DOCUMENT_REMINDER', 'GUARDIAN_VERIFY', 'MONTHLY_REPORT')
                             AND (status = 'QUEUED' OR (status = 'SENDING' AND (claimed_at IS NULL OR claimed_at <= ?)))""",
                        (stale_cutoff,),
                    ).fetchall()
                )
            ]
    for item in pending:
        claim_time = now_iso()
        with transaction() as conn:
            cur = conn.execute(
                """UPDATE notifications
                   SET status = 'SENDING', claimed_at = ?
                   WHERE id = ?
                     AND (status = 'QUEUED' OR (status = 'SENDING' AND (claimed_at IS NULL OR claimed_at <= ?)))""",
                (claim_time, item["id"], stale_cutoff),
            )
            if cur.rowcount != 1:
                continue
            # Recheck guardian email ownership before sending any confidential monthly report.
            if item.get("channel") == "MONTHLY_REPORT":
                gv_ok = conn.execute(
                    """SELECT 1 FROM guardian_verifications
                       WHERE student_id = ? AND LOWER(guardian_email) = LOWER(?) AND status = 'VERIFIED'""",
                    (item["student_id"], (item["email"] or "").strip()),
                ).fetchone()
                if not gv_ok:
                    err_msg = "Guardian email is no longer verified; delivery skipped."
                    conn.execute("UPDATE notifications SET status = 'SKIPPED', error = ? WHERE id = ?", (err_msg, item["id"]))
                    conn.execute(
                        "UPDATE monthly_report_deliveries SET status = 'SKIPPED_UNVERIFIED', error = ?, updated_at = ? WHERE notification_id = ?",
                        (err_msg, claim_time, item["id"]),
                    )
                    continue
        status, error = deliver_alert(
            item["email"],
            item["subject"],
            item["body"],
            student_id=item["student_id"],
            channel=item.get("channel", "EARLY_WARNING"),
            idempotency_key=item["id"],
        )
        with transaction() as conn:
            conn.execute("UPDATE notifications SET status = ?, error = ? WHERE id = ?", (status, error, item["id"]))
            if item.get("channel") == "MONTHLY_REPORT":
                conn.execute(
                    "UPDATE monthly_report_deliveries SET status = ?, error = ?, updated_at = ? WHERE notification_id = ?",
                    (status, error, now_iso(), item["id"]),
                )


def close_session(
    conn: sqlite3.Connection,
    session: dict[str, Any],
    *,
    pending_alerts: list[dict[str, Any]] | None = None,
) -> int:
    conn.execute("UPDATE sessions SET status = 'CLOSED', end_time = ? WHERE id = ?", (now_iso(), session["id"]))
    absent = finalize_absences(conn, session)
    check_early_warnings(conn, session["class_id"], pending_out=pending_alerts)
    return absent


def get_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    return row(conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone())


def subject_name_for_class(conn: sqlite3.Connection, class_id: str) -> str:
    r = conn.execute(
        "SELECT s.name FROM classes c JOIN subjects s ON s.id = c.subject_id WHERE c.id = ?", (class_id,)
    ).fetchone()
    return r[0] if r else "Class"


def add_announcement(
    conn: sqlite3.Connection,
    title: str,
    content: str,
    category: str,
    author: str,
    institution_id: str,
) -> dict:
    ann = {
        "id": new_id("ann"), "title": title, "content": content, "date": now_iso()[:10],
        "category": category, "author": author, "institution_id": institution_id,
    }
    conn.execute(
        "INSERT INTO announcements(id, title, content, date, category, author, institution_id) VALUES (:id, :title, :content, :date, :category, :author, :institution_id)",
        ann,
    )
    return ann


def log_audit(
    conn: sqlite3.Connection,
    actor: Any,
    action: str,
    *,
    student_id: str | None = None,
    session_id: str | None = None,
    class_id: str | None = None,
    old_status: str | None = None,
    new_status: str | None = None,
    reason: str | None = None,
    institution_id: str | None = None,
) -> str:
    user = getattr(actor, "user", None) or {}
    inst_id = institution_id or getattr(actor, "institution_id", None) or user.get("institution_id")
    if not inst_id:
        raise ValueError("institution_id is required for audit logging")
    audit_id = new_id("aud")
    conn.execute(
        """INSERT INTO audit_logs
           (id, actor_id, actor_name, actor_role, action, student_id, session_id, class_id, old_status, new_status, reason, created_at, institution_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            audit_id,
            user.get("id", "system"),
            user.get("name", "System"),
            user.get("role", "SYSTEM"),
            action,
            student_id,
            session_id,
            class_id,
            old_status,
            new_status,
            reason,
            now_iso(),
            inst_id,
        ),
    )
    return audit_id


def all_rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    return rows(conn.execute(sql, params).fetchall())
