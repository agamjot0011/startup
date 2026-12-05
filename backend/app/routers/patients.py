"""Patients, family home, timeline, tasks, check-ins and family sharing."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import Context, audit, load_context, require_patient, require_staff
from ..errors import AppError, forbidden, not_found
from ..events import emit_event, timeline as load_timeline
from ..services.metrics import family_digest

router = APIRouter(prefix="/v1", tags=["patients"])

CLINICAL_ROLES = {"orthodontist", "assistant"}


def _patient_brief(row: dict[str, Any], ctx: Context) -> dict[str, Any]:
    clinical = bool(CLINICAL_ROLES & set(ctx.roles)) or ctx.is_family
    out = {
        "id": str(row["id"]),
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "display_name": f"{row['first_name']} {row['last_name']}",
        "external_ref": row["external_ref"],
        "status": row["status"],
        "appliance": row["appliance"],
        "next_visit_at": row["next_visit_at"].isoformat() if row.get("next_visit_at") else None,
    }
    if clinical:
        out["date_of_birth"] = row["date_of_birth"].isoformat() if row.get("date_of_birth") else None
        out["treatment_start"] = row["treatment_start"].isoformat() if row.get("treatment_start") else None
        out["expected_finish"] = row["expected_finish"].isoformat() if row.get("expected_finish") else None
        out["risk_note"] = row.get("risk_note")
        out["email"] = row.get("email")
        out["phone"] = row.get("phone")
    return out


@router.get("/patients")
def list_patients(
    request: Request,
    q: str | None = Query(default=None, max_length=80),
    status: str | None = None,
    limit: int = Query(default=100, le=300),
) -> list[dict[str, Any]]:
    ctx = load_context(request)
    if ctx.is_family:
        rows = db.fetch_all(
            """
            SELECT p.* FROM patients p
              JOIN guardian_links g ON g.patient_id = p.id
             WHERE g.user_id = %s AND g.status = 'verified' AND p.practice_id = %s
             ORDER BY p.last_name
            """,
            (ctx.user_id, ctx.practice_id),
        )
        return [_patient_brief(r, ctx) for r in rows]

    require_staff(ctx)
    clauses = ["practice_id = %s"]
    params: list[Any] = [ctx.practice_id]
    if status:
        clauses.append("status = %s")
        params.append(status)
    if q:
        clauses.append("(first_name ILIKE %s OR last_name ILIKE %s OR external_ref ILIKE %s)")
        like = f"%{q}%"
        params.extend([like, like, like])
    rows = db.fetch_all(
        f"SELECT * FROM patients WHERE {' AND '.join(clauses)} ORDER BY last_name, first_name LIMIT %s",
        (*params, limit),
    )
    return [_patient_brief(r, ctx) for r in rows]


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    row = require_patient(ctx, patient_id)
    data = _patient_brief(row, ctx)
    data["guardians"] = [
        {
            "id": str(g["id"]),
            "name": g["full_name"],
            "email": g["email"],
            "relationship": g["relationship"],
            "scope": g["scope"],
            "status": g["status"],
        }
        for g in db.fetch_all(
            """
            SELECT g.*, u.full_name, u.email FROM guardian_links g
              JOIN users u ON u.id = g.user_id
             WHERE g.patient_id = %s ORDER BY g.created_at
            """,
            (patient_id,),
        )
    ] if not ctx.is_family else []
    data["open_cards"] = db.fetch_value(
        "SELECT count(*) FROM cards WHERE patient_id = %s AND state NOT IN ('closed','cancelled')",
        (patient_id,),
    )
    data["last_event_at"] = db.fetch_value(
        "SELECT max(recorded_at) FROM care_events WHERE patient_id = %s", (patient_id,)
    )
    return data


@router.get("/patients/{patient_id}/timeline")
def patient_timeline(patient_id: str, request: Request, limit: int = Query(default=100, le=300)) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    family_view = ctx.is_family
    events = load_timeline(ctx.practice_id, patient_id, family_view=family_view, limit=limit)
    staff_note = None
    if not family_view and ctx.roles == ["front_desk"]:
        staff_note = "Front desk projection: clinical detail is withheld from this view."
    return {
        "events": [
            {
                "id": str(e["id"]),
                "type": e["event_type"],
                "summary": e["summary"],
                "payload": e["payload"],
                "visibility": e["visibility"],
                "recorded_at": e["recorded_at"].isoformat(),
                "actor": e["actor_name"],
                "sequence": e["sequence_no"],
                "superseded": bool(e["superseded_by"]),
                "correction_of": str(e["correction_of"]) if e["correction_of"] else None,
            }
            for e in events
        ],
        "projection": "family" if family_view else "staff",
        "note": staff_note,
    }


class CorrectionIn(BaseModel):
    event_id: str
    reason: str = Field(min_length=4)
    summary: str = Field(min_length=4)


@router.post("/patients/{patient_id}/events/correct")
def correct_event_body(patient_id: str, payload: CorrectionIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    ctx.require("clinical.view")
    original = db.fetch_one(
        "SELECT * FROM care_events WHERE id = %s AND patient_id = %s",
        (payload.event_id, patient_id),
    )
    if not original:
        raise not_found("event")
    row = emit_event(
        practice_id=ctx.practice_id,
        patient_id=patient_id,
        event_type="correction",
        summary=payload.summary,
        payload={"corrected_event": str(original["id"]), "original_summary": original["summary"]},
        visibility=original["visibility"],
        actor_user_id=ctx.user_id,
        source_type="correction",
        source_id=str(original["id"]),
        correction_of=str(original["id"]),
        correction_reason=payload.reason,
    )
    audit(ctx, "timeline.corrected", "care_event", str(row["id"]),
          metadata={"original": str(original["id"]), "reason": payload.reason})
    return {"id": str(row["id"]), "created": True}


@router.get("/patients/{patient_id}/today")
def patient_today(patient_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    tasks = db.fetch_all(
        """
        SELECT * FROM patient_tasks WHERE patient_id = %s AND state = 'open'
         ORDER BY due_at NULLS LAST LIMIT 20
        """,
        (patient_id,),
    )
    next_appt = db.fetch_one(
        """
        SELECT * FROM appointments WHERE patient_id = %s AND starts_at > now()
           AND status IN ('scheduled','checked_in') ORDER BY starts_at LIMIT 1
        """,
        (patient_id,),
    )
    latest_instruction = db.fetch_one(
        """
        SELECT r.approved_instruction, r.triaged_at FROM problem_reports r
         WHERE r.patient_id = %s AND r.approved_instruction IS NOT NULL
         ORDER BY r.triaged_at DESC NULLS LAST LIMIT 1
        """,
        (patient_id,),
    )
    last_photo = db.fetch_value(
        "SELECT payload->>'photo' FROM care_events WHERE patient_id = %s AND event_type = 'photo' ORDER BY recorded_at DESC LIMIT 1",
        (patient_id,),
    )
    return {
        "tasks": [
            {
                "id": str(t["id"]),
                "title": t["title"],
                "detail": t["detail"],
                "due_at": t["due_at"].isoformat() if t["due_at"] else None,
                "state": t["state"],
            }
            for t in tasks
        ],
        "next_visit": {
            "id": str(next_appt["id"]),
            "starts_at": next_appt["starts_at"].isoformat(),
            "kind": next_appt["kind"],
            "chair": next_appt["chair"],
        } if next_appt else None,
        "instruction": latest_instruction["approved_instruction"] if latest_instruction else None,
        "instruction_at": latest_instruction["triaged_at"].isoformat() if latest_instruction else None,
        "last_photo": last_photo,
        "check_ins": [
            {
                "id": str(c["id"]),
                "payload": db.as_json(c["payload"]),
                "submitted_at": c["submitted_at"].isoformat(),
            }
            for c in db.fetch_all(
                "SELECT * FROM check_ins WHERE patient_id = %s ORDER BY submitted_at DESC LIMIT 5",
                (patient_id,),
            )
        ],
    }


class TaskIn(BaseModel):
    title: str = Field(min_length=3, max_length=140)
    detail: str = ""
    due_at: datetime | None = None
    assigned_user_id: str | None = None


@router.post("/patients/{patient_id}/tasks")
def create_task(patient_id: str, payload: TaskIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    require_staff(ctx)
    ctx.require("cards.act")
    row = db.insert(
        """
        INSERT INTO patient_tasks (practice_id, patient_id, title, detail, due_at, created_by)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, patient_id, payload.title, payload.detail, payload.due_at, ctx.user_id),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=patient_id, event_type="task_assigned",
        summary=f"Task assigned: {payload.title}",
        payload={"task_id": str(row["id"])}, visibility="both", actor_user_id=ctx.user_id,
        source_type="task", source_id=str(row["id"]),
    )
    audit(ctx, "task.created", "patient_task", str(row["id"]))
    return {"id": str(row["id"]), "title": row["title"], "detail": row["detail"],
            "due_at": row["due_at"].isoformat() if row["due_at"] else None, "state": row["state"]}


class TaskCompleteIn(BaseModel):
    state: str = Field(pattern="^(done|skipped|open)$")


@router.patch("/patients/{patient_id}/tasks/{task_id}")
def complete_task(patient_id: str, task_id: str, payload: TaskCompleteIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    task = db.fetch_one("SELECT * FROM patient_tasks WHERE id = %s AND patient_id = %s", (task_id, patient_id))
    if not task:
        raise not_found("task")
    db.execute(
        "UPDATE patient_tasks SET state = %s, completed_at = CASE WHEN %s = 'done' THEN now() ELSE NULL END WHERE id = %s",
        (payload.state, payload.state, task_id),
    )
    if payload.state == "done":
        emit_event(
            practice_id=ctx.practice_id, patient_id=patient_id, event_type="task_completed",
            summary=f"Task completed: {task['title']}", payload={"task_id": task_id},
            visibility="both", actor_user_id=ctx.user_id, source_type="task", source_id=task_id,
        )
    audit(ctx, "task.updated", "patient_task", task_id, metadata={"state": payload.state})
    return {"id": task_id, "state": payload.state}


class CheckInIn(BaseModel):
    pain: int = Field(ge=0, le=10)
    appliance_ok: bool
    hygiene: int = Field(ge=0, le=5)
    note: str = ""


@router.post("/patients/{patient_id}/check-ins")
def submit_check_in(patient_id: str, payload: CheckInIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    body = payload.model_dump()
    row = db.insert(
        """
        INSERT INTO check_ins (practice_id, patient_id, submitted_by, payload)
        VALUES (%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, patient_id, ctx.user_id, db_json(body)),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=patient_id, event_type="check_in",
        summary=f"Check-in: pain {payload.pain}/10, hygiene {payload.hygiene}/5",
        payload=body, visibility="both", actor_user_id=ctx.user_id,
        source_type="check_in", source_id=str(row["id"]),
    )
    if payload.pain >= 7 or not payload.appliance_ok:
        from ..services.cards import create_card

        create_card(
            practice_id=ctx.practice_id, card_type="clinical_review", patient_id=patient_id,
            title="Check-in flagged for clinical review",
            context=f"Patient reported pain {payload.pain}/10" + ("" if payload.appliance_ok else "; appliance reported not OK"),
            priority="soon", source_type="check_in", source_id=str(row["id"]),
            evidence={"check_in_id": str(row["id"])}, actor_user_id=ctx.user_id,
        )
    audit(ctx, "check_in.submitted", "check_in", str(row["id"]))
    return {"id": str(row["id"]), "submitted_at": row["submitted_at"].isoformat()}


@router.get("/patients/{patient_id}/digest")
def digest(patient_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    if not ctx.is_family:
        ctx.require("clinical.view")
    return family_digest(ctx.practice_id, patient_id)


# ------------------------------------------------------------- family sharing
@router.get("/family/home")
def family_home(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    if not ctx.is_family:
        raise forbidden("This area is for patients and guardians.")
    patients = db.fetch_all(
        """
        SELECT p.*, g.relationship, g.scope FROM patients p
          JOIN guardian_links g ON g.patient_id = p.id
         WHERE g.user_id = %s AND g.status = 'verified'
         ORDER BY p.first_name
        """,
        (ctx.user_id,),
    )
    practice = ctx.get("practice") or {}
    cards = []
    for p in patients:
        nxt = db.fetch_one(
            """
            SELECT starts_at, kind FROM appointments
             WHERE patient_id = %s AND starts_at > now() AND status IN ('scheduled','checked_in')
             ORDER BY starts_at LIMIT 1
            """,
            (p["id"],),
        )
        cards.append(
            {
                "patient": _patient_brief(p, ctx),
                "relationship": p["relationship"],
                "next_visit": nxt["starts_at"].isoformat() if nxt else None,
                "next_visit_kind": nxt["kind"] if nxt else None,
                "open_tasks": db.fetch_value(
                    "SELECT count(*) FROM patient_tasks WHERE patient_id = %s AND state = 'open'", (p["id"],)
                ),
                "unread_messages": db.fetch_value(
                    "SELECT count(*) FROM messages WHERE patient_id = %s AND audience = 'family'", (p["id"],)
                ),
            }
        )
    return {
        "practice": {
            "name": practice.get("name"),
            "phone": practice.get("phone"),
            "emergency_text": practice.get("emergency_text"),
            "timezone": practice.get("timezone"),
        },
        "patients": cards,
        "safe_route": "/safe-route",
    }


@router.get("/family/access-and-sharing")
def access_and_sharing(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    if not ctx.is_family:
        raise forbidden("This area is for patients and guardians.")
    links = db.fetch_all(
        """
        SELECT g.*, p.first_name, p.last_name FROM guardian_links g
          JOIN patients p ON p.id = g.patient_id
         WHERE g.user_id = %s ORDER BY p.first_name
        """,
        (ctx.user_id,),
    )
    consents = db.fetch_all(
        """
        SELECT c.*, p.first_name, p.last_name FROM consents c
          LEFT JOIN patients p ON p.id = c.patient_id
         WHERE c.user_id = %s ORDER BY c.granted_at DESC
        """,
        (ctx.user_id,),
    )
    return {
        "links": [
            {
                "id": str(l["id"]),
                "patient": f"{l['first_name']} {l['last_name']}",
                "patient_id": str(l["patient_id"]),
                "relationship": l["relationship"],
                "scope": l["scope"],
                "status": l["status"],
                "verified_at": l["verified_at"].isoformat() if l["verified_at"] else None,
            }
            for l in links
        ],
        "consents": [
            {
                "id": str(c["id"]),
                "purpose": c["purpose"],
                "version": c["version"],
                "decision": c["decision"],
                "channel": c["channel"],
                "granted_at": c["granted_at"].isoformat(),
                "withdrawn_at": c["withdrawn_at"].isoformat() if c["withdrawn_at"] else None,
                "patient": f"{c['first_name']} {c['last_name']}" if c["first_name"] else None,
            }
            for c in consents
        ],
        "channels": {"sms": True, "email": True, "in_app": True},
    }


class ConsentIn(BaseModel):
    purpose: str
    decision: str = Field(pattern="^(granted|declined|withdrawn)$")
    patient_id: str | None = None
    version: str = "v1"
    channel: str = "in_app"


@router.post("/family/consents")
def record_consent(payload: ConsentIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    if not ctx.is_family:
        raise forbidden("Only patients and guardians can change their own consent.")
    if payload.patient_id:
        require_patient(ctx, payload.patient_id)
    row = db.insert(
        """
        INSERT INTO consents (practice_id, patient_id, user_id, purpose, version, decision, channel, recorded_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, payload.patient_id, ctx.user_id, payload.purpose, payload.version,
         payload.decision, payload.channel, ctx.user_id),
    )
    if payload.decision == "withdrawn":
        db.execute(
            "UPDATE consents SET withdrawn_at = now() WHERE user_id = %s AND purpose = %s AND decision = 'granted' AND id <> %s",
            (ctx.user_id, payload.purpose, row["id"]),
        )
    audit(ctx, "consent.recorded", "consent", str(row["id"]),
          metadata={"purpose": payload.purpose, "decision": payload.decision})
    return {"id": str(row["id"]), "decision": row["decision"]}


def db_json(value: Any) -> str:
    import json

    return json.dumps(value, default=str)
