"""Front desk: booking queue and promise tracker."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import audit, load_context, require_patient, require_staff
from ..errors import AppError, not_found
from ..events import emit_event, queue_notification
from ..services.cards import create_card

router = APIRouter(prefix="/v1", tags=["front-desk"])


@router.get("/bookings")
def list_bookings(request: Request, state: str | None = None) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("frontdesk.manage")
    clauses = ["b.practice_id = %s"]
    params: list[Any] = [ctx.practice_id]
    if state:
        clauses.append("b.state = %s")
        params.append(state)
    rows = db.fetch_all(
        f"""
        SELECT b.*, p.first_name, p.last_name, p.external_ref, p.phone,
               u.full_name AS assigned_name
          FROM bookings b
          JOIN patients p ON p.id = b.patient_id
          LEFT JOIN practice_memberships pm ON pm.id = b.assigned_to
          LEFT JOIN users u ON u.id = pm.user_id
         WHERE {' AND '.join(clauses)}
         ORDER BY CASE b.priority WHEN 'urgent' THEN 0 WHEN 'soon' THEN 1 ELSE 2 END,
                  b.created_at
        """,
        params,
    )
    return [
        {
            "id": str(r["id"]),
            "patient_id": str(r["patient_id"]),
            "patient": f"{r['first_name']} {r['last_name']}",
            "external_ref": r["external_ref"],
            "phone": r["phone"],
            "reason": r["reason"],
            "requested_for": r["requested_for"].isoformat() if r["requested_for"] else None,
            "priority": r["priority"],
            "state": r["state"],
            "appointment_id": str(r["appointment_id"]) if r["appointment_id"] else None,
            "assigned_to": r["assigned_name"],
            "created_at": r["created_at"].isoformat(),
            "waiting_hours": round((db.now() - r["created_at"]).total_seconds() / 3600, 1),
        }
        for r in rows
    ]


class BookingIn(BaseModel):
    patient_id: str
    reason: str = Field(min_length=4, max_length=200)
    requested_for: str | None = None
    priority: str = Field(default="routine", pattern="^(routine|soon|urgent)$")


@router.post("/bookings")
def create_booking(payload: BookingIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("frontdesk.manage")
    patient = require_patient(ctx, payload.patient_id)
    requested = None
    if payload.requested_for:
        try:
            requested = datetime.fromisoformat(payload.requested_for).date()
        except ValueError:
            raise AppError("bad_date", "Use YYYY-MM-DD for the requested date.", 422)
    row = db.insert(
        """
        INSERT INTO bookings (practice_id, patient_id, reason, requested_for, priority, assigned_to)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, payload.patient_id, payload.reason, requested, payload.priority,
         ctx["membership_id"]),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=payload.patient_id, event_type="booking_queued",
        summary=f"Booking requested: {payload.reason}",
        payload={"booking_id": str(row["id"]), "priority": payload.priority},
        visibility="staff", actor_user_id=ctx.user_id, source_type="booking", source_id=str(row["id"]),
    )
    if payload.priority in {"soon", "urgent"}:
        create_card(
            practice_id=ctx.practice_id, card_type="booking", patient_id=payload.patient_id,
            title=f"Book {payload.priority} visit: {patient['first_name']} {patient['last_name']}",
            context=payload.reason, owner_role="front_desk", priority=payload.priority,
            source_type="booking", source_id=str(row["id"]), actor_user_id=ctx.user_id,
        )
    audit(ctx, "booking.created", "booking", str(row["id"]), metadata={"priority": payload.priority})
    return {"id": str(row["id"]), "state": row["state"]}


class ScheduleIn(BaseModel):
    starts_at: datetime
    chair: str = "Chair 1"
    kind: str = "adjustment"
    minutes: int = Field(default=30, ge=10, le=120)


@router.post("/bookings/{booking_id}/schedule")
def schedule_booking(booking_id: str, payload: ScheduleIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("frontdesk.manage")
    booking = db.fetch_one(
        "SELECT * FROM bookings WHERE id = %s AND practice_id = %s", (booking_id, ctx.practice_id)
    )
    if not booking:
        raise not_found("booking")
    if booking["state"] == "scheduled":
        raise AppError("already_scheduled", "This booking already has an appointment.", 409)

    from datetime import timedelta

    ends = payload.starts_at + timedelta(minutes=payload.minutes)
    clash = db.fetch_one(
        """
        SELECT id FROM appointments
         WHERE practice_id = %s AND chair = %s AND status NOT IN ('cancelled','no_show')
           AND tstzrange(starts_at, ends_at) && tstzrange(%s, %s)
        """,
        (ctx.practice_id, payload.chair, payload.starts_at, ends),
    )
    if clash:
        raise AppError("chair_conflict", f"{payload.chair} is already booked at that time.", 409)

    appt = db.insert(
        """
        INSERT INTO appointments (practice_id, patient_id, starts_at, ends_at, chair, kind, provider_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, booking["patient_id"], payload.starts_at, ends, payload.chair,
         payload.kind, ctx.user_id),
    )
    db.execute(
        "UPDATE bookings SET state = 'scheduled', appointment_id = %s, updated_at = now() WHERE id = %s",
        (appt["id"], booking_id),
    )
    db.execute(
        """
        UPDATE cards SET state = 'closed', result_code = 'booked', closed_at = now(),
               updated_at = now()
         WHERE source_type = 'booking' AND source_id = %s AND state NOT IN ('closed','cancelled')
        """,
        (booking_id,),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=str(booking["patient_id"]),
        event_type="appointment_scheduled",
        summary=f"Visit booked for {payload.starts_at:%d %b %Y %H:%M} in {payload.chair}",
        payload={"appointment_id": str(appt["id"]), "booking_id": booking_id},
        visibility="both", actor_user_id=ctx.user_id, source_type="appointment",
        source_id=str(appt["id"]),
    )
    queue_notification(
        practice=ctx["practice"], patient_id=str(booking["patient_id"]), channel="sms",
        template_id="appointment_confirmed",
        rendered=f"Your visit is confirmed for {payload.starts_at:%d %b at %H:%M}.",
        dedupe_key=f"appt-confirm:{appt['id']}",
    )
    audit(ctx, "booking.scheduled", "booking", booking_id,
          metadata={"appointment_id": str(appt["id"]), "chair": payload.chair})
    return {"booking_id": booking_id, "appointment_id": str(appt["id"]),
            "starts_at": appt["starts_at"].isoformat(), "chair": payload.chair}


@router.get("/promises")
def list_promises(request: Request, state: str | None = None) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("frontdesk.manage")
    clauses = ["pr.practice_id = %s"]
    params: list[Any] = [ctx.practice_id]
    if state:
        clauses.append("pr.state = %s")
        params.append(state)
    rows = db.fetch_all(
        f"""
        SELECT pr.*, p.first_name, p.last_name, u.full_name AS owner_name
          FROM promises pr
          JOIN patients p ON p.id = pr.patient_id
          LEFT JOIN practice_memberships pm ON pm.id = pr.owner_membership_id
          LEFT JOIN users u ON u.id = pm.user_id
         WHERE {' AND '.join(clauses)}
         ORDER BY pr.due_at
        """,
        params,
    )
    now = db.now()
    return [
        {
            "id": str(r["id"]),
            "patient_id": str(r["patient_id"]),
            "patient": f"{r['first_name']} {r['last_name']}",
            "text": r["text"],
            "owner": r["owner_name"],
            "due_at": r["due_at"].isoformat(),
            "state": r["state"],
            "result": r["result"],
            "is_overdue": r["due_at"] < now and r["state"] not in {"kept"},
        }
        for r in rows
    ]


class PromiseIn(BaseModel):
    patient_id: str
    text: str = Field(min_length=4, max_length=300)
    due_at: datetime
    owner_membership_id: str | None = None


@router.post("/promises")
def create_promise(payload: PromiseIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("frontdesk.manage")
    require_patient(ctx, payload.patient_id)
    row = db.insert(
        """
        INSERT INTO promises (practice_id, patient_id, text, owner_membership_id, due_at)
        VALUES (%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, payload.patient_id, payload.text,
         payload.owner_membership_id or ctx["membership_id"], payload.due_at),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=payload.patient_id, event_type="promise_made",
        summary=f"Promise recorded: {payload.text}",
        payload={"promise_id": str(row["id"])}, visibility="staff",
        actor_user_id=ctx.user_id, source_type="promise", source_id=str(row["id"]),
    )
    audit(ctx, "promise.created", "promise", str(row["id"]))
    return {"id": str(row["id"]), "state": row["state"]}


class PromiseUpdate(BaseModel):
    state: str = Field(pattern="^(open|kept|missed|escalated)$")
    result: str | None = None


@router.patch("/promises/{promise_id}")
def update_promise(promise_id: str, payload: PromiseUpdate, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("frontdesk.manage")
    promise = db.fetch_one(
        "SELECT * FROM promises WHERE id = %s AND practice_id = %s", (promise_id, ctx.practice_id)
    )
    if not promise:
        raise not_found("promise")
    db.execute(
        "UPDATE promises SET state = %s, result = %s, updated_at = now() WHERE id = %s",
        (payload.state, payload.result, promise_id),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=str(promise["patient_id"]),
        event_type="promise_updated", summary=f"Promise {payload.state}: {promise['text']}",
        payload={"promise_id": promise_id, "state": payload.state, "result": payload.result},
        visibility="staff", actor_user_id=ctx.user_id, source_type="promise", source_id=promise_id,
    )
    if payload.state == "missed":
        create_card(
            practice_id=ctx.practice_id, card_type="promise_followup",
            patient_id=str(promise["patient_id"]),
            title=f"Broken promise: {promise['text']}",
            context="A commitment passed its deadline without being kept.",
            owner_role="front_desk", priority="soon", source_type="promise",
            source_id=promise_id, actor_user_id=ctx.user_id,
        )
    audit(ctx, "promise.updated", "promise", promise_id, metadata={"state": payload.state})
    return {"id": promise_id, "state": payload.state}
