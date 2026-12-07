"""Visit-light scheduling: derive the next visit's type and length from facts.

The classifier is a rule table, never a model. First matching rule by priority
wins and stamps its ``rule_id`` on the recommendation, so the same facts always
produce the same visit. Recommendations never write to ``appointments``.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .. import db
from ..errors import AppError, not_found

AFTERSCHOOL_START_HOUR = 15
AFTERSCHOOL_END_HOUR = 17


def rules(practice_id: str, *, only_active: bool = True) -> list[dict[str, Any]]:
    clause = "AND active = true" if only_active else ""
    rows = db.fetch_all(
        f"""
        SELECT * FROM visit_type_rules
         WHERE practice_id = %s {clause}
         ORDER BY priority ASC, visit_type ASC
        """,
        (practice_id,),
    )
    out = []
    for r in rows:
        item = {k: (str(v) if k == "id" else v) for k, v in r.items()}
        item["rule_set_id"] = str(item["rule_set_id"]) if item["rule_set_id"] else None
        item["trigger_facts"] = db.as_json(item["trigger_facts"]) or {}
        out.append(item)
    return out


def update_rule(practice_id: str, visit_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("preferred_window") not in (None, "morning", "afternoon", "either"):
        raise AppError("bad_window", "preferred_window must be morning, afternoon or either.", 422)
    row = db.insert(
        """
        INSERT INTO visit_type_rules
            (practice_id, visit_type, label, duration_minutes, preferred_window, trigger_facts, priority)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING
        RETURNING *
        """,
        (
            practice_id, visit_type,
            payload.get("label") or visit_type.replace("_", " ").title(),
            int(payload.get("duration_minutes", 30)),
            payload.get("preferred_window", "either"),
            __import__("json").dumps(payload.get("trigger_facts", {})),
            int(payload.get("priority", 100)),
        ),
    )
    if not row:
        row = db.fetch_one(
            """
            UPDATE visit_type_rules
               SET label = COALESCE(%s, label),
                   duration_minutes = COALESCE(%s, duration_minutes),
                   preferred_window = COALESCE(%s, preferred_window),
                   trigger_facts = COALESCE(%s, trigger_facts),
                   priority = COALESCE(%s, priority)
             WHERE practice_id = %s AND visit_type = %s
             RETURNING *
            """,
            (
                payload.get("label"), payload.get("duration_minutes"),
                payload.get("preferred_window"),
                __import__("json").dumps(payload["trigger_facts"]) if "trigger_facts" in payload else None,
                payload.get("priority"), practice_id, visit_type,
            ),
        )
    if not row:
        raise not_found("visit rule")
    item = {k: (str(v) if k == "id" else v) for k, v in row.items()}
    item["trigger_facts"] = db.as_json(item["trigger_facts"]) or {}
    return item


def _facts(practice_id: str, patient_id: str) -> dict[str, Any]:
    """Facts a rule can test — all from stored data, none inferred."""
    patient = db.fetch_one("SELECT * FROM patients WHERE id = %s", (patient_id,))
    if not patient:
        raise not_found("patient")
    check_in = db.fetch_one(
        "SELECT * FROM check_ins WHERE patient_id = %s ORDER BY submitted_at DESC LIMIT 1",
        (patient_id,),
    )
    payload = db.as_json(check_in["payload"]) if check_in else {}
    broken = bool(payload.get("broken_appliance") or payload.get("repair_needed"))
    adjustment_due = bool(payload.get("adjustment_due") or payload.get("wire_change_due"))
    finish = patient.get("expected_finish")
    days_to_finish = (finish - date.today()).days if finish else None
    return {
        "broken": broken,
        "adjustment_due": adjustment_due,
        "days_to_finish": days_to_finish,
        "check_in_id": str(check_in["id"]) if check_in else None,
        "has_check_in": bool(check_in),
    }


def _matches(rule: dict[str, Any], facts: dict[str, Any]) -> bool:
    trigger = rule.get("trigger_facts") or {}
    if trigger.get("require_broken") and not facts["broken"]:
        return False
    if trigger.get("require_adjustment_due") and not facts["adjustment_due"]:
        return False
    if "require_finish_within_days" in trigger:
        window = trigger["require_finish_within_days"]
        # Only a finish date close to now is a debond concern. A finish that
        # passed months ago means the plan already moved on; do not keep
        # proposing a debond review for it.
        if facts["days_to_finish"] is None:
            return False
        if facts["days_to_finish"] > window or facts["days_to_finish"] < -14:
            return False
    return True


def recommend(practice_id: str, patient_id: str, *, actor: str | None = None) -> dict[str, Any]:
    facts = _facts(practice_id, patient_id)
    chosen = None
    for rule in rules(practice_id):
        if _matches(rule, facts):
            chosen = rule
            break
    if not chosen:
        raise AppError("no_rule", "No visit-type rule matched this check-in.", 422)

    row = db.insert(
        """
        INSERT INTO visit_recommendations
            (practice_id, patient_id, source_check_in, rule_id, visit_type,
             duration_minutes, preferred_window)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (
            practice_id, patient_id, facts["check_in_id"], chosen["id"],
            chosen["visit_type"], chosen["duration_minutes"], chosen["preferred_window"],
        ),
    )
    # Supersede older open proposals for this patient.
    db.execute(
        """
        UPDATE visit_recommendations SET state = 'superseded'
         WHERE practice_id = %s AND patient_id = %s AND id <> %s AND state = 'proposed'
        """,
        (practice_id, patient_id, row["id"]),
    )
    return {
        "id": str(row["id"]),
        "patient_id": str(row["patient_id"]),
        "visit_type": row["visit_type"],
        "duration_minutes": row["duration_minutes"],
        "preferred_window": row["preferred_window"],
        "state": row["state"],
        "rule_id": str(chosen["id"]),
        "rule_label": chosen["label"],
        "facts": facts,
        "created_at": row["created_at"].isoformat(),
    }


def list_recommendations(practice_id: str, limit: int = 50) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT vr.*, p.first_name, p.last_name, p.external_ref, p.next_visit_at,
               r.label AS rule_label
          FROM visit_recommendations vr
          JOIN patients p ON p.id = vr.patient_id
          JOIN visit_type_rules r ON r.id = vr.rule_id
         WHERE vr.practice_id = %s
         ORDER BY vr.created_at DESC LIMIT %s
        """,
        (practice_id, limit),
    )
    out = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "patient_id": str(r["patient_id"]),
            "patient": {
                "id": str(r["patient_id"]),
                "display_name": f"{r['first_name']} {r['last_name']}",
                "external_ref": r["external_ref"],
                "next_visit_at": r["next_visit_at"].isoformat() if r["next_visit_at"] else None,
            },
            "visit_type": r["visit_type"],
            "rule_label": r["rule_label"],
            "duration_minutes": r["duration_minutes"],
            "preferred_window": r["preferred_window"],
            "state": r["state"],
            "created_at": r["created_at"].isoformat(),
        })
    return out


def accept(practice_id: str, recommendation_id: str) -> dict[str, Any]:
    row = db.fetch_one(
        "SELECT * FROM visit_recommendations WHERE id = %s AND practice_id = %s",
        (recommendation_id, practice_id),
    )
    if not row:
        raise not_found("recommendation")
    db.execute(
        "UPDATE visit_recommendations SET state = 'accepted' WHERE id = %s", (recommendation_id,)
    )
    return {"id": recommendation_id, "state": "accepted"}


def utilisation(practice_id: str, days: int = 30) -> dict[str, Any]:
    """After-school chair minutes consumed by short visits.

    This is the only honest measure: it reads ``appointments``, not the
    recommendations the system produced.
    """
    tz_row = db.fetch_one("SELECT timezone FROM practices WHERE id = %s", (practice_id,))
    tz = ZoneInfo((tz_row or {}).get("timezone") or "UTC")
    rows = db.fetch_all(
        """
        SELECT starts_at, ends_at, kind, chair
          FROM appointments
         WHERE practice_id = %s AND status IN ('complete','checked_in','in_chair','scheduled')
           AND starts_at >= now() - (%s || ' days')::interval
        """,
        (practice_id, str(days)),
    )
    afternoon_total = 0
    afternoon_short = 0
    total = 0
    short_total = 0
    for r in rows:
        start_local = r["starts_at"].astimezone(tz)
        minutes = max(0, int((r["ends_at"] - r["starts_at"]).total_seconds() // 60))
        total += minutes
        if minutes <= 30:
            short_total += minutes
        if AFTERSCHOOL_START_HOUR <= start_local.hour < AFTERSCHOOL_END_HOUR:
            afternoon_total += minutes
            if minutes <= 30:
                afternoon_short += minutes
    share = round((afternoon_short / afternoon_total) * 100, 1) if afternoon_total else 0.0
    return {
        "window_days": days,
        "afternoon_minutes": afternoon_total,
        "afternoon_short_minutes": afternoon_short,
        "afternoon_short_share": share,
        "all_minutes": total,
        "short_share": round((short_total / total) * 100, 1) if total else 0.0,
        "window_hours": f"{AFTERSCHOOL_START_HOUR:02d}:00–{AFTERSCHOOL_END_HOUR:02d}:00",
    }
