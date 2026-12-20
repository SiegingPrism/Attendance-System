"""Phase 9.1: Per-institution flexible attendance modes and policy configuration."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..db import now_iso, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import get_institution_policy, log_audit

router = APIRouter(prefix="/api", tags=["policies"])


class AttendancePolicyIn(BaseModel):
    attendance_mode: Literal["LECTURE", "PERIOD", "DAILY"] = "LECTURE"
    allow_half_day: bool = False
    half_day_credit: float = Field(default=0.5, ge=0.0, le=1.0)
    late_grace_minutes: int = Field(default=10, ge=0, le=120)
    late_credit: float = Field(default=1.0, ge=0.0, le=1.0)
    excused_counts_as_present: bool = True
    min_theory_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    min_practical_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    min_tutorial_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    evaluate_components_independently: bool = False


@router.get("/policies")
def get_policy(actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        return get_institution_policy(conn, actor.institution_id)


@router.put("/policies")
def update_policy(body: AttendancePolicyIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    ts = now_iso()
    with transaction() as conn:
        conn.execute(
            """INSERT INTO attendance_policies
               (institution_id, attendance_mode, allow_half_day, half_day_credit, late_grace_minutes, late_credit, excused_counts_as_present,
                min_theory_threshold, min_practical_threshold, min_tutorial_threshold, evaluate_components_independently, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(institution_id) DO UPDATE SET
                 attendance_mode = excluded.attendance_mode,
                 allow_half_day = excluded.allow_half_day,
                 half_day_credit = excluded.half_day_credit,
                 late_grace_minutes = excluded.late_grace_minutes,
                 late_credit = excluded.late_credit,
                 excused_counts_as_present = excluded.excused_counts_as_present,
                 min_theory_threshold = excluded.min_theory_threshold,
                 min_practical_threshold = excluded.min_practical_threshold,
                 min_tutorial_threshold = excluded.min_tutorial_threshold,
                 evaluate_components_independently = excluded.evaluate_components_independently,
                 updated_at = excluded.updated_at""",
            (
                actor.institution_id,
                body.attendance_mode,
                int(body.allow_half_day),
                round(body.half_day_credit, 2),
                body.late_grace_minutes,
                round(body.late_credit, 2),
                int(body.excused_counts_as_present),
                round(body.min_theory_threshold, 3),
                round(body.min_practical_threshold, 3),
                round(body.min_tutorial_threshold, 3),
                int(body.evaluate_components_independently),
                ts,
            ),
        )
        log_audit(
            conn,
            actor,
            "ATTENDANCE_POLICY_UPDATED",
            reason=f"mode={body.attendance_mode}, half_day={body.allow_half_day}, grace={body.late_grace_minutes}m",
            institution_id=actor.institution_id,
        )
        return get_institution_policy(conn, actor.institution_id)
