"""Optional administrative details, kept outside attendance state and exports."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field, PastDate, model_validator

from .db import transaction
from .deps import Actor, current_actor, require_permission, require_roles
from .services import log_audit

Text = Annotated[str, Field(min_length=1, max_length=120)]
Phone = Annotated[str, Field(pattern=r"^\+?[0-9 ().-]{7,25}$")]
Kind = Literal["students", "faculty"]


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phone: Phone | None = None
    date_of_birth: PastDate | None = None
    address: str | None = Field(None, max_length=400)
    emergency_contact_name: Text | None = None
    emergency_contact_phone: Phone | None = None

    @model_validator(mode="after")
    def validate_details(self):
        for phone in (self.phone, self.emergency_contact_phone, getattr(self, "guardian_phone", None)):
            if phone and not 7 <= sum(c.isdigit() for c in phone) <= 15:
                raise ValueError("Phone numbers must contain 7 to 15 digits")
        start = getattr(self, "joining_date", None) or getattr(self, "admission_date", None)
        if start and self.date_of_birth and start <= self.date_of_birth:
            raise ValueError("Start date must follow date of birth")
        return self


class StudentDetails(Contact):
    admission_date: date | None = None
    program: Text | None = None
    academic_year: Text | None = None
    guardian_name: Text | None = None
    guardian_relationship: Text | None = None
    guardian_phone: Phone | None = None
    guardian_email: EmailStr | None = None


class FacultyDetails(Contact):
    joining_date: date | None = None
    employment_type: Text | None = None
    highest_qualification: Text | None = None
    specialization: Text | None = None
    experience_years: int | None = Field(None, ge=0, le=90)
    office_room: Text | None = None


def load_details(conn, kind: Kind, person_id, institution_id):
    model = StudentDetails if kind == "students" else FacultyDetails
    row = conn.execute(
        f"SELECT details FROM {kind}_details WHERE person_id = ? AND institution_id = ?",
        (person_id, institution_id),
    ).fetchone()
    return model.model_validate_json(row[0]) if row else model()


def save_details(conn, kind: Kind, person_id, institution_id, details, *, merge=False):
    if details is None:
        return
    if merge:
        previous = load_details(conn, kind, person_id, institution_id)
        try:
            details = type(previous).model_validate({
                **previous.model_dump(), **details.model_dump(exclude_none=True)
            })
        except ValueError as exc:
            raise HTTPException(422, "Imported details conflict with the existing profile dates.") from exc
    conn.execute(
        f"""INSERT INTO {kind}_details(person_id, institution_id, details) VALUES (?,?,?)
            ON CONFLICT(person_id) DO UPDATE SET details = excluded.details""",
        (person_id, institution_id, details.model_dump_json(exclude_none=True)),
    )


router = APIRouter(prefix="/api")


def check_access(conn, actor, kind: Kind, person_id):
    require_roles(actor, "ADMIN")
    require_permission(actor, f"{kind}.manage")
    person = conn.execute(
        f"SELECT department_id FROM {kind} WHERE id = ? AND institution_id = ?",
        (person_id, actor.institution_id),
    ).fetchone()
    if not person or (actor.department_id and person[0] != actor.department_id):
        raise HTTPException(404, "Profile unavailable.")


@router.get("/{kind}/{person_id}/details")
def read_profile(kind: Kind, person_id: str, actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        check_access(conn, actor, kind, person_id)
        return load_details(conn, kind, person_id, actor.institution_id)


@router.put("/{kind}/{person_id}/details")
def update_profile(kind: Kind, person_id: str, body: StudentDetails | FacultyDetails,
                   actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        check_access(conn, actor, kind, person_id)
        model = StudentDetails if kind == "students" else FacultyDetails
        try:
            details = model.model_validate(body.model_dump(exclude_unset=True))
        except ValueError as exc:
            raise HTTPException(422, "Invalid fields for this profile.") from exc
        save_details(conn, kind, person_id, actor.institution_id, details)
        log_audit(conn, actor, "PROFILE_UPDATED", reason=f"{kind}/{person_id}",
                  institution_id=actor.institution_id)
    return {"ok": True}
