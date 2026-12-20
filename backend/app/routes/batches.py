"""Phase 9.4: Practical, Laboratory & Tutorial Batch Management (subdivisions of existing classes)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_class_access, require_college_mode, require_permission, require_roles
from ..services import all_rows, enrolled_student_ids, get_institution_policy, get_institution_threshold, log_audit, status_credit, term_record_filter

router = APIRouter(prefix="/api/batches", tags=["batches"])

BatchType = Literal["PRACTICAL", "LAB", "TUTORIAL", "WORKSHOP"]


class BatchIn(BaseModel):
    class_id: str = Field(min_length=1)
    term_id: str | None = None
    name: str = Field(min_length=1, max_length=40)
    batch_type: BatchType = "PRACTICAL"
    faculty_id: str | None = None
    room: str = ""
    day_of_week: str = ""
    schedule_time: str = ""
    duration_hours: float = Field(default=2.0, gt=0, le=12)
    capacity: int | None = Field(default=None, ge=1, le=500)


class AutoSplitIn(BaseModel):
    class_id: str = Field(min_length=1)
    term_id: str | None = None
    num_batches: int = Field(ge=2, le=20)
    prefix: str = Field(default="B", max_length=12)
    strategy: Literal["ROLL_NUMBER", "NAME", "EQUAL"] = "ROLL_NUMBER"
    batch_type: BatchType = "PRACTICAL"
    capacity: int | None = Field(default=None, ge=1, le=500)


class BatchMemberIn(BaseModel):
    student_id: str = Field(min_length=1)
    effective_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ExperimentIn(BaseModel):
    class_id: str = Field(min_length=1)
    batch_id: str | None = None
    session_id: str | None = None
    experiment_number: int = Field(ge=1, le=100)
    title: str = Field(min_length=1, max_length=200)
    status: Literal["PENDING", "COMPLETED"] = "PENDING"
    conducted_date: str | None = None
    notes: str | None = Field(default=None, max_length=1000)


@router.get("")
def list_batches(
    class_id: str | None = Query(default=None),
    term_id: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    today = now_iso()[:10]
    with transaction(write=False) as conn:
        sql = """SELECT b.*, c.semester, c.division, s.name AS subject_name, s.code AS subject_code,
                        f.name AS faculty_name
                 FROM class_batches b
                 JOIN classes c ON c.id = b.class_id
                 JOIN subjects s ON s.id = c.subject_id
                 LEFT JOIN faculty f ON f.id = COALESCE(NULLIF(b.faculty_id, ''), c.faculty_id)
                 WHERE b.institution_id = ?"""
        params: list = [actor.institution_id]
        if class_id:
            sql += " AND b.class_id = ?"
            params.append(class_id)
        if term_id:
            sql += " AND (b.term_id = ? OR b.term_id IS NULL)"
            params.append(term_id)
        if actor.department_id:
            sql += " AND s.department_id = ?"
            params.append(actor.department_id)
        sql += " ORDER BY s.code, c.semester, c.division, b.name"
        batches = all_rows(conn, sql, tuple(params))
        for b in batches:
            cnt = conn.execute(
                """SELECT COUNT(*) FROM batch_memberships
                   WHERE batch_id = ?
                     AND (effective_from IS NULL OR effective_from <= ?)
                     AND (effective_to IS NULL OR effective_to >= ?)""",
                (b["id"], today, today),
            ).fetchone()[0]
            b["member_count"] = cnt
            b["over_capacity"] = b.get("capacity") is not None and cnt > int(b["capacity"])
    return {"batches": batches}


@router.post("")
def create_batch(body: BatchIn, actor: Actor = Depends(current_actor)):
    require_college_mode(actor, "Batches & lab management")
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    with transaction() as conn:
        cls = require_class_access(conn, actor, body.class_id)
        bid = new_id("bat")
        ts = now_iso()
        conn.execute(
            """INSERT INTO class_batches
               (id, institution_id, class_id, term_id, name, batch_type, faculty_id, room, day_of_week, schedule_time, duration_hours, capacity, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                bid, actor.institution_id, cls["id"], body.term_id,
                body.name.strip().upper(), body.batch_type, body.faculty_id or cls["faculty_id"],
                body.room.strip(), body.day_of_week.strip(), body.schedule_time.strip(),
                body.duration_hours, body.capacity, ts,
            ),
        )
        log_audit(conn, actor, "BATCH_CREATED", class_id=cls["id"], reason=f"{body.name.strip().upper()} ({body.batch_type})")
        created = row(conn.execute("SELECT * FROM class_batches WHERE id = ?", (bid,)).fetchone())
    return created


@router.delete("/{batch_id}")
def delete_batch(batch_id: str, actor: Actor = Depends(current_actor)):
    require_college_mode(actor, "Batches & lab management")
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    with transaction() as conn:
        b = row(conn.execute("SELECT * FROM class_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Batch not found.")
        conn.execute("DELETE FROM class_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id))
        log_audit(conn, actor, "BATCH_DELETED", class_id=b["class_id"], reason=b["name"])
    return {"ok": True}


@router.post("/auto-split")
def auto_split_class(body: AutoSplitIn, actor: Actor = Depends(current_actor)):
    """Automatically divide a class's enrolled students into N balanced batches."""
    require_college_mode(actor, "Batches & lab management")
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    today = now_iso()[:10]
    with transaction() as conn:
        cls = require_class_access(conn, actor, body.class_id)
        sids = enrolled_student_ids(conn, cls["id"], on_date=today)
        if not sids:
            raise HTTPException(400, "No enrolled students found in this class to split.")
        ph = ", ".join("?" for _ in sids)
        students = all_rows(conn, f"SELECT id, name, roll_number FROM students WHERE id IN ({ph})", tuple(sids))
        if body.strategy == "NAME":
            students.sort(key=lambda s: s["name"].lower())
        else:
            students.sort(key=lambda s: (len(s["roll_number"]), s["roll_number"].lower()))

        ts = now_iso()
        created_batches = []
        chunks: list[list[dict]] = [[] for _ in range(body.num_batches)]
        if body.strategy == "EQUAL":
            for i, stu in enumerate(students):
                chunks[i % body.num_batches].append(stu)
        else:
            size = len(students)
            base, rem = divmod(size, body.num_batches)
            offset = 0
            for i in range(body.num_batches):
                take = base + (1 if i < rem else 0)
                chunks[i] = students[offset:offset + take]
                offset += take

        prefix = (body.prefix or cls["division"] or "B").strip().upper()
        for i, chunk in enumerate(chunks, start=1):
            bid = new_id("bat")
            bname = f"{prefix}{i}"
            conn.execute(
                """INSERT INTO class_batches
                   (id, institution_id, class_id, term_id, name, batch_type, faculty_id, room, day_of_week, schedule_time, duration_hours, capacity, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (bid, actor.institution_id, cls["id"], body.term_id, bname, body.batch_type, cls["faculty_id"], "", "", "", 2.0, body.capacity, ts),
            )
            for stu in chunk:
                conn.execute(
                    """INSERT INTO batch_memberships (id, institution_id, batch_id, student_id, effective_from, effective_to)
                       VALUES (?,?,?,?,?,NULL)""",
                    (new_id("bm"), actor.institution_id, bid, stu["id"], today),
                )
            created_batches.append({"id": bid, "name": bname, "member_count": len(chunk)})
        log_audit(conn, actor, "BATCH_AUTO_SPLIT", class_id=cls["id"], reason=f"Split {len(students)} students into {body.num_batches} batches ({body.strategy})")
    return {"batches": created_batches, "total_students": len(students)}


@router.get("/{batch_id}/members")
def list_batch_members(
    batch_id: str,
    on_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    actor: Actor = Depends(current_actor),
):
    check_date = on_date or now_iso()[:10]
    with transaction(write=False) as conn:
        b = row(conn.execute("SELECT * FROM class_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Batch not found.")
        members = all_rows(
            conn,
            """SELECT bm.*, s.name, s.roll_number, s.enrollment_number
               FROM batch_memberships bm
               JOIN students s ON s.id = bm.student_id
               WHERE bm.batch_id = ? AND bm.institution_id = ?
                 AND (bm.effective_from IS NULL OR bm.effective_from <= ?)
                 AND (bm.effective_to IS NULL OR bm.effective_to >= ?)
               ORDER BY s.roll_number""",
            (batch_id, actor.institution_id, check_date, check_date),
        )
    return {"members": members}


@router.post("/{batch_id}/members")
def assign_student_to_batch(batch_id: str, body: BatchMemberIn, actor: Actor = Depends(current_actor)):
    """Assign or transfer a student to a batch while preserving prior batch membership history."""
    require_college_mode(actor, "Batches & lab management")
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    eff_from = body.effective_from or now_iso()[:10]
    with transaction() as conn:
        b = row(conn.execute("SELECT * FROM class_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Batch not found.")
        stu = row(conn.execute("SELECT id, name FROM students WHERE id = ? AND institution_id = ?", (body.student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found in this institution.")
        # End active membership in other batches of the same class (preserves history)
        conn.execute(
            """UPDATE batch_memberships SET effective_to = ?
               WHERE student_id = ? AND institution_id = ? AND batch_id != ?
                 AND batch_id IN (SELECT id FROM class_batches WHERE class_id = ?)
                 AND effective_to IS NULL""",
            (eff_from, body.student_id, actor.institution_id, batch_id, b["class_id"]),
        )
        existing = row(
            conn.execute("SELECT id FROM batch_memberships WHERE batch_id = ? AND student_id = ?", (batch_id, body.student_id)).fetchone()
        )
        if existing:
            conn.execute(
                "UPDATE batch_memberships SET effective_from = ?, effective_to = NULL WHERE id = ?",
                (eff_from, existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO batch_memberships (id, institution_id, batch_id, student_id, effective_from, effective_to) VALUES (?,?,?,?,?,NULL)",
                (new_id("bm"), actor.institution_id, batch_id, body.student_id, eff_from),
            )
        log_audit(conn, actor, "BATCH_MEMBER_ASSIGNED", student_id=body.student_id, class_id=b["class_id"], reason=f"Assigned to batch {b['name']}")
    return {"ok": True}


@router.get("/conflicts")
def batch_conflicts(actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    today = now_iso()[:10]
    conflicts: list[dict] = []
    with transaction(write=False) as conn:
        batches = all_rows(conn, "SELECT * FROM class_batches WHERE institution_id = ?", (actor.institution_id,))
        member_sets: dict[str, set[str]] = {}
        for b in batches:
            sids = {
                r[0]
                for r in conn.execute(
                    "SELECT student_id FROM batch_memberships WHERE batch_id = ? AND (effective_to IS NULL OR effective_to >= ?)",
                    (b["id"], today),
                ).fetchall()
            }
            member_sets[b["id"]] = sids
        for i, a in enumerate(batches):
            cnt = len(member_sets[a["id"]])
            if a.get("capacity") is not None and cnt > int(a["capacity"]):
                conflicts.append({"type": "CAPACITY", "detail": f"Batch {a['name']} has {cnt} students (capacity {a['capacity']})."})
            for b in batches[i + 1:]:
                if a.get("day_of_week") and a["day_of_week"].lower() == (b.get("day_of_week") or "").lower():
                    if a.get("schedule_time") and a["schedule_time"] == b.get("schedule_time"):
                        if a.get("room") and a["room"].lower() == (b.get("room") or "").lower():
                            conflicts.append({"type": "ROOM_OVERLAP", "detail": f"Lab/Room {a['room']} double-booked: {a['name']} and {b['name']} on {a['day_of_week']} {a['schedule_time']}."})
                        if a.get("faculty_id") and a["faculty_id"] == b.get("faculty_id"):
                            conflicts.append({"type": "FACULTY_OVERLAP", "detail": f"Faculty double-booked: {a['name']} and {b['name']} on {a['day_of_week']} {a['schedule_time']}."})
                        shared = member_sets[a["id"]] & member_sets[b["id"]]
                        if shared:
                            conflicts.append({"type": "STUDENT_OVERLAP", "detail": f"{len(shared)} student(s) overlap between {a['name']} and {b['name']} on {a['day_of_week']} {a['schedule_time']}."})
    return {"conflicts": conflicts}


@router.get("/experiments")
def list_experiments(class_id: str | None = Query(default=None), actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        sql = "SELECT * FROM batch_experiments WHERE institution_id = ?"
        params: list = [actor.institution_id]
        if class_id:
            sql += " AND class_id = ?"
            params.append(class_id)
        sql += " ORDER BY experiment_number"
        items = all_rows(conn, sql, tuple(params))
    return {"experiments": items}


@router.post("/experiments")
def create_experiment(body: ExperimentIn, actor: Actor = Depends(current_actor)):
    require_college_mode(actor, "Batches & lab management")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction() as conn:
        cls = require_class_access(conn, actor, body.class_id)
        eid = new_id("exp")
        conn.execute(
            """INSERT INTO batch_experiments
               (id, institution_id, class_id, batch_id, session_id, experiment_number, title, status, conducted_date, notes, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                eid, actor.institution_id, cls["id"], body.batch_id, body.session_id,
                body.experiment_number, body.title.strip(), body.status,
                body.conducted_date or now_iso()[:10], body.notes, now_iso(),
            ),
        )
        created = row(conn.execute("SELECT * FROM batch_experiments WHERE id = ?", (eid,)).fetchone())
    return created


class ExperimentUpdateIn(BaseModel):
    status: Literal["PENDING", "COMPLETED"]
    conducted_date: str | None = None
    notes: str | None = Field(default=None, max_length=1000)


@router.put("/experiments/{exp_id}")
def update_experiment(exp_id: str, body: ExperimentUpdateIn, actor: Actor = Depends(current_actor)):
    require_college_mode(actor, "Batches & lab management")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction() as conn:
        exp = row(conn.execute("SELECT * FROM batch_experiments WHERE id = ? AND institution_id = ?", (exp_id, actor.institution_id)).fetchone())
        if not exp:
            raise HTTPException(404, "Experiment not found.")
        require_class_access(conn, actor, exp["class_id"])
        conn.execute(
            "UPDATE batch_experiments SET status = ?, conducted_date = ?, notes = ? WHERE id = ?",
            (body.status, body.conducted_date or exp.get("conducted_date") or now_iso()[:10], body.notes if body.notes is not None else exp.get("notes"), exp_id),
        )
        updated = row(conn.execute("SELECT * FROM batch_experiments WHERE id = ?", (exp_id,)).fetchone())
    return updated


@router.get("/analytics")
def batch_analytics(actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction(write=False) as conn:
        policy = get_institution_policy(conn, actor.institution_id)
        batches = all_rows(
            conn,
            """SELECT b.*, s.name AS subject_name, s.code AS subject_code
               FROM class_batches b
               JOIN classes c ON c.id = b.class_id
               JOIN subjects s ON s.id = c.subject_id
               WHERE b.institution_id = ?
               ORDER BY s.code, b.name""",
            (actor.institution_id,),
        )
        items = []
        for b in batches:
            recs = conn.execute(
                """SELECT r.status FROM records r
                   JOIN sessions sess ON sess.id = r.session_id
                   WHERE sess.batch_id = ? AND r.institution_id = ?""",
                (b["id"], actor.institution_id),
            ).fetchall()
            conducted = len(recs)
            credit = sum(status_credit(r[0], policy) for r in recs)
            pct = round((credit / conducted) * 100, 1) if conducted > 0 else None
            exps_done = conn.execute(
                "SELECT COUNT(*) FROM batch_experiments WHERE batch_id = ? AND status = 'COMPLETED'",
                (b["id"],),
            ).fetchone()[0]
            items.append({
                "batch_id": b["id"],
                "name": b["name"],
                "batch_type": b["batch_type"],
                "subject_code": b["subject_code"],
                "subject_name": b["subject_name"],
                "room": b.get("room") or "—",
                "conducted_marks": conducted,
                "attended_credit": round(credit, 2),
                "percentage": pct,
                "experiments_completed": exps_done,
            })
    return {"batches": items}


@router.get("/student-summary")
def student_batch_summary(
    term_id: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    require_roles(actor, "STUDENT")
    stu = actor.student
    if not stu:
        raise HTTPException(404, "Student profile not found.")
    today = now_iso()[:10]
    with transaction(write=False) as conn:
        policy = get_institution_policy(conn, actor.institution_id)
        overall_threshold = get_institution_threshold(conn, actor.institution_id)
        batches = all_rows(
            conn,
            """SELECT b.*, s.name AS subject_name, s.code AS subject_code, f.name AS faculty_name
               FROM batch_memberships bm
               JOIN class_batches b ON b.id = bm.batch_id
               JOIN classes c ON c.id = b.class_id
               JOIN subjects s ON s.id = c.subject_id
               LEFT JOIN faculty f ON f.id = COALESCE(NULLIF(b.faculty_id, ''), c.faculty_id)
               WHERE bm.student_id = ? AND bm.institution_id = ?
                 AND (bm.effective_from IS NULL OR bm.effective_from <= ?)
                 AND (bm.effective_to IS NULL OR bm.effective_to >= ?)""",
            (stu["id"], actor.institution_id, today, today),
        )
        # Filter strictly to finalized (CLOSED) sessions inside the active/selected academic term.
        if term_id:
            t_row = row(conn.execute("SELECT * FROM academic_terms WHERE id = ? AND institution_id = ?", (term_id, actor.institution_id)).fetchone())
            if not t_row:
                raise HTTPException(404, "Academic term not found.")
            term_clause = "(sess.term_id = ? OR (sess.term_id IS NULL AND substr(COALESCE(sess.start_time, r.marked_at), 1, 10) BETWEEN ? AND ?))"
            term_params: tuple = (t_row["id"], t_row["start_date"], t_row["end_date"])
        else:
            term_clause, term_params = term_record_filter(conn, "r", "sess", institution_id=actor.institution_id)

        recs = all_rows(
            conn,
            f"""SELECT COALESCE(sess.component_type, 'THEORY') AS comp, r.status
                FROM records r
                JOIN sessions sess ON sess.id = r.session_id
                WHERE r.student_id = ? AND r.institution_id = ?
                  AND sess.status = 'CLOSED'
                  AND {term_clause}""",
            (stu["id"], actor.institution_id, *term_params),
        )
        comp_stats: dict[str, dict] = {}
        for rec in recs:
            comp = rec["comp"]
            st = rec["status"]
            bucket = comp_stats.setdefault(comp, {"conducted": 0, "credit": 0.0})
            bucket["conducted"] += 1
            bucket["credit"] += status_credit(st, policy)
        threshold_by_comp = {
            "THEORY": float(policy["min_theory_threshold"]),
            "PRACTICAL": float(policy["min_practical_threshold"]),
            "LAB": float(policy["min_practical_threshold"]),
            "WORKSHOP": float(policy["min_practical_threshold"]),
            "TUTORIAL": float(policy["min_tutorial_threshold"]),
        }
        independent = bool(policy["evaluate_components_independently"])
        components = {}
        total_conducted = 0
        total_credit = 0.0
        for k, v in comp_stats.items():
            total_conducted += v["conducted"]
            total_credit += v["credit"]
            ratio = (v["credit"] / v["conducted"]) if v["conducted"] > 0 else 1.0
            req = threshold_by_comp.get(k, float(policy["min_theory_threshold"]))
            components[k] = {
                "conducted": v["conducted"],
                "attended": round(v["credit"], 2),
                "percentage": round(ratio * 100, 1),
                "threshold": req,
                "eligible": ratio + 1e-9 >= req,
            }
        if total_conducted == 0:
            overall_eligible: bool | None = None
            eligibility_status = "NO_RECORDS"
        elif independent:
            overall_eligible = all(c["eligible"] for c in components.values())
            eligibility_status = "ELIGIBLE" if overall_eligible else "INELIGIBLE"
        else:
            overall_ratio = total_credit / total_conducted
            overall_eligible = overall_ratio + 1e-9 >= overall_threshold
            eligibility_status = "ELIGIBLE" if overall_eligible else "INELIGIBLE"
        experiments = []
        if batches:
            bids = [b["id"] for b in batches]
            ph = ", ".join("?" for _ in bids)
            experiments = all_rows(
                conn,
                f"SELECT * FROM batch_experiments WHERE batch_id IN ({ph}) ORDER BY experiment_number",
                tuple(bids),
            )
    return {
        "batches": batches,
        "components": components,
        "overall_eligible": overall_eligible,
        "eligibility_status": eligibility_status,
        "thresholds": {
            "overall": overall_threshold,
            "theory": policy["min_theory_threshold"],
            "practical": policy["min_practical_threshold"],
            "tutorial": policy["min_tutorial_threshold"],
            "independent": independent,
        },
        "experiments": experiments,
    }
