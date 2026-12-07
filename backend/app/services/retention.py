"""Retainer-for-Life: enrolment at debond, scheduled photography, replacement.

The plan rides on the existing patient lifecycle. A case moving to
``retention`` creates one plan; the plan schedules its own events; an overdue
event becomes ordinary front-desk work through the existing card system.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .. import db, events
from ..errors import AppError, conflict, not_found
from .cards import create_card

DEFAULT_FEE = 249.00
CHECKIN_MONTHS = (6, 12)


def _add_months(value: date, months: int) -> date:
    year = value.year + (value.month - 1 + months) // 12
    month = (value.month - 1 + months) % 12 + 1
    day = min(value.day, 28)
    return date(year, month, day)


def get_plan(plan_id: str) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM retention_plans WHERE id = %s", (plan_id,))
    if not row:
        raise not_found("retention plan")
    return row


def enrol(practice_id: str, patient_id: str, *, debond_date: date | None = None,
          fee: float | None = None, actor: str | None = None) -> dict[str, Any]:
    """Create the plan once. Repeat calls return the existing plan unchanged."""
    existing = db.fetch_one(
        "SELECT * FROM retention_plans WHERE patient_id = %s", (patient_id,)
    )
    if existing:
        return hydrate(existing)

    debond = debond_date or date.today()
    plan = db.insert(
        """
        INSERT INTO retention_plans
            (practice_id, patient_id, debond_date, fee_amount, billing_anchor)
        VALUES (%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (practice_id, patient_id, debond, fee or DEFAULT_FEE, debond),
    )

    # 6- and 12-month photographic check-ins, each with its own deadline.
    tz_anchor = db.now()
    for months in CHECKIN_MONTHS:
        due = _add_months(debond, months)
        due_at = datetime(due.year, due.month, due.day, 9, 0, tzinfo=tz_anchor.tzinfo)
        db.execute(
            """
            INSERT INTO retention_events (plan_id, practice_id, kind, due_at, state)
            VALUES (%s,%s,'photo_checkin',%s,'pending')
            """,
            (plan["id"], practice_id, due_at),
        )

    # First annual fee is charged at the anniversary of debond.
    anniversary = _add_months(debond, 12)
    db.execute(
        """
        INSERT INTO retention_events (plan_id, practice_id, kind, due_at, state)
        VALUES (%s,%s,'fee_charge',%s,'pending')
        """,
        (plan["id"], practice_id, datetime(anniversary.year, anniversary.month, anniversary.day, 9, 0, tzinfo=tz_anchor.tzinfo)),
    )

    db.execute(
        "UPDATE patients SET status = 'retention' WHERE id = %s AND status = 'active'",
        (patient_id,),
    )
    events.emit_event(
        practice_id=practice_id, patient_id=patient_id, event_type="retention_enrolled",
        summary="Enrolled in Retainer-for-Life at debond",
        payload={"debond_date": debond.isoformat(), "fee": float(plan["fee_amount"])},
        actor_user_id=actor, source_type="retention", source_id=str(plan["id"]),
    )
    return hydrate(plan)


def hydrate(plan: dict[str, Any]) -> dict[str, Any]:
    out = {k: (str(v) if k == "id" else v) for k, v in plan.items()}
    out["debond_date"] = out["debond_date"].isoformat()
    out["billing_anchor"] = out["billing_anchor"].isoformat()
    out["enrolled_at"] = out["enrolled_at"].isoformat()
    out["fee_amount"] = float(out["fee_amount"])
    out["events"] = list_events(str(plan["id"]))
    return out


def list_events(plan_id: str) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        "SELECT * FROM retention_events WHERE plan_id = %s ORDER BY due_at NULLS LAST, created_at",
        (plan_id,),
    )
    out = []
    for r in rows:
        item = {k: (str(v) if k == "id" else v) for k, v in r.items()}
        item["plan_id"] = str(item["plan_id"])
        item["due_at"] = item["due_at"].isoformat() if item["due_at"] else None
        item["completed_at"] = item["completed_at"].isoformat() if item["completed_at"] else None
        item["created_at"] = item["created_at"].isoformat()
        item["photo_refs"] = list(item.get("photo_refs") or [])
        item["is_overdue"] = bool(
            item["due_at"] and item["state"] in ("pending", "received")
            and datetime.fromisoformat(item["due_at"]) < db.now()
        )
        out.append(item)
    return out


def list_plans(practice_id: str) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT rp.*, p.first_name, p.last_name, p.external_ref,
               (SELECT min(due_at) FROM retention_events e
                 WHERE e.plan_id = rp.id AND e.state IN ('pending','received')) AS next_due,
               (SELECT count(*) FROM retention_events e
                 WHERE e.plan_id = rp.id AND e.state = 'missed') AS missed_count
          FROM retention_plans rp JOIN patients p ON p.id = rp.patient_id
         WHERE rp.practice_id = %s
         ORDER BY next_due NULLS LAST
        """,
        (practice_id,),
    )
    out = []
    for r in rows:
        item = {k: (str(v) if k == "id" else v) for k, v in r.items()}
        item["patient_id"] = str(item["patient_id"])
        item["debond_date"] = item["debond_date"].isoformat()
        item["billing_anchor"] = item["billing_anchor"].isoformat()
        item["enrolled_at"] = item["enrolled_at"].isoformat()
        item["fee_amount"] = float(item["fee_amount"])
        item["next_due"] = item["next_due"].isoformat() if item["next_due"] else None
        item["patient"] = {
            "id": str(r["patient_id"]),
            "first_name": r["first_name"], "last_name": r["last_name"],
            "display_name": f"{r['first_name']} {r['last_name']}",
            "external_ref": r["external_ref"],
        }
        out.append(item)
    return out


def family_plans(practice_id: str, patient_ids: list[str]) -> list[dict[str, Any]]:
    if not patient_ids:
        return []
    rows = db.fetch_all(
        "SELECT * FROM retention_plans WHERE practice_id = %s AND patient_id = ANY(%s::uuid[])",
        (practice_id, patient_ids),
    )
    return [hydrate(r) for r in rows]


def add_photo(event_id: str, practice_id: str, photos: list[str], actor: str | None) -> dict[str, Any]:
    row = db.fetch_one(
        "SELECT * FROM retention_events WHERE id = %s AND practice_id = %s", (event_id, practice_id)
    )
    if not row:
        raise not_found("check-in")
    if row["state"] not in ("pending", "received", "missed"):
        raise conflict("already_reviewed", "This check-in has already been reviewed.")
    if not photos:
        raise AppError("photo_required", "Add at least one photograph.", 422)
    updated = db.insert(
        """
        UPDATE retention_events
           SET photo_refs = %s, state = 'received', completed_at = now()
         WHERE id = %s RETURNING *
        """,
        (photos, event_id),
    )
    plan = get_plan(str(row["plan_id"]))
    events.emit_event(
        practice_id=practice_id, patient_id=str(plan["patient_id"]),
        event_type="retention_photos", summary="Retention check-in photographs received",
        payload={"event_id": str(event_id), "photos": len(photos)},
        actor_user_id=actor, source_type="retention", source_id=str(event_id),
    )
    return {"id": str(updated["id"]), "state": updated["state"]}


def review(event_id: str, practice_id: str, *, outcome: str, note: str,
           reviewer: str | None) -> dict[str, Any]:
    row = db.fetch_one(
        "SELECT * FROM retention_events WHERE id = %s AND practice_id = %s", (event_id, practice_id)
    )
    if not row:
        raise not_found("check-in")
    if outcome not in ("fit_ok", "fit_issue", "unreadable"):
        raise AppError("bad_outcome", "Choose fit_ok, fit_issue or unreadable.", 422)
    updated = db.insert(
        """
        UPDATE retention_events
           SET state = 'reviewed', reviewed_by = %s, review_note = %s
         WHERE id = %s RETURNING *
        """,
        (reviewer, f"{outcome}: {note}".strip(": "), event_id),
    )
    plan = get_plan(str(row["plan_id"]))
    events.emit_event(
        practice_id=practice_id, patient_id=str(plan["patient_id"]),
        event_type="retention_reviewed",
        summary=f"Retention check-in reviewed — {outcome.replace('_', ' ')}",
        payload={"event_id": str(event_id), "outcome": outcome, "note": note},
        actor_user_id=reviewer, source_type="retention", source_id=str(event_id),
    )
    # A fit problem becomes front-desk work, never an automatic clinical claim.
    if outcome == "fit_issue":
        create_card(
            practice_id=practice_id, patient_id=str(plan["patient_id"]),
            card_type="patient_outreach", title="Retainer fit issue — arrange review",
            context="Retention check-in flagged a fit problem. Contact the family.",
            priority="soon", source_type="retention", source_id=str(event_id),
            actor_user_id=reviewer,
        )
    return {"id": str(updated["id"]), "state": updated["state"]}


def order_replacement(plan_id: str, practice_id: str, actor: str | None) -> dict[str, Any]:
    plan = get_plan(plan_id)
    if str(plan["practice_id"]) != practice_id:
        raise not_found("retention plan")
    row = db.insert(
        """
        INSERT INTO retention_events (plan_id, practice_id, kind, due_at, state, completed_at)
        VALUES (%s,%s,'replacement_order', now(), 'received', now())
        RETURNING *
        """,
        (plan_id, practice_id),
    )
    card = create_card(
        practice_id=practice_id, patient_id=str(plan["patient_id"]),
        card_type="chair_prep", title="Replacement retainer to prepare",
        context="Family requested a replacement retainer from the retention plan.",
        priority="routine", source_type="retention", source_id=str(row["id"]),
        actor_user_id=actor,
    )
    events.emit_event(
        practice_id=practice_id, patient_id=str(plan["patient_id"]),
        event_type="retention_replacement", summary="Replacement retainer requested",
        payload={"event_id": str(row["id"])}, actor_user_id=actor,
        source_type="retention", source_id=str(row["id"]),
    )
    return {"id": str(row["id"]), "state": row["state"], "card_id": str(card["id"])}


def sweep(practice_id: str) -> dict[str, Any]:
    """Mark overdue check-ins missed and raise a card for each, once."""
    overdue = db.fetch_all(
        """
        SELECT e.*, rp.patient_id, p.first_name, p.last_name
          FROM retention_events e
          JOIN retention_plans rp ON rp.id = e.plan_id
          JOIN patients p ON p.id = rp.patient_id
         WHERE e.practice_id = %s AND e.state = 'pending'
           AND e.due_at IS NOT NULL AND e.due_at < now()
        """,
        (practice_id,),
    )
    raised = 0
    for e in overdue:
        db.execute(
            "UPDATE retention_events SET state = 'missed' WHERE id = %s AND state = 'pending'",
            (e["id"],),
        )
        already = db.fetch_one(
            "SELECT 1 FROM cards WHERE practice_id = %s AND source_type = 'retention' AND source_id = %s",
            (practice_id, str(e["id"])),
        )
        if not already:
            create_card(
                practice_id=practice_id, patient_id=str(e["patient_id"]),
                card_type="patient_outreach",
                title=f"Overdue retention {e['kind'].replace('_', ' ')} — {e['first_name']} {e['last_name']}",
                context="Retention plan event passed its deadline without a response.",
                priority="routine", source_type="retention", source_id=str(e["id"]),
            )
            raised += 1
    return {"overdue": len(overdue), "raised": raised}


def summary(practice_id: str) -> dict[str, Any]:
    row = db.fetch_one(
        """
        SELECT count(*) FILTER (WHERE status = 'active') AS active,
               count(*) FILTER (WHERE status = 'lapsed') AS lapsed,
               count(*) AS total,
               COALESCE(sum(fee_amount) FILTER (WHERE status = 'active'), 0) AS annual_recurring
          FROM retention_plans WHERE practice_id = %s
        """,
        (practice_id,),
    )
    events_row = db.fetch_one(
        """
        SELECT count(*) FILTER (WHERE state = 'reviewed') AS reviewed,
               count(*) FILTER (WHERE state = 'pending') AS pending,
               count(*) FILTER (WHERE state = 'missed') AS missed,
               count(*) FILTER (WHERE kind = 'photo_checkin' AND state IN ('received','reviewed')) AS photos_in
          FROM retention_events WHERE practice_id = %s
        """,
        (practice_id,),
    )
    return {
        "plans_active": int(row["active"] or 0),
        "plans_lapsed": int(row["lapsed"] or 0),
        "plans_total": int(row["total"] or 0),
        "annual_recurring": float(row["annual_recurring"] or 0),
        "checkins_reviewed": int(events_row["reviewed"] or 0),
        "checkins_pending": int(events_row["pending"] or 0),
        "checkins_missed": int(events_row["missed"] or 0),
        "photos_received": int(events_row["photos_in"] or 0),
    }
