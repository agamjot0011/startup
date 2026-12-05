"""Problem reports, attachments, photo quarantine and human triage."""
from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import db
from ..config import BASE_DIR
from ..deps import audit, load_context, require_patient, require_staff
from ..errors import AppError, forbidden, not_found
from ..events import emit_event, queue_notification
from ..services import routing
from ..services.cards import create_card

router = APIRouter(prefix="/v1", tags=["reports"])

UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
MAX_PHOTO_BYTES = 6 * 1024 * 1024
ALLOWED_MAGIC = {
    b"\xff\xd8\xff": "jpg",
    b"\x89PNG\r\n\x1a\n": "png",
    b"RIFF": "webp",
}

CATEGORIES = [
    {"id": "pain", "label": "Soreness or pain"},
    {"id": "broken_appliance", "label": "Broken appliance"},
    {"id": "trauma", "label": "Knocked or injured tooth"},
    {"id": "hygiene", "label": "Cleaning or hygiene question"},
    {"id": "retainer", "label": "Retainer problem"},
    {"id": "other", "label": "Something else"},
]
SEVERITY_HINTS = [
    {"id": "mild", "label": "Mild — I can carry on normally"},
    {"id": "moderate", "label": "Moderate — it is interfering with eating or sleep"},
    {"id": "severe", "label": "Severe — it is stopping me from eating or sleeping"},
]


def _store_photo(data: bytes, practice_id: str) -> str:
    if len(data) > MAX_PHOTO_BYTES:
        raise AppError("photo_too_large", "Photos must be 6 MB or smaller.", 413)
    kind = None
    for magic, ext in ALLOWED_MAGIC.items():
        if data.startswith(magic):
            kind = ext
            break
    if kind is None:
        raise AppError("unsupported_photo", "Upload a JPG, PNG or WebP photo.", 415)
    name = f"{uuid.uuid4().hex}.{kind}"
    folder = UPLOAD_DIR / practice_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return f"{practice_id}/{name}"


def _decode_data_url(value: str) -> bytes:
    match = re.match(r"^data:image/(png|jpe?g|webp);base64,(.+)$", value, re.S)
    if not match:
        raise AppError("unsupported_photo", "Upload a JPG, PNG or WebP photo.", 415)
    try:
        return base64.b64decode(match.group(2))
    except (binascii.Error, ValueError):
        raise AppError("bad_photo", "That photo could not be read.", 422)


class ReportIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=5, max_length=2000)
    category: str = "other"
    severity_hint: str | None = None
    photo_data_url: str | None = None


@router.get("/reports/meta")
def report_meta() -> dict[str, Any]:
    return {"categories": CATEGORIES, "severity_hints": SEVERITY_HINTS,
            "note": "You will not be asked to judge urgency. A clinician reviews every report."}


@router.post("/patients/{patient_id}/problem-reports")
def submit_report(patient_id: str, payload: ReportIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    patient = require_patient(ctx, patient_id)
    if payload.category not in {c["id"] for c in CATEGORIES}:
        raise AppError("invalid_category", "Choose a category from the list.", 422)
    if payload.severity_hint and payload.severity_hint not in {s["id"] for s in SEVERITY_HINTS}:
        raise AppError("invalid_severity", "Choose a severity from the list.", 422)

    photo_ref = None
    if payload.photo_data_url:
        photo_ref = _store_photo(_decode_data_url(payload.photo_data_url), ctx.practice_id)

    report = db.insert(
        """
        INSERT INTO problem_reports
            (practice_id, patient_id, created_by, title, description, category, severity_hint, photo_ref)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, patient_id, ctx.user_id, payload.title.strip(),
         payload.description.strip(), payload.category, payload.severity_hint, photo_ref),
    )

    definition = routing.active_definition(ctx.practice_id)
    route = routing.evaluate(definition, routing.facts_for_report(report, patient))
    sla = int(route.get("sla_minutes") or 1440)
    due = db.now() + timedelta(minutes=sla)

    cards = []
    for role in route.get("roles") or ["assistant"]:
        card = create_card(
            practice_id=ctx.practice_id,
            card_type="clinical_review" if role == "orthodontist" else "patient_outreach",
            patient_id=patient_id,
            title=f"Report: {payload.title.strip()}",
            context=(
                f"{payload.category.replace('_', ' ')} · reported "
                f"{payload.severity_hint or 'no severity given'} · rule {route.get('rule_id')}"
            ),
            owner_role=role,
            priority=route.get("urgency") or "routine",
            due_at=due,
            source_type="problem_report",
            source_id=str(report["id"]),
            evidence={"report_id": str(report["id"]), "rule_id": route.get("rule_id"),
                      "practice_urgency_suggestion": route.get("urgency")},
            actor_user_id=ctx.user_id,
        )
        cards.append(str(card["id"]))

    db.execute(
        "UPDATE problem_reports SET status = 'new', card_id = %s WHERE id = %s",
        (cards[0] if cards else None, report["id"]),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=patient_id, event_type="report_submitted",
        summary=f"Problem reported: {payload.title.strip()}",
        payload={"report_id": str(report["id"]), "category": payload.category,
                 "severity": payload.severity_hint, "photo": bool(photo_ref)},
        visibility="both", actor_user_id=ctx.user_id, source_type="problem_report",
        source_id=str(report["id"]),
    )
    queue_notification(
        practice=ctx["practice"], patient_id=patient_id, channel="in_app",
        template_id="report_received",
        rendered="We received your message. A clinician will review it and reply here.",
        dedupe_key=f"report-received:{report['id']}",
    )
    audit(ctx, "report.submitted", "problem_report", str(report["id"]),
          metadata={"category": payload.category, "rule": route.get("rule_id"),
                    "cards": cards})

    return {
        "id": str(report["id"]),
        "status": "new",
        "received_at": report["created_at"].isoformat(),
        "cards": cards,
        "message": "A clinician reviews every report. You will see the reply in your care feed.",
        "safe_route": "/safe-route",
    }


@router.post("/patients/{patient_id}/problem-reports/with-photo")
async def submit_report_with_photo(
    patient_id: str,
    request: Request,
    title: str = Form(...),
    description: str = Form(...),
    category: str = Form("other"),
    severity_hint: str | None = Form(None),
    photo: UploadFile | None = File(None),
) -> dict[str, Any]:
    photo_ref = None
    if photo is not None:
        data = await photo.read()
        if data:
            photo_ref = _store_photo(data, load_context(request).practice_id)
    payload = ReportIn(title=title, description=description, category=category,
                       severity_hint=severity_hint)
    if photo_ref:
        ctx = load_context(request)
        report = db.insert(
            """
            INSERT INTO problem_reports
                (practice_id, patient_id, created_by, title, description, category,
                 severity_hint, photo_ref)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """,
            (ctx.practice_id, patient_id, ctx.user_id, payload.title, payload.description,
             payload.category, payload.severity_hint, photo_ref),
        )
        return {"id": str(report["id"]), "status": "new", "photo": True}
    return submit_report(patient_id, payload, request)


@router.get("/attachments/{practice_id}/{name}")
def get_attachment(practice_id: str, name: str, request: Request) -> FileResponse:
    ctx = load_context(request)
    if practice_id != ctx.practice_id:
        raise forbidden("That attachment belongs to another practice.")
    path = (UPLOAD_DIR / practice_id / name).resolve()
    if not str(path).startswith(str(UPLOAD_DIR.resolve())) or not path.exists():
        raise not_found("attachment")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=300"})


@router.get("/problem-reports")
def list_reports(request: Request, status: str | None = None,
                 limit: int = 60) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    clauses = ["r.practice_id = %s"]
    params: list[Any] = [ctx.practice_id]
    if status:
        clauses.append("r.status = %s")
        params.append(status)
    rows = db.fetch_all(
        f"""
        SELECT r.*, p.first_name, p.last_name, p.external_ref, u.full_name AS triaged_by_name
          FROM problem_reports r
          JOIN patients p ON p.id = r.patient_id
          LEFT JOIN users u ON u.id = r.triaged_by
         WHERE {' AND '.join(clauses)}
         ORDER BY CASE r.status WHEN 'new' THEN 0 WHEN 'triaged' THEN 1 ELSE 2 END,
                  r.created_at DESC
         LIMIT %s
        """,
        (*params, limit),
    )
    out = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "title": r["title"],
            "category": r["category"],
            "severity_hint": r["severity_hint"],
            "status": r["status"],
            "urgency": r["urgency"],
            "patient": f"{r['first_name']} {r['last_name']}",
            "patient_id": str(r["patient_id"]),
            "external_ref": r["external_ref"],
            "created_at": r["created_at"].isoformat(),
            "triaged_at": r["triaged_at"].isoformat() if r["triaged_at"] else None,
            "triaged_by": r["triaged_by_name"],
            "has_photo": bool(r["photo_ref"]),
            "card_id": str(r["card_id"]) if r["card_id"] else None,
            "age_minutes": round((db.now() - r["created_at"]).total_seconds() / 60, 1),
        })
    return out


@router.get("/problem-reports/{report_id}")
def get_report(report_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    row = db.fetch_one(
        """
        SELECT r.*, p.first_name, p.last_name, p.external_ref, p.appliance, p.date_of_birth
          FROM problem_reports r JOIN patients p ON p.id = r.patient_id
         WHERE r.id = %s AND r.practice_id = %s
        """,
        (report_id, ctx.practice_id),
    )
    if not row:
        raise not_found("report")
    require_patient(ctx, str(row["patient_id"]))
    definition = routing.active_definition(ctx.practice_id)
    suggestion = routing.evaluate(definition, routing.facts_for_report(row, row))
    events = db.fetch_all(
        """
        SELECT summary, event_type, recorded_at, visibility FROM care_events
         WHERE patient_id = %s AND source_id = %s
         ORDER BY recorded_at
        """,
        (row["patient_id"], report_id),
    )
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "description": row["description"],
        "category": row["category"],
        "severity_hint": row["severity_hint"],
        "status": row["status"],
        "urgency": row["urgency"],
        "triage_note": row["triage_note"],
        "approved_instruction": row["approved_instruction"],
        "triaged_at": row["triaged_at"].isoformat() if row["triaged_at"] else None,
        "created_at": row["created_at"].isoformat(),
        "photo_ref": row["photo_ref"],
        "photo_url": f"/v1/attachments/{row['photo_ref']}" if row["photo_ref"] else None,
        "card_id": str(row["card_id"]) if row["card_id"] else None,
        "patient": {
            "id": str(row["patient_id"]),
            "name": f"{row['first_name']} {row['last_name']}",
            "external_ref": row["external_ref"],
            "appliance": row["appliance"],
            "date_of_birth": row["date_of_birth"].isoformat() if row["date_of_birth"] else None,
        },
        "rule_suggestion": {
            "urgency": suggestion.get("urgency"),
            "rule_id": suggestion.get("rule_id"),
            "sla_minutes": suggestion.get("sla_minutes"),
            "roles": suggestion.get("roles"),
            "instruction_slot": suggestion.get("instruction_slot"),
        },
        "events": [
            {"summary": e["summary"], "type": e["event_type"], "at": e["recorded_at"].isoformat()}
            for e in events
        ],
        "instruction_options": _instruction_options(ctx.practice_id),
    }


def _instruction_options(practice_id: str) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT cv.id, cv.body, cv.version, ci.title, ci.slug
          FROM content_versions cv JOIN content_items ci ON ci.id = cv.item_id
         WHERE cv.practice_id = %s AND cv.state = 'active'
         ORDER BY ci.title
        """,
        (practice_id,),
    )
    return [
        {"id": str(r["id"]), "title": r["title"], "slug": r["slug"], "body": r["body"],
         "version": r["version"]}
        for r in rows
    ]


class TriageIn(BaseModel):
    urgency: str = Field(pattern="^(routine|soon|urgent)$")
    note: str = Field(min_length=3, max_length=1200)
    instruction_version_id: str | None = None
    instruction_text: str | None = None
    route_to: list[str] | None = None
    close_duplicate_cards: bool = True


@router.post("/problem-reports/{report_id}/triage")
def triage(report_id: str, payload: TriageIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("triage")

    report = db.fetch_one(
        "SELECT * FROM problem_reports WHERE id = %s AND practice_id = %s",
        (report_id, ctx.practice_id),
    )
    if not report:
        raise not_found("report")
    if report["status"] == "closed":
        raise AppError("report_closed", "This report is already closed.", 409)

    patient = db.fetch_one("SELECT * FROM patients WHERE id = %s", (report["patient_id"],))

    instruction = payload.instruction_text
    version_id = None
    if payload.instruction_version_id:
        version = db.fetch_one(
            """
            SELECT cv.*, ci.title FROM content_versions cv JOIN content_items ci ON ci.id = cv.item_id
             WHERE cv.id = %s AND cv.practice_id = %s AND cv.state = 'active'
            """,
            (payload.instruction_version_id, ctx.practice_id),
        )
        if not version:
            raise AppError("instruction_unavailable", "That approved instruction is not active.", 422)
        instruction = version["body"]
        version_id = str(version["id"])
    if not instruction:
        raise AppError("instruction_required", "Select an approved instruction or write one.", 422)

    db.execute(
        """
        UPDATE problem_reports
           SET status = 'triaged', urgency = %s, triage_note = %s, approved_instruction = %s,
               instruction_version_id = %s, triaged_by = %s, triaged_at = now()
         WHERE id = %s
        """,
        (payload.urgency, payload.note, instruction, version_id, ctx.user_id, report_id),
    )

    # Resolve routed cards: close the pre-routing cards and re-route to chosen roles.
    roles = payload.route_to or routing.evaluate(
        routing.active_definition(ctx.practice_id),
        routing.facts_for_report(report, patient),
    ).get("roles") or ["orthodontist"]
    priority = payload.urgency
    sla_hours = {"urgent": 1, "soon": 4, "routine": 24}[payload.urgency]
    created_cards = []
    if payload.close_duplicate_cards:
        db.execute(
            """
            UPDATE cards SET state = 'cancelled', cancellation_reason = 'superseded by human triage',
                   updated_at = now()
             WHERE source_type = 'problem_report' AND source_id = %s
               AND state IN ('available','acknowledged')
            """,
            (report_id,),
        )
    for role in roles:
        card = create_card(
            practice_id=ctx.practice_id,
            card_type="clinical_review" if role == "orthodontist" else "patient_outreach",
            patient_id=str(report["patient_id"]),
            title=f"{payload.urgency.title()} review: {report['title']}",
            context=f"Human triage by {ctx['user']['full_name']} · {payload.note}",
            owner_role=role,
            priority=priority,
            due_at=db.now() + timedelta(hours=sla_hours),
            source_type="problem_report",
            source_id=report_id,
            evidence={"report_id": report_id, "instruction_version_id": version_id},
            actor_user_id=ctx.user_id,
        )
        created_cards.append({"id": str(card["id"]), "owner_role": role})

    message = db.insert(
        """
        INSERT INTO messages (practice_id, patient_id, author_user_id, audience, body)
        VALUES (%s,%s,%s,'family',%s) RETURNING *
        """,
        (ctx.practice_id, report["patient_id"], ctx.user_id, instruction),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=str(report["patient_id"]),
        event_type="triage_decision",
        summary=f"Clinician reviewed your report — {payload.urgency} priority",
        payload={"report_id": report_id, "urgency": payload.urgency,
                 "instruction": instruction, "message_id": str(message["id"])},
        visibility="both", actor_user_id=ctx.user_id, source_type="problem_report",
        source_id=report_id,
    )
    queue_notification(
        practice=ctx["practice"], patient_id=str(report["patient_id"]),
        channel="sms" if payload.urgency != "urgent" else "sms",
        template_id="triage_reply",
        rendered="Your orthodontic team replied to your report. Open LiveRecord to read it.",
        dedupe_key=f"triage:{report_id}:{payload.urgency}",
        urgent=payload.urgency == "urgent",
    )
    audit(ctx, "report.triaged", "problem_report", report_id,
          metadata={"urgency": payload.urgency, "roles": roles,
                    "instruction_version_id": version_id})

    return {
        "id": report_id,
        "status": "triaged",
        "urgency": payload.urgency,
        "cards": created_cards,
        "message": "Reply published to the family feed and routed cards created.",
        "rule_agreement": report["status"] == "new",
    }


@router.get("/problem-reports/{report_id}/preview")
def preview_route(report_id: str, request: Request) -> dict[str, Any]:
    """Preview what the active rule set would do — no state change."""
    ctx = load_context(request)
    require_staff(ctx)
    report = db.fetch_one(
        "SELECT * FROM problem_reports WHERE id = %s AND practice_id = %s",
        (report_id, ctx.practice_id),
    )
    if not report:
        raise not_found("report")
    patient = db.fetch_one("SELECT * FROM patients WHERE id = %s", (report["patient_id"],))
    definition = routing.active_definition(ctx.practice_id)
    facts = routing.facts_for_report(report, patient)
    return {"facts": facts, "route": routing.evaluate(definition, facts),
            "definition_version": definition.get("version")}
