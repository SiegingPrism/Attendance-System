"""Phase 9.7: Privacy-first Student & Faculty Document Management."""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import all_rows, log_audit
from ..storage import active_backend_name, build_storage_key, delete_private_bytes, get_private_bytes, put_private_bytes

router = APIRouter(prefix="/api/documents", tags=["documents"])

OwnerType = Literal["STUDENT", "FACULTY"]
DocCategory = Literal["ADMISSION", "EMPLOYMENT", "IDENTITY", "MEDICAL", "LEAVE", "CONDONATION", "OTHER"]

DEFAULT_ALLOWED_MIME = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
DATE_RE = r"^\d{4}-\d{2}-\d{2}$"


class RequirementIn(BaseModel):
    owner_type: OwnerType
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    category: DocCategory = "ADMISSION"
    is_required: bool = True
    expires: bool = False
    retention_days: int | None = Field(default=None, ge=1, le=36500)
    is_sensitive: bool = False
    requires_consent: bool = False
    max_size_mb: int = Field(default=5, ge=1, le=20)


class DocumentReviewIn(BaseModel):
    action: Literal["VERIFY", "REJECT"]
    comment: str = Field(default="", max_length=500)


class ConsentIn(BaseModel):
    consent_given: bool


def _log_doc_access(conn, actor: Actor, doc_id: str, action: str, reason: str | None = None) -> None:
    conn.execute(
        """INSERT INTO document_access_logs
           (id, institution_id, document_id, actor_id, actor_role, action, reason, created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (new_id("dal"), actor.institution_id, doc_id, actor.user["id"], actor.role, action, reason, now_iso()),
    )


def _owner_record(conn, institution_id: str, owner_type: str, owner_id: str) -> dict | None:
    if owner_type == "STUDENT":
        return row(
            conn.execute(
                "SELECT id, name, email, department_id FROM students WHERE id = ? AND institution_id = ?",
                (owner_id, institution_id),
            ).fetchone()
        )
    return row(
        conn.execute(
            "SELECT id, name, email, department_id FROM faculty WHERE id = ? AND institution_id = ?",
            (owner_id, institution_id),
        ).fetchone()
    )


def _validate_file_magic(mime_type: str, data: bytes) -> None:
    """Confirm actual file header bytes match the declared MIME type."""
    if mime_type == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise HTTPException(400, "File content does not match declared PDF type.")
    elif mime_type == "image/jpeg":
        if not data.startswith(b"\xff\xd8\xff"):
            raise HTTPException(400, "File content does not match declared JPEG type.")
    elif mime_type == "image/png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(400, "File content does not match declared PNG type.")
    elif mime_type == "image/webp":
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise HTTPException(400, "File content does not match declared WebP type.")


def _validate_linked_entity(conn, institution_id: str, owner_type: str, owner_id: str, entity_type: str | None, entity_id: str | None) -> None:
    et = (entity_type or "").strip().upper()
    eid = (entity_id or "").strip()
    if not et and not eid:
        return
    if et == "LEAVE":
        if not eid:
            raise HTTPException(400, "linked_entity_id is required when linking to LEAVE.")
        table = "leave_applications" if owner_type == "STUDENT" else "faculty_leave_requests"
        owner_col = "student_id" if owner_type == "STUDENT" else "faculty_id"
        rec = conn.execute(
            f"SELECT 1 FROM {table} WHERE id = ? AND {owner_col} = ? AND institution_id = ?",
            (eid, owner_id, institution_id),
        ).fetchone()
        if not rec:
            raise HTTPException(404, "Linked leave request not found for this owner.")
    elif et == "CONDONATION":
        if not eid or owner_type != "STUDENT":
            raise HTTPException(400, "CONDONATION documents must link to a valid student condonation request.")
        rec = conn.execute(
            "SELECT 1 FROM condonation_requests WHERE id = ? AND student_id = ? AND institution_id = ?",
            (eid, owner_id, institution_id),
        ).fetchone()
        if not rec:
            raise HTTPException(404, "Linked condonation request not found for this student.")
    else:
        raise HTTPException(400, f"Unsupported linked_entity_type '{et}'.")


def _faculty_has_student_scope(conn, actor: Actor, student_id: str) -> bool:
    if not actor.faculty:
        return False
    from ..services import enrolled_student_ids

    fid = actor.faculty["id"]
    today = datetime.now().date().isoformat()
    # Active enrollment on today's date in a class taught by this faculty member
    fac_classes = all_rows(
        conn,
        "SELECT id FROM classes WHERE faculty_id = ? AND institution_id = ?",
        (fid, actor.institution_id),
    )
    for cls in fac_classes:
        if student_id in enrolled_student_ids(conn, cls["id"], today):
            return True
    # Active Class Teacher / Coordinator for student's cohort (checks effective dates & term)
    stu = row(
        conn.execute(
            "SELECT semester, division, department_id FROM students WHERE id = ? AND institution_id = ?",
            (student_id, actor.institution_id),
        ).fetchone()
    )
    if stu:
        assignments = all_rows(
            conn,
            """SELECT ca.effective_from, ca.effective_to, t.start_date AS term_start, t.end_date AS term_end
               FROM cohort_assignments ca
               LEFT JOIN academic_terms t ON t.id = ca.term_id
               WHERE ca.institution_id = ? AND ca.faculty_id = ? AND ca.ended_at IS NULL
                 AND ca.semester = ? AND UPPER(ca.division) = UPPER(?)
                 AND (ca.department_id IS NULL OR ca.department_id = ?)""",
            (actor.institution_id, fid, stu["semester"], stu["division"], stu.get("department_id")),
        )
        for a in assignments:
            if a.get("effective_from") and a["effective_from"] > today:
                continue
            if a.get("effective_to") and a["effective_to"] < today:
                continue
            if a.get("term_start") and a["term_start"] > today:
                continue
            if a.get("term_end") and a["term_end"] < today:
                continue
            return True
    return False


def _can_access_document(conn, actor: Actor, doc: dict, *, for_write: bool = False) -> bool:
    if doc["institution_id"] != actor.institution_id:
        return False
    # Owner can always view/download/delete/update consent on their own document
    if actor.role == "STUDENT" and doc["owner_type"] == "STUDENT" and actor.student and actor.student["id"] == doc["owner_id"]:
        return True
    if actor.role == "FACULTY" and doc["owner_type"] == "FACULTY" and actor.faculty and actor.faculty["id"] == doc["owner_id"]:
        return True
    if actor.role == "SUPER_ADMIN":
        return True
    if actor.role == "ADMIN":
        needed_perm = "documents.manage" if for_write else "documents.view"
        if needed_perm not in actor.permissions and "documents.manage" not in actor.permissions:
            return False
        owner = _owner_record(conn, actor.institution_id, doc["owner_type"], doc["owner_id"])
        if actor.department_id:
            return bool(owner and owner.get("department_id") == actor.department_id)
        return True
    # Faculty can read ONLY non-identity supporting documents linked to a valid
    # LEAVE or CONDONATION request for a student within their assigned classes or cohort.
    if not for_write and actor.role == "FACULTY" and doc["owner_type"] == "STUDENT":
        et = (doc.get("linked_entity_type") or "").upper()
        eid = doc.get("linked_entity_id") or ""
        if et in ("LEAVE", "CONDONATION") and eid and doc.get("category") != "IDENTITY":
            table = "leave_applications" if et == "LEAVE" else "condonation_requests"
            exists = conn.execute(
                f"SELECT 1 FROM {table} WHERE id = ? AND student_id = ? AND institution_id = ?",
                (eid, doc["owner_id"], actor.institution_id),
            ).fetchone()
            if exists and _faculty_has_student_scope(conn, actor, doc["owner_id"]):
                return True
    return False


def _sanitize_doc(doc: dict) -> dict:
    """Strip internal storage key from API responses so clients never bypass auth."""
    out = dict(doc)
    out.pop("storage_key", None)
    return out


# ── Mode-specific Document Templates ─────────────────────────────────────────

SCHOOL_DOCUMENT_TEMPLATES: list[dict] = [
    {"code": "TRANSFER_CERT", "name": "Transfer Certificate (TC)", "category": "ADMISSION", "owner_type": "STUDENT", "is_required": True, "description": "Previous school transfer/leaving certificate."},
    {"code": "PROGRESS_REPORT", "name": "Progress Report Card", "category": "ADMISSION", "owner_type": "STUDENT", "is_required": False, "description": "Previous grade annual progress report."},
    {"code": "BIRTH_CERT", "name": "Birth Certificate", "category": "IDENTITY", "owner_type": "STUDENT", "is_required": True, "description": "Government-issued birth certificate for age verification."},
    {"code": "PARENT_MEDICAL_NOTE", "name": "Parent / Medical Leave Note", "category": "MEDICAL", "owner_type": "STUDENT", "is_required": False, "description": "Parent-signed absence note or doctor certificate."},
    {"code": "BONAFIDE_CERT", "name": "Bonafide Student Certificate", "category": "OTHER", "owner_type": "STUDENT", "is_required": False, "description": "School-issued bonafide certificate."},
]

COLLEGE_DOCUMENT_TEMPLATES: list[dict] = [
    {"code": "HALL_TICKET", "name": "Exam Hall Ticket / Admit Card", "category": "ADMISSION", "owner_type": "STUDENT", "is_required": False, "description": "Semester examination admit card."},
    {"code": "UNI_ID_CARD", "name": "University / College ID Card", "category": "IDENTITY", "owner_type": "STUDENT", "is_required": True, "description": "Official institution photo identity card."},
    {"code": "CONDONATION_APP", "name": "Attendance Condonation Application", "category": "CONDONATION", "owner_type": "STUDENT", "is_required": False, "description": "Formal request for shortage condonation."},
    {"code": "MEDICAL_CERT", "name": "Medical Certificate", "category": "MEDICAL", "owner_type": "STUDENT", "is_required": False, "description": "Registered practitioner certificate for medical leave."},
    {"code": "INTERNSHIP_OD_LETTER", "name": "Internship / On-Duty (OD) Letter", "category": "LEAVE", "owner_type": "STUDENT", "is_required": False, "description": "Approval letter for hackathons, placements, or internships."},
    {"code": "LEAVING_TRANSCRIPT", "name": "Leaving Certificate / Transcript", "category": "ADMISSION", "owner_type": "STUDENT", "is_required": True, "description": "Prior college leaving certificate or official transcript."},
]


@router.get("/templates")
def get_document_templates(
    owner_type: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    """Return recommended document requirement templates for the institution's mode (SCHOOL vs COLLEGE)."""
    inst_type = (actor.institution or {}).get("institution_type") or "COLLEGE"
    templates = SCHOOL_DOCUMENT_TEMPLATES if inst_type == "SCHOOL" else COLLEGE_DOCUMENT_TEMPLATES
    if owner_type in ("STUDENT", "FACULTY"):
        templates = [t for t in templates if t["owner_type"] == owner_type]
    return {"institution_type": inst_type, "templates": templates}


# ── Requirements ─────────────────────────────────────────────────────────────


@router.get("/requirements")
def list_requirements(
    owner_type: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    with transaction(write=False) as conn:
        sql = "SELECT * FROM document_requirements WHERE institution_id = ?"
        params: list = [actor.institution_id]
        if owner_type in ("STUDENT", "FACULTY"):
            sql += " AND owner_type = ?"
            params.append(owner_type)
        sql += " ORDER BY owner_type, is_required DESC, name"
        items = all_rows(conn, sql, tuple(params))
    return {"requirements": items, "storage_backend": active_backend_name()}


@router.post("/requirements")
def create_requirement(body: RequirementIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    code = body.code.strip().upper().replace(" ", "_")
    # Privacy default: IDENTITY and MEDICAL documents automatically mark sensitive & consent-required
    is_sensitive = body.is_sensitive or body.category in ("IDENTITY", "MEDICAL")
    requires_consent = body.requires_consent or is_sensitive
    with transaction() as conn:
        dup = conn.execute(
            "SELECT 1 FROM document_requirements WHERE institution_id = ? AND owner_type = ? AND code = ?",
            (actor.institution_id, body.owner_type, code),
        ).fetchone()
        if dup:
            raise HTTPException(409, f"Requirement code '{code}' already exists for {body.owner_type}.")
        rid = new_id("dreq")
        ts = now_iso()
        conn.execute(
            """INSERT INTO document_requirements
               (id, institution_id, owner_type, code, name, description, category, is_required,
                expires, retention_days, is_sensitive, requires_consent, allowed_mime_types, max_size_mb, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rid, actor.institution_id, body.owner_type, code, body.name.strip(),
                body.description.strip(), body.category, 1 if body.is_required else 0,
                1 if body.expires else 0, body.retention_days,
                1 if is_sensitive else 0, 1 if requires_consent else 0,
                "application/pdf,image/jpeg,image/png,image/webp", body.max_size_mb, ts,
            ),
        )
        log_audit(conn, actor, "DOCUMENT_REQ_CREATED", reason=f"{body.owner_type}:{code}")
        created = row(conn.execute("SELECT * FROM document_requirements WHERE id = ?", (rid,)).fetchone())
    return created


@router.delete("/requirements/{req_id}")
def delete_requirement(req_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        existing = row(
            conn.execute(
                "SELECT * FROM document_requirements WHERE id = ? AND institution_id = ?",
                (req_id, actor.institution_id),
            ).fetchone()
        )
        if not existing:
            raise HTTPException(404, "Document requirement not found.")
        in_use = conn.execute(
            "SELECT 1 FROM documents WHERE institution_id = ? AND requirement_id = ? AND deleted_at IS NULL",
            (actor.institution_id, req_id),
        ).fetchone()
        if in_use:
            raise HTTPException(409, "Cannot delete requirement while active documents reference it.")
        conn.execute("DELETE FROM document_requirements WHERE id = ?", (req_id,))
        log_audit(conn, actor, "DOCUMENT_REQ_DELETED", reason=f"{existing['owner_type']}:{existing['code']}")
    return {"ok": True}


# ── Documents CRUD, Upload, Download & Audit ─────────────────────────────────


@router.get("")
def list_documents(
    owner_type: str | None = Query(default=None),
    owner_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    linked_entity_type: str | None = Query(default=None),
    linked_entity_id: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    with transaction(write=False) as conn:
        sql = "SELECT * FROM documents WHERE institution_id = ? AND deleted_at IS NULL"
        params: list = [actor.institution_id]
        if owner_type in ("STUDENT", "FACULTY"):
            sql += " AND owner_type = ?"
            params.append(owner_type)
        if owner_id:
            sql += " AND owner_id = ?"
            params.append(owner_id)
        if status in ("PENDING", "VERIFIED", "REJECTED", "EXPIRED"):
            sql += " AND status = ?"
            params.append(status)
        if category:
            sql += " AND category = ?"
            params.append(category)
        if linked_entity_type:
            sql += " AND linked_entity_type = ?"
            params.append(linked_entity_type)
        if linked_entity_id:
            sql += " AND linked_entity_id = ?"
            params.append(linked_entity_id)
        sql += " ORDER BY created_at DESC LIMIT 300"
        raw_docs = all_rows(conn, sql, tuple(params))

        visible = [_sanitize_doc(d) for d in raw_docs if _can_access_document(conn, actor, d)]
        # Mark expired documents dynamically in response
        today = datetime.now().date().isoformat()
        for d in visible:
            if d.get("expires_at") and d["expires_at"] < today and d["status"] == "VERIFIED":
                d["status"] = "EXPIRED"
        # Attach owner name for display
        stu_names = {r["id"]: r["name"] for r in all_rows(conn, "SELECT id, name FROM students WHERE institution_id = ?", (actor.institution_id,))}
        fac_names = {r["id"]: r["name"] for r in all_rows(conn, "SELECT id, name FROM faculty WHERE institution_id = ?", (actor.institution_id,))}
        for d in visible:
            d["owner_name"] = (stu_names if d["owner_type"] == "STUDENT" else fac_names).get(d["owner_id"], d["owner_id"])
    return {"documents": visible}


@router.post("")
async def upload_document(
    file: UploadFile = File(...),
    owner_type: OwnerType = Form(...),
    owner_id: str = Form(...),
    category: DocCategory = Form("OTHER"),
    title: str = Form(..., min_length=2, max_length=160),
    requirement_id: str | None = Form(default=None),
    expires_at: str | None = Form(default=None),
    consent_given: bool = Form(default=False),
    linked_entity_type: str | None = Form(default=None),
    linked_entity_id: str | None = Form(default=None),
    previous_document_id: str | None = Form(default=None),
    actor: Actor = Depends(current_actor),
):
    # Authorization: owners upload their own; admins upload for owners inside their scope
    if actor.role == "STUDENT":
        if not (owner_type == "STUDENT" and actor.student and actor.student["id"] == owner_id):
            raise HTTPException(403, "Students can only upload their own documents.")
    elif actor.role == "FACULTY":
        if not (owner_type == "FACULTY" and actor.faculty and actor.faculty["id"] == owner_id):
            raise HTTPException(403, "Faculty can only upload their own documents.")
    elif actor.role in ("ADMIN", "SUPER_ADMIN"):
        pass
    else:
        raise HTTPException(403, "Not authorized to upload documents.")

    mime_type = (file.content_type or "application/octet-stream").strip().lower()
    if mime_type not in DEFAULT_ALLOWED_MIME:
        raise HTTPException(400, f"Unsupported file type '{mime_type}'. Allowed: PDF, JPEG, PNG, WebP.")

    data = await file.read()
    if not data:
        raise HTTPException(400, "Uploaded file is empty.")
    _validate_file_magic(mime_type, data)

    with transaction() as conn:
        owner = _owner_record(conn, actor.institution_id, owner_type, owner_id)
        if not owner:
            raise HTTPException(404, f"{owner_type.title()} not found in this institution.")
        if actor.role == "ADMIN":
            require_permission(actor, "documents.manage")
            if actor.department_id and owner.get("department_id") != actor.department_id:
                raise HTTPException(403, "Owner is outside your department.")
        _validate_linked_entity(conn, actor.institution_id, owner_type, owner_id, linked_entity_type, linked_entity_id)

        req = None
        is_sensitive = category in ("IDENTITY", "MEDICAL")
        requires_consent = is_sensitive
        max_bytes = 5 * 1024 * 1024
        retention_days: int | None = None
        if requirement_id:
            req = row(
                conn.execute(
                    "SELECT * FROM document_requirements WHERE id = ? AND institution_id = ? AND owner_type = ?",
                    (requirement_id, actor.institution_id, owner_type),
                ).fetchone()
            )
            if not req:
                raise HTTPException(404, "Document requirement not found.")
            is_sensitive = bool(req["is_sensitive"]) or is_sensitive
            requires_consent = bool(req["requires_consent"]) or requires_consent
            max_bytes = int(req.get("max_size_mb") or 5) * 1024 * 1024
            retention_days = req.get("retention_days")
            category = req["category"]

        if len(data) > max_bytes:
            raise HTTPException(400, f"File exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")

        if requires_consent and not consent_given:
            raise HTTPException(400, "Explicit privacy consent is required before uploading this sensitive document.")

        version = 1
        if previous_document_id:
            prev = row(
                conn.execute(
                    "SELECT id, version, owner_type, owner_id FROM documents WHERE id = ? AND institution_id = ?",
                    (previous_document_id, actor.institution_id),
                ).fetchone()
            )
            if not prev or prev["owner_id"] != owner_id or prev["owner_type"] != owner_type:
                raise HTTPException(404, "Previous document not found for resubmission.")
            version = int(prev["version"] or 1) + 1

        doc_id = new_id("doc")
        storage_key = build_storage_key(actor.institution_id, owner_type, owner_id, doc_id)
        backend_name = put_private_bytes(storage_key, data, mime_type)

        ts = now_iso()
        retention_until = None
        if retention_days:
            retention_until = (datetime.now().date() + timedelta(days=int(retention_days))).isoformat()

        safe_name = (file.filename or "document").replace("/", "_").replace("\\", "_")[:180]
        sha = hashlib.sha256(data).hexdigest()

        conn.execute(
            """INSERT INTO documents
               (id, institution_id, requirement_id, owner_type, owner_id, category, title, file_name,
                mime_type, file_size, sha256, storage_backend, storage_key, status,
                reviewer_id, review_comment, reviewed_at, expires_at, retention_until,
                consent_given, consent_by, consent_at, is_sensitive,
                linked_entity_type, linked_entity_id, version, previous_document_id,
                deleted_at, uploaded_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'PENDING', NULL,NULL,NULL, ?,?, ?,?,?,?, ?,?,?,?, NULL, ?,?,?)""",
            (
                doc_id, actor.institution_id, requirement_id, owner_type, owner_id, category,
                title.strip(), safe_name, mime_type, len(data), sha, backend_name, storage_key,
                (expires_at or "").strip() or None, retention_until,
                1 if consent_given else 0, actor.user["id"] if consent_given else None, ts if consent_given else None,
                1 if is_sensitive else 0,
                (linked_entity_type or "").strip().upper() or None,
                (linked_entity_id or "").strip() or None,
                version, previous_document_id,
                actor.user["id"], ts, ts,
            ),
        )
        _log_doc_access(conn, actor, doc_id, "RESUBMIT" if previous_document_id else "UPLOAD", reason=title.strip())
        created = row(conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())
    return _sanitize_doc(created)


@router.get("/{doc_id}/download")
def download_document(doc_id: str, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        doc = row(
            conn.execute(
                "SELECT * FROM documents WHERE id = ? AND institution_id = ? AND deleted_at IS NULL",
                (doc_id, actor.institution_id),
            ).fetchone()
        )
        if not doc:
            raise HTTPException(404, "Document not found.")
        if not _can_access_document(conn, actor, doc):
            raise HTTPException(403, "You do not have permission to access this document.")
        is_owner = (
            (actor.role == "STUDENT" and doc["owner_type"] == "STUDENT" and actor.student and actor.student["id"] == doc["owner_id"])
            or (actor.role == "FACULTY" and doc["owner_type"] == "FACULTY" and actor.faculty and actor.faculty["id"] == doc["owner_id"])
        )
        today = datetime.now().date().isoformat()
        if doc.get("retention_until") and doc["retention_until"] < today:
            raise HTTPException(410, "Document retention period has expired and access is blocked.")
        if doc.get("is_sensitive") and not doc.get("consent_given") and not is_owner:
            raise HTTPException(403, "Consent for this sensitive document has been withdrawn.")
        try:
            content = get_private_bytes(doc["storage_backend"], doc["storage_key"])
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        _log_doc_access(conn, actor, doc_id, "DOWNLOAD", reason="Authenticated private download")
    headers = {
        "Content-Disposition": f'attachment; filename="{doc["file_name"]}"',
        "Cache-Control": "no-store, private",
        "X-Content-Type-Options": "nosniff",
    }
    return Response(content=content, media_type=doc["mime_type"], headers=headers)


@router.put("/{doc_id}/review")
def review_document(doc_id: str, body: DocumentReviewIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "documents.manage")
    with transaction() as conn:
        doc = row(
            conn.execute(
                "SELECT * FROM documents WHERE id = ? AND institution_id = ? AND deleted_at IS NULL",
                (doc_id, actor.institution_id),
            ).fetchone()
        )
        if not doc:
            raise HTTPException(404, "Document not found.")
        if not _can_access_document(conn, actor, doc, for_write=True):
            raise HTTPException(403, "Document is outside your department.")
        new_status = "VERIFIED" if body.action == "VERIFY" else "REJECTED"
        ts = now_iso()
        conn.execute(
            """UPDATE documents
               SET status = ?, reviewer_id = ?, review_comment = ?, reviewed_at = ?, updated_at = ?
               WHERE id = ?""",
            (new_status, actor.user["id"], body.comment.strip() or None, ts, ts, doc_id),
        )
        _log_doc_access(conn, actor, doc_id, body.action, reason=body.comment.strip() or None)
        log_audit(conn, actor, f"DOCUMENT_{new_status}", reason=f"{doc['title']} ({doc_id})")
        updated = row(conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())
    return _sanitize_doc(updated)


@router.put("/{doc_id}/consent")
def update_document_consent(doc_id: str, body: ConsentIn, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        doc = row(
            conn.execute(
                "SELECT * FROM documents WHERE id = ? AND institution_id = ? AND deleted_at IS NULL",
                (doc_id, actor.institution_id),
            ).fetchone()
        )
        if not doc:
            raise HTTPException(404, "Document not found.")
        if not _can_access_document(conn, actor, doc, for_write=True):
            raise HTTPException(403, "You do not have permission to update consent for this document.")
        ts = now_iso()
        conn.execute(
            "UPDATE documents SET consent_given = ?, consent_by = ?, consent_at = ?, updated_at = ? WHERE id = ?",
            (1 if body.consent_given else 0, actor.user["id"], ts, ts, doc_id),
        )
        _log_doc_access(conn, actor, doc_id, "CONSENT_UPDATE", reason=f"consent_given={body.consent_given}")
        updated = row(conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())
    return _sanitize_doc(updated)


@router.delete("/{doc_id}")
def delete_document(doc_id: str, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        doc = row(
            conn.execute(
                "SELECT * FROM documents WHERE id = ? AND institution_id = ? AND deleted_at IS NULL",
                (doc_id, actor.institution_id),
            ).fetchone()
        )
        if not doc:
            raise HTTPException(404, "Document not found.")
        if not _can_access_document(conn, actor, doc, for_write=True):
            raise HTTPException(403, "You do not have permission to delete this document.")
        try:
            delete_private_bytes(doc["storage_backend"], doc["storage_key"])
        except RuntimeError as exc:
            raise HTTPException(502, f"Unable to confirm file deletion from private storage: {exc}") from exc
        ts = now_iso()
        conn.execute("UPDATE documents SET deleted_at = ?, updated_at = ? WHERE id = ?", (ts, ts, doc_id))
        _log_doc_access(conn, actor, doc_id, "DELETE", reason="File bytes purged and record soft-deleted")
        log_audit(conn, actor, "DOCUMENT_DELETED", reason=f"{doc['title']} ({doc_id})")
    return {"ok": True}


def purge_expired_retention_documents(
    *,
    institution_id: str | None = None,
    department_id: str | None = None,
) -> int:
    """Purge private storage bytes for documents whose retention_until date has passed.

    When called by an institution admin or HOD, pass institution_id (and department_id)
    so manual cleanup never affects other institutions or departments.
    """
    today = datetime.now().date().isoformat()
    purged = 0
    with transaction() as conn:
        sql = "SELECT * FROM documents WHERE deleted_at IS NULL AND retention_until IS NOT NULL AND retention_until < ?"
        params: list = [today]
        if institution_id:
            sql += " AND institution_id = ?"
            params.append(institution_id)
        expired = all_rows(conn, sql, tuple(params))
        ts = now_iso()
        for doc in expired:
            if department_id:
                owner = _owner_record(conn, doc["institution_id"], doc["owner_type"], doc["owner_id"])
                if not owner or owner.get("department_id") != department_id:
                    continue
            try:
                delete_private_bytes(doc["storage_backend"], doc["storage_key"])
            except RuntimeError:
                continue  # Leave record active so next cleanup run retries
            conn.execute("UPDATE documents SET deleted_at = ?, updated_at = ? WHERE id = ?", (ts, ts, doc["id"]))
            conn.execute(
                """INSERT INTO document_access_logs
                   (id, institution_id, document_id, actor_id, actor_role, action, reason, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (new_id("dal"), doc["institution_id"], doc["id"], "system-retention", "SYSTEM", "DELETE", "Retention period expired; bytes purged", ts),
            )
            purged += 1
    return purged


@router.post("/purge-expired")
def trigger_purge_expired(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "documents.manage")
    return {
        "ok": True,
        "purged": purge_expired_retention_documents(
            institution_id=actor.institution_id,
            department_id=actor.department_id,
        ),
    }


@router.get("/{doc_id}/audit")
def get_document_audit(doc_id: str, actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        doc = row(
            conn.execute(
                "SELECT * FROM documents WHERE id = ? AND institution_id = ?",
                (doc_id, actor.institution_id),
            ).fetchone()
        )
        if not doc:
            raise HTTPException(404, "Document not found.")
        if not _can_access_document(conn, actor, doc, for_write=True):
            raise HTTPException(403, "You do not have permission to view audit logs for this document.")
        logs = all_rows(
            conn,
            "SELECT * FROM document_access_logs WHERE document_id = ? AND institution_id = ? ORDER BY created_at DESC LIMIT 200",
            (doc_id, actor.institution_id),
        )
    return {"document_id": doc_id, "logs": logs}


# ── Compliance Report & Reminders ────────────────────────────────────────────


@router.get("/compliance")
def get_compliance_report(
    owner_type: OwnerType = Query(default="STUDENT"),
    expiring_within_days: int = Query(default=30, ge=1, le=365),
    actor: Actor = Depends(current_actor),
):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "documents.view")
    today = datetime.now().date().isoformat()
    soon = (datetime.now().date() + timedelta(days=expiring_within_days)).isoformat()
    with transaction(write=False) as conn:
        reqs = all_rows(
            conn,
            "SELECT * FROM document_requirements WHERE institution_id = ? AND owner_type = ? AND is_required = 1",
            (actor.institution_id, owner_type),
        )
        if owner_type == "STUDENT":
            sql = "SELECT id, name, email, department_id, roll_number AS identifier FROM students WHERE institution_id = ?"
        else:
            sql = "SELECT id, name, email, department_id, employee_id AS identifier FROM faculty WHERE institution_id = ?"
        params: list = [actor.institution_id]
        if actor.department_id:
            sql += " AND department_id = ?"
            params.append(actor.department_id)
        owners = all_rows(conn, sql, tuple(params))

        docs = all_rows(
            conn,
            "SELECT * FROM documents WHERE institution_id = ? AND owner_type = ? AND deleted_at IS NULL",
            (actor.institution_id, owner_type),
        )
        docs_by_owner: dict[str, list[dict]] = {}
        for d in docs:
            docs_by_owner.setdefault(d["owner_id"], []).append(d)

        report: list[dict] = []
        missing_total = 0
        expiring_total = 0
        for o in owners:
            odocs = docs_by_owner.get(o["id"], [])
            missing = []
            rejected = []
            expiring = []
            expired = []
            for rq in reqs:
                matching = [d for d in odocs if d.get("requirement_id") == rq["id"]]
                if not matching:
                    missing.append(rq["name"])
                    continue
                latest = max(matching, key=lambda x: (x["created_at"], int(x.get("version") or 1)))
                if latest["status"] == "REJECTED":
                    rejected.append(rq["name"])
                elif latest.get("expires_at"):
                    if latest["expires_at"] < today:
                        expired.append(rq["name"])
                    elif latest["expires_at"] <= soon:
                        expiring.append(rq["name"])
            missing_total += len(missing)
            expiring_total += len(expiring) + len(expired)
            report.append({
                "owner_id": o["id"],
                "name": o["name"],
                "email": o["email"],
                "identifier": o["identifier"],
                "missing": missing,
                "rejected": rejected,
                "expired": expired,
                "expiring_soon": expiring,
                "compliant": not (missing or rejected or expired),
            })
    return {
        "owner_type": owner_type,
        "required_count": len(reqs),
        "total_owners": len(owners),
        "missing_total": missing_total,
        "expiring_or_expired_total": expiring_total,
        "rows": report,
    }


@router.post("/send-reminders")
def send_document_reminders(
    owner_type: OwnerType = Query(default="STUDENT"),
    expiring_within_days: int = Query(default=30, ge=1, le=365),
    actor: Actor = Depends(current_actor),
):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "documents.manage")
    comp = get_compliance_report(owner_type=owner_type, expiring_within_days=expiring_within_days, actor=actor)
    ts = now_iso()
    queued = 0
    with transaction() as conn:
        for r in comp["rows"]:
            issues = []
            if r["missing"]:
                issues.append(f"Missing: {', '.join(r['missing'])}")
            if r["rejected"]:
                issues.append(f"Rejected (resubmit): {', '.join(r['rejected'])}")
            if r["expired"]:
                issues.append(f"Expired: {', '.join(r['expired'])}")
            if r["expiring_soon"]:
                issues.append(f"Expiring soon: {', '.join(r['expiring_soon'])}")
            if not issues:
                continue
            conn.execute(
                """INSERT INTO notifications
                   (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_id("ntf"), r["owner_id"], r["email"], "DOCUMENT_REMINDER",
                    "Action Required: Document Compliance Reminder",
                    f"Hi {r['name']}, please upload or renew the following documents in AttendPulse: " + "; ".join(issues),
                    "QUEUED", None, ts, actor.institution_id,
                ),
            )
            queued += 1
        log_audit(conn, actor, "DOCUMENT_REMINDERS_QUEUED", reason=f"Queued {queued} {owner_type} document reminders")
    return {"ok": True, "queued": queued}
