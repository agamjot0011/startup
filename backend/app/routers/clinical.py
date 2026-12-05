"""Appointments, chairside capture, visit briefs and doctor sign-off."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import CAPABILITIES, audit, load_context, require_patient, require_staff
from ..errors import AppError, forbidden, not_found
from ..events import emit_event
from ..security import checksum
from ..services.cards import create_card

router = APIRouter(prefix="/v1", tags=["clinical"])

CHECKLIST_VERSION = "v1"
CAPTURE_TYPES = [
    {"id": "appliance_check", "label": "Appliance check", "fields": ["wire", "brackets", "elastics", "notes"]},
    {"id": "oral_hygiene", "label": "Oral hygiene", "fields": ["score", "notes"]},
    {"id": "alignment", "label": "Alignment progress", "fields": ["stage", "notes"]},
    {"id": "chief_complaint", "label": "Chief complaint", "fields": ["text"]},
    {"id": "photo", "label": "Photo reference", "fields": ["reference"]},
]


@router.get("/appointments")
def appointments(
    request: Request,
    day: str | None = Query(default=None, description="YYYY-MM-DD in practice timezone"),
    status: str | None = None,
) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    practice = ctx["practice"]
    tz = practice["timezone"] if practice else "UTC"
    # "Today" means today at the practice, not on whatever machine is asking.
    target = day or db.fetch_value("SELECT (now() AT TIME ZONE %s)::date::text", (tz,))
    clauses = ["a.practice_id = %s", "(a.starts_at AT TIME ZONE %s)::date = %s::date"]
    params: list[Any] = [ctx.practice_id, tz, target]
    if status:
        clauses.append("a.status = %s")
        params.append(status)
    rows = db.fetch_all(
        f"""
        SELECT a.*, p.first_name, p.last_name, p.appliance, p.external_ref, p.risk_note,
               u.full_name AS provider_name
          FROM appointments a
          JOIN patients p ON p.id = a.patient_id
          LEFT JOIN users u ON u.id = a.provider_id
         WHERE {' AND '.join(clauses)}
         ORDER BY a.starts_at
        """,
        params,
    )
    limited = "clinical.view" not in {
        cap for role in ctx.roles for cap in CAPABILITIES.get(role, set())
    }
    out = []
    for r in rows:
        item = {
            "id": str(r["id"]),
            "patient_id": str(r["patient_id"]),
            "patient": f"{r['first_name']} {r['last_name']}",
            "external_ref": r["external_ref"],
            "starts_at": r["starts_at"].isoformat(),
            "ends_at": r["ends_at"].isoformat(),
            "chair": r["chair"],
            "kind": r["kind"],
            "status": r["status"],
            "provider": r["provider_name"],
            "captures": db.fetch_value(
                "SELECT count(*) FROM chairside_captures WHERE appointment_id = %s", (r["id"],)
            ),
            "brief_signed": bool(db.fetch_value(
                "SELECT 1 FROM visit_briefs vb JOIN brief_signatures bs ON bs.brief_id = vb.id WHERE vb.appointment_id = %s LIMIT 1",
                (r["id"],),
            )),
        }
        if not limited:
            item["appliance"] = r["appliance"]
            item["risk_note"] = r["risk_note"]
        out.append(item)
    return out


@router.get("/appointments/{appointment_id}")
def appointment(appointment_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    row = db.fetch_one(
        """
        SELECT a.*, p.first_name, p.last_name, p.appliance, p.external_ref, p.date_of_birth,
               p.risk_note, p.phone
          FROM appointments a JOIN patients p ON p.id = a.patient_id
         WHERE a.id = %s AND a.practice_id = %s
        """,
        (appointment_id, ctx.practice_id),
    )
    if not row:
        raise not_found("appointment")
    return {
        "id": str(row["id"]),
        "patient_id": str(row["patient_id"]),
        "patient": f"{row['first_name']} {row['last_name']}",
        "external_ref": row["external_ref"],
        "date_of_birth": row["date_of_birth"].isoformat() if row["date_of_birth"] else None,
        "phone": row["phone"],
        "appliance": row["appliance"],
        "risk_note": row["risk_note"],
        "starts_at": row["starts_at"].isoformat(),
        "ends_at": row["ends_at"].isoformat(),
        "chair": row["chair"],
        "kind": row["kind"],
        "status": row["status"],
        "notes": row["notes"],
    }


@router.get("/appointments/{appointment_id}/chair")
def chair(appointment_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("clinical.capture")
    appt = appointment(appointment_id, request)
    captures = db.fetch_all(
        """
        SELECT cc.*, u.full_name AS captured_by_name FROM chairside_captures cc
          LEFT JOIN users u ON u.id = cc.captured_by
         WHERE cc.appointment_id = %s ORDER BY cc.captured_at
        """,
        (appointment_id,),
    )
    reports = db.fetch_all(
        """
        SELECT id, title, category, urgency, status, created_at FROM problem_reports
         WHERE patient_id = %s AND created_at > now() - interval '30 days'
         ORDER BY created_at DESC LIMIT 5
        """,
        (appt["patient_id"],),
    )
    return {
        **appt,
        "checklist_version": CHECKLIST_VERSION,
        "capture_types": CAPTURE_TYPES,
        "captures": [
            {"id": str(c["id"]), "type": c["capture_type"], "content": db.as_json(c["content"]),
             "by": c["captured_by_name"], "at": c["captured_at"].isoformat()}
            for c in captures
        ],
        "recent_reports": [
            {"id": str(r["id"]), "title": r["title"], "urgency": r["urgency"],
             "status": r["status"], "at": r["created_at"].isoformat()}
            for r in reports
        ],
        "open_cards": db.fetch_value(
            "SELECT count(*) FROM cards WHERE patient_id = %s AND state NOT IN ('closed','cancelled')",
            (appt["patient_id"],),
        ),
    }


class CaptureIn(BaseModel):
    capture_type: str
    content: dict[str, Any]
    checklist_version: str = CHECKLIST_VERSION


@router.post("/appointments/{appointment_id}/captures")
def add_capture(appointment_id: str, payload: CaptureIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("clinical.capture")
    appt = appointment(appointment_id, request)
    if payload.capture_type not in {c["id"] for c in CAPTURE_TYPES}:
        raise AppError("invalid_capture_type", "Choose a capture type from the checklist.", 422)
    if not payload.content:
        raise AppError("empty_capture", "Add at least one field.", 422)
    row = db.insert(
        """
        INSERT INTO chairside_captures
            (practice_id, appointment_id, patient_id, capture_type, content, checklist_version, captured_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, appointment_id, appt["patient_id"], payload.capture_type,
         json.dumps(payload.content, default=str), payload.checklist_version, ctx.user_id),
    )
    summary = ", ".join(f"{k}: {v}" for k, v in payload.content.items() if v not in (None, ""))
    emit_event(
        practice_id=ctx.practice_id, patient_id=appt["patient_id"], event_type="chairside_capture",
        summary=f"{payload.capture_type.replace('_', ' ').title()} — {summary[:160]}",
        payload={"appointment_id": appointment_id, "capture_id": str(row["id"]),
                 "capture_type": payload.capture_type, "content": payload.content},
        visibility="staff", actor_user_id=ctx.user_id, source_type="chairside_capture",
        source_id=str(row["id"]),
    )
    if db.fetch_one("SELECT 1 FROM appointments WHERE id = %s AND status = 'scheduled'", (appointment_id,)):
        db.execute("UPDATE appointments SET status = 'in_chair', updated_at = now() WHERE id = %s",
                   (appointment_id,))
    audit(ctx, "capture.added", "chairside_capture", str(row["id"]),
          metadata={"type": payload.capture_type})
    return {"id": str(row["id"]), "capture_type": row["capture_type"],
            "at": row["captured_at"].isoformat()}


class StatusIn(BaseModel):
    status: str = Field(pattern="^(scheduled|checked_in|in_chair|complete|cancelled|no_show)$")


@router.post("/appointments/{appointment_id}/status")
def set_status(appointment_id: str, payload: StatusIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("clinical.capture")
    appt = appointment(appointment_id, request)
    db.execute("UPDATE appointments SET status = %s, updated_at = now() WHERE id = %s",
               (payload.status, appointment_id))
    emit_event(
        practice_id=ctx.practice_id, patient_id=appt["patient_id"], event_type="appointment_status",
        summary=f"Appointment marked {payload.status.replace('_', ' ')}",
        payload={"appointment_id": appointment_id, "status": payload.status},
        visibility="both", actor_user_id=ctx.user_id, source_type="appointment",
        source_id=appointment_id,
    )
    audit(ctx, "appointment.status", "appointment", appointment_id, metadata={"status": payload.status})
    return {"id": appointment_id, "status": payload.status}


@router.get("/appointments/{appointment_id}/brief")
def get_or_create_brief(appointment_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("clinical.view")
    appt = appointment(appointment_id, request)
    practice = ctx["practice"]
    tz = practice["timezone"] if practice else "UTC"

    last_visit = db.fetch_one(
        """
        SELECT max(starts_at) AS at FROM appointments
         WHERE patient_id = %s AND starts_at < %s AND status = 'complete'
        """,
        (appt["patient_id"], appt["starts_at"]),
    )
    cutoff = last_visit["at"] if last_visit and last_visit["at"] else (
        datetime.fromisoformat(appt["starts_at"]) - timedelta(days=120)
    )

    events = db.fetch_all(
        """
        SELECT id, event_type, summary, recorded_at, visibility, source_type
          FROM care_events
         WHERE patient_id = %s AND recorded_at > %s AND event_type <> 'pms_import'
         ORDER BY recorded_at
        """,
        (appt["patient_id"], cutoff),
    )
    open_cards = db.fetch_all(
        """
        SELECT id, card_type, title, state, priority, due_at FROM cards
         WHERE patient_id = %s AND state NOT IN ('closed','cancelled') ORDER BY due_at
        """,
        (appt["patient_id"],),
    )
    snapshot = [
        {"type": e["event_type"], "summary": e["summary"], "at": e["recorded_at"].isoformat()}
        for e in events
    ]
    snapshot_hash = checksum(json.dumps(snapshot, sort_keys=True))

    existing = db.fetch_one(
        "SELECT * FROM visit_briefs WHERE appointment_id = %s ORDER BY generated_at DESC LIMIT 1",
        (appointment_id,),
    )
    if existing and existing["snapshot_hash"] == snapshot_hash:
        brief = existing
    else:
        brief = db.insert(
            """
            INSERT INTO visit_briefs
                (practice_id, appointment_id, patient_id, events_since, event_count,
                 source_watermark, snapshot, snapshot_hash, generated_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """,
            (ctx.practice_id, appointment_id, appt["patient_id"], cutoff, len(snapshot),
             f"events:{len(snapshot)}", json.dumps(snapshot, default=str), snapshot_hash, ctx.user_id),
        )

    signature = db.fetch_one(
        "SELECT bs.*, u.full_name FROM brief_signatures bs JOIN users u ON u.id = bs.signer_user_id WHERE bs.brief_id = %s ORDER BY signed_at DESC LIMIT 1",
        (brief["id"],),
    )
    # A signature only covers the exact snapshot it was made against.
    signature_valid = bool(signature and signature["snapshot_hash"] == snapshot_hash)
    events_since_signature = 0
    if signature and not signature_valid:
        events_since_signature = int(
            db.fetch_value(
                """
                SELECT count(*) FROM care_events
                 WHERE patient_id = %s AND recorded_at > %s AND event_type <> 'pms_import'
                """,
                (appt["patient_id"], signature["signed_at"]),
            )
            or 0
        )
    return {
        "brief_id": str(brief["id"]),
        "appointment_id": appointment_id,
        "patient": appt["patient"],
        "patient_id": appt["patient_id"],
        "events_since": cutoff.isoformat(),
        "event_count": brief["event_count"],
        "events": snapshot,
        "open_cards": [
            {"id": str(c["id"]), "title": c["title"], "state": c["state"],
             "priority": c["priority"], "card_type": c["card_type"],
             "due_at": c["due_at"].isoformat() if c["due_at"] else None}
            for c in open_cards
        ],
        "snapshot_hash": snapshot_hash,
        "generated_at": brief["generated_at"].isoformat(),
        "signed": signature_valid,
        "stale_signature": bool(signature and not signature_valid),
        "events_since_signature": events_since_signature,
        "signature": {
            "signer": signature["full_name"],
            "signed_at": signature["signed_at"].isoformat(),
            "attestation": signature["attestation"],
            "snapshot_hash": signature["snapshot_hash"],
            "valid": signature_valid,
        } if signature else None,
        "timezone": tz,
    }


class SignIn(BaseModel):
    attestation: str = Field(min_length=8, max_length=500)
    snapshot_hash: str
    note: str | None = None


@router.post("/appointments/{appointment_id}/brief/sign")
def sign_brief(appointment_id: str, payload: SignIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("clinical.sign")
    brief_data = get_or_create_brief(appointment_id, request)
    if payload.snapshot_hash != brief_data["snapshot_hash"]:
        raise AppError(
            "stale_snapshot",
            "The brief changed since you opened it. Review the latest version and sign again.",
            409,
        )
    brief_id = brief_data["brief_id"]
    if brief_data["signed"]:
        raise AppError("already_signed", "This brief is already signed.", 409)
    db.insert(
        """
        INSERT INTO brief_signatures (brief_id, practice_id, signer_user_id, snapshot_hash, attestation, assurance)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
        """,
        (brief_id, ctx.practice_id, ctx.user_id, payload.snapshot_hash, payload.attestation,
         "multi_factor" if ctx["assurance"] == "multi_factor" else "single_factor"),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=brief_data["patient_id"],
        event_type="brief_signed",
        summary=f"Visit brief reviewed and signed by {ctx['user']['full_name']}",
        payload={"brief_id": brief_id, "snapshot_hash": payload.snapshot_hash,
                 "attestation": payload.attestation, "note": payload.note},
        visibility="staff", actor_user_id=ctx.user_id, source_type="visit_brief", source_id=brief_id,
    )
    db.execute(
        "UPDATE appointments SET status = 'complete', updated_at = now() WHERE id = %s",
        (appointment_id,),
    )
    audit(ctx, "brief.signed", "visit_brief", brief_id,
          metadata={"appointment_id": appointment_id, "snapshot_hash": payload.snapshot_hash})
    return {"signed": True, "brief_id": brief_id, "signed_at": db.now().isoformat()}


@router.get("/visit-briefs/recent")
def recent_briefs(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    rows = db.fetch_all(
        """
        SELECT vb.*, p.first_name, p.last_name, a.starts_at,
               (SELECT count(*) FROM brief_signatures bs WHERE bs.brief_id = vb.id) AS signatures
          FROM visit_briefs vb
          JOIN patients p ON p.id = vb.patient_id
          JOIN appointments a ON a.id = vb.appointment_id
         WHERE vb.practice_id = %s ORDER BY vb.generated_at DESC LIMIT 20
        """,
        (ctx.practice_id,),
    )
    return [
        {
            "brief_id": str(r["id"]),
            "appointment_id": str(r["appointment_id"]),
            "patient": f"{r['first_name']} {r['last_name']}",
            "starts_at": r["starts_at"].isoformat(),
            "event_count": r["event_count"],
            "generated_at": r["generated_at"].isoformat(),
            "signed": bool(r["signatures"]),
        }
        for r in rows
    ]
