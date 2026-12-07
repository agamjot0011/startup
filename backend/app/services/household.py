"""Family view: one parent screen for every child in treatment.

The household is derived from verified guardian links — no new table. The
"most important thing this month" card is picked by a fixed precedence order,
not by scoring, so a parent can learn what the top of the screen means.
"""
from __future__ import annotations

from typing import Any

from .. import db
from . import metrics as metric_service


def _patients(user_id: str, practice_id: str) -> list[dict[str, Any]]:
    return db.fetch_all(
        """
        SELECT p.*, gl.relationship, gl.scope
          FROM guardian_links gl JOIN patients p ON p.id = gl.patient_id
         WHERE gl.user_id = %s AND gl.practice_id = %s AND gl.status = 'verified'
         ORDER BY p.first_name
        """,
        (user_id, practice_id),
    )


def _child_summary(practice_id: str, patient: dict[str, Any]) -> dict[str, Any]:
    pid = str(patient["id"])
    open_reports = db.fetch_value(
        """
        SELECT count(*) FROM problem_reports
         WHERE patient_id = %s AND status IN ('new','triaged')
        """,
        (pid,),
    )
    open_cards = db.fetch_value(
        """
        SELECT count(*) FROM cards
         WHERE patient_id = %s AND state NOT IN ('closed','cancelled')
        """,
        (pid,),
    )
    next_appt = db.fetch_one(
        """
        SELECT starts_at, kind, chair FROM appointments
         WHERE patient_id = %s AND starts_at > now() AND status = 'scheduled'
         ORDER BY starts_at LIMIT 1
        """,
        (pid,),
    )
    retention = db.fetch_one(
        "SELECT id, status FROM retention_plans WHERE patient_id = %s", (pid,)
    )
    return {
        "id": pid,
        "display_name": f"{patient['first_name']} {patient['last_name']}",
        "first_name": patient["first_name"],
        "external_ref": patient["external_ref"],
        "status": patient["status"],
        "appliance": patient["appliance"],
        "next_visit_at": patient["next_visit_at"].isoformat() if patient["next_visit_at"] else None,
        "expected_finish": patient["expected_finish"].isoformat() if patient["expected_finish"] else None,
        "relationship": patient.get("relationship"),
        "open_reports": int(open_reports or 0),
        "open_cards": int(open_cards or 0),
        "next_appointment": {
            "starts_at": next_appt["starts_at"].isoformat(),
            "kind": next_appt["kind"],
            "chair": next_appt["chair"],
        } if next_appt else None,
        "retention": {"id": str(retention["id"]), "status": retention["status"]} if retention else None,
    }


def household(user_id: str, practice_id: str) -> dict[str, Any]:
    patients = _patients(user_id, practice_id)
    children = [_child_summary(practice_id, p) for p in patients]
    return {
        "practice_id": practice_id,
        "patient_count": len(children),
        "patients": [{"patient": c} for c in children],
        "children": children,
    }


def priority(user_id: str, practice_id: str) -> dict[str, Any]:
    """Exactly one card, chosen by fixed precedence (see the phase 2 plan)."""
    patients = _patients(user_id, practice_id)
    if not patients:
        return {"kind": "none", "reason": "no_children", "headline": "No one is in your care circle yet."}

    ids = [str(p["id"]) for p in patients]

    # 1. An open report or an unanswered clinician reply.
    report = db.fetch_one(
        """
        SELECT r.*, p.first_name FROM problem_reports r JOIN patients p ON p.id = r.patient_id
         WHERE r.patient_id = ANY(%s::uuid[]) AND r.status <> 'closed'
         ORDER BY r.created_at DESC LIMIT 1
        """,
        (ids,),
    )
    if report:
        return {
            "kind": "report", "reason": "open_report", "patient_id": str(report["patient_id"]),
            "headline": f"{report['first_name']}: your report is with the clinical team",
            "detail": report["title"], "at": report["created_at"].isoformat(),
            "action": {"label": "View record", "to": f"/family/patients/{report['patient_id']}/timeline"},
        }

    # 2. A check-in or retention photograph due.
    retention = db.fetch_one(
        """
        SELECT e.*, rp.patient_id, p.first_name
          FROM retention_events e
          JOIN retention_plans rp ON rp.id = e.plan_id
          JOIN patients p ON p.id = rp.patient_id
         WHERE rp.patient_id = ANY(%s::uuid[]) AND e.kind = 'photo_checkin'
           AND e.state IN ('pending','missed')
         ORDER BY e.due_at LIMIT 1
        """,
        (ids,),
    )
    if retention:
        overdue = retention["state"] == "missed"
        return {
            "kind": "retention_photos", "reason": "photos_due", "patient_id": str(retention["patient_id"]),
            "headline": f"{retention['first_name']}: {'overdue' if overdue else 'due'} retainer photos",
            "detail": "Upload a photograph from your phone — it takes under a minute.",
            "at": retention["due_at"].isoformat() if retention["due_at"] else None,
            "action": {"label": "Upload photos", "to": "/family/retention"},
        }

    # 3. An appointment inside the next 48 hours.
    appt = db.fetch_one(
        """
        SELECT a.*, p.first_name FROM appointments a JOIN patients p ON p.id = a.patient_id
         WHERE a.patient_id = ANY(%s::uuid[]) AND a.status = 'scheduled'
           AND a.starts_at BETWEEN now() AND now() + interval '48 hours'
         ORDER BY a.starts_at LIMIT 1
        """,
        (ids,),
    )
    if appt:
        local = appt["starts_at"]
        return {
            "kind": "appointment", "reason": "appointment_soon", "patient_id": str(appt["patient_id"]),
            "headline": f"{appt['first_name']}: visit coming up",
            "detail": f"{appt['kind'].replace('_', ' ')} at {local.strftime('%a %d %b, %H:%M')}",
            "at": local.isoformat(),
            "action": {"label": "See today", "to": f"/family/patients/{appt['patient_id']}/today"},
        }

    # 4. A retention fee due.
    fee = db.fetch_one(
        """
        SELECT e.*, rp.patient_id, rp.fee_amount, p.first_name
          FROM retention_events e
          JOIN retention_plans rp ON rp.id = e.plan_id
          JOIN patients p ON p.id = rp.patient_id
         WHERE rp.patient_id = ANY(%s::uuid[]) AND e.kind = 'fee_charge'
           AND e.state = 'pending'
         ORDER BY e.due_at LIMIT 1
        """,
        (ids,),
    )
    if fee:
        return {
            "kind": "retention_fee", "reason": "fee_due", "patient_id": str(fee["patient_id"]),
            "headline": f"{fee['first_name']}: annual retainer plan renewal",
            "detail": f"${float(fee['fee_amount']):,.0f} keeps the retention plan active.",
            "at": fee["due_at"].isoformat() if fee["due_at"] else None,
            "action": {"label": "View plan", "to": "/family/retention"},
        }

    # 5. Nothing needs the parent — say so explicitly.
    return {
        "kind": "none", "reason": "nothing_outstanding",
        "headline": "Nothing needs you this month",
        "detail": "Everything is on track. We will tell you the moment something changes.",
        "action": None,
    }
