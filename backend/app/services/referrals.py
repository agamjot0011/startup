"""Referring-dentist report: a signed, hashed summary of the care record.

Nothing leaves the practice without a clinician's signature. The database
enforces that with a check constraint, so a bug here cannot send an unsigned
clinical summary about a named minor.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .. import db, events
from ..errors import AppError, conflict, not_found

MILESTONES = ("start", "mid", "debond", "annual")
DEFINITION_VERSION = "referral-report-v1"


def _hash(body: dict[str, Any]) -> str:
    material = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def dentists(practice_id: str, *, active_only: bool = True) -> list[dict[str, Any]]:
    clause = "AND active = true" if active_only else ""
    rows = db.fetch_all(
        f"SELECT * FROM referring_dentists WHERE practice_id = %s {clause} ORDER BY full_name",
        (practice_id,),
    )
    out = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "full_name": r["full_name"],
            "practice_name": r["practice_name"],
            "email": r["email"],
            "phone": r["phone"],
            "preferred_channel": r["preferred_channel"],
            "consent_to_share": r["consent_to_share"],
            "active": r["active"],
        })
    return out


def add_dentist(practice_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not payload.get("full_name"):
        raise AppError("name_required", "The dentist's name is required.", 422)
    row = db.insert(
        """
        INSERT INTO referring_dentists
            (practice_id, full_name, practice_name, email, phone, preferred_channel, consent_to_share)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (
            practice_id, payload["full_name"], payload.get("practice_name"),
            payload.get("email"), payload.get("phone"),
            payload.get("preferred_channel", "email"),
            bool(payload.get("consent_to_share", True)),
        ),
    )
    return {"id": str(row["id"]), "full_name": row["full_name"]}


def _patient_body(practice_id: str, patient_id: str, milestone: str) -> dict[str, Any]:
    patient = db.fetch_one("SELECT * FROM patients WHERE id = %s", (patient_id,))
    if not patient:
        raise not_found("patient")
    rows = events.timeline(practice_id, patient_id, limit=40)
    highlights = [
        {"type": r["event_type"], "summary": r["summary"], "at": r["recorded_at"].isoformat()}
        for r in rows[:12]
    ]
    return {
        "definition_version": DEFINITION_VERSION,
        "milestone": milestone,
        "patient": {
            "display_name": f"{patient['first_name']} {patient['last_name']}",
            "external_ref": patient["external_ref"],
            "appliance": patient["appliance"],
            "treatment_start": patient["treatment_start"].isoformat() if patient["treatment_start"] else None,
            "expected_finish": patient["expected_finish"].isoformat() if patient["expected_finish"] else None,
            "status": patient["status"],
        },
        "narrative": (
            f"Progress summary at the {milestone} milestone. "
            f"{len(highlights)} recorded care events are summarised below. "
            "Prepared for the referring dentist; clinical judgement remains with the orthodontist."
        ),
        "highlights": highlights,
    }


def draft(practice_id: str, patient_id: str, dentist_id: str, milestone: str,
          actor: str | None) -> dict[str, Any]:
    if milestone not in MILESTONES:
        raise AppError("bad_milestone", f"milestone must be one of {', '.join(MILESTONES)}.", 422)
    dentist = db.fetch_one(
        "SELECT * FROM referring_dentists WHERE id = %s AND practice_id = %s",
        (dentist_id, practice_id),
    )
    if not dentist:
        raise not_found("referring dentist")
    body = _patient_body(practice_id, patient_id, milestone)
    row = db.insert(
        """
        INSERT INTO referral_reports (practice_id, patient_id, dentist_id, milestone, body, body_hash)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (practice_id, patient_id, dentist_id, milestone, json.dumps(body, default=str), _hash(body)),
    )
    return hydrate(row, dentist)


def hydrate(row: dict[str, Any], dentist: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {k: (str(v) if k in ("id", "patient_id", "dentist_id") else v) for k, v in row.items()}
    out["body"] = db.as_json(out["body"]) or {}
    out["signed_by"] = str(out["signed_by"]) if out["signed_by"] else None
    for key in ("signed_at", "sent_at", "created_at"):
        out[key] = out[key].isoformat() if out.get(key) else None
    out["dentist"] = {
        "id": str(dentist["id"]),
        "full_name": dentist["full_name"],
        "email": dentist["email"],
        "consent_to_share": dentist["consent_to_share"],
    } if dentist else None
    return out


def get_report(report_id: str, practice_id: str) -> dict[str, Any]:
    row = db.fetch_one(
        "SELECT * FROM referral_reports WHERE id = %s AND practice_id = %s",
        (report_id, practice_id),
    )
    if not row:
        raise not_found("referral report")
    dentist = db.fetch_one("SELECT * FROM referring_dentists WHERE id = %s", (row["dentist_id"],))
    return hydrate(row, dentist)


def list_reports(practice_id: str, limit: int = 50) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT rr.*, p.first_name, p.last_name, d.full_name AS dentist_name
          FROM referral_reports rr
          JOIN patients p ON p.id = rr.patient_id
          JOIN referring_dentists d ON d.id = rr.dentist_id
         WHERE rr.practice_id = %s
         ORDER BY rr.created_at DESC LIMIT %s
        """,
        (practice_id, limit),
    )
    out = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "patient": f"{r['first_name']} {r['last_name']}",
            "dentist": r["dentist_name"],
            "milestone": r["milestone"],
            "state": r["state"],
            "signed_at": r["signed_at"].isoformat() if r["signed_at"] else None,
            "sent_at": r["sent_at"].isoformat() if r["sent_at"] else None,
            "created_at": r["created_at"].isoformat(),
        })
    return out


def sign(report_id: str, practice_id: str, signer: str | None) -> dict[str, Any]:
    report = db.fetch_one(
        "SELECT * FROM referral_reports WHERE id = %s AND practice_id = %s",
        (report_id, practice_id),
    )
    if not report:
        raise not_found("referral report")
    if report["state"] == "sent":
        raise conflict("already_sent", "This report has already been sent.")
    body = db.as_json(report["body"]) or {}
    if report["body_hash"] and _hash(body) != report["body_hash"]:
        raise conflict("body_changed", "The report body changed after it was drafted. Regenerate it.")
    row = db.insert(
        """
        UPDATE referral_reports
           SET state = 'signed', signed_by = %s, signed_at = now()
         WHERE id = %s RETURNING *
        """,
        (signer, report_id),
    )
    dentist = db.fetch_one("SELECT * FROM referring_dentists WHERE id = %s", (row["dentist_id"],))
    return hydrate(row, dentist)


def send(report_id: str, practice_id: str, actor: str | None) -> dict[str, Any]:
    report = db.fetch_one(
        "SELECT * FROM referral_reports WHERE id = %s AND practice_id = %s",
        (report_id, practice_id),
    )
    if not report:
        raise not_found("referral report")
    if not report["signed_by"] or not report["signed_at"]:
        raise AppError("signature_required", "A clinician must sign this report before it is sent.", 409)
    dentist = db.fetch_one("SELECT * FROM referring_dentists WHERE id = %s", (report["dentist_id"],))
    if not dentist or not dentist["consent_to_share"]:
        raise AppError("no_consent", "This dentist has not consented to receive reports.", 409)
    if not dentist["email"]:
        raise AppError("no_address", "This dentist has no email address on file.", 409)

    row = db.insert(
        """
        UPDATE referral_reports SET state = 'sent', sent_at = now()
         WHERE id = %s RETURNING *
        """,
        (report_id,),
    )
    db.execute(
        """
        INSERT INTO notification_commands
            (practice_id, patient_id, channel, template_id, rendered, state, not_before, dedupe_key)
        VALUES (%s,%s,'email','referral_report',%s,'queued',now(),%s)
        ON CONFLICT (practice_id, dedupe_key) DO NOTHING
        """,
        (
            practice_id, str(report["patient_id"]),
            f"Progress summary for {report['milestone']} milestone",
            f"referral:{report_id}",
        ),
    )
    events.emit_event(
        practice_id=practice_id, patient_id=str(report["patient_id"]),
        event_type="referral_sent",
        summary=f"Progress summary sent to {dentist['full_name']} ({report['milestone']})",
        payload={"report_id": str(report_id), "dentist": dentist["full_name"]},
        visibility="staff", actor_user_id=actor,
        source_type="referral", source_id=str(report_id),
    )
    return hydrate(row, dentist)
