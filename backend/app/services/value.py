"""Dollar Dashboard — turns closed and missed loops into chair minutes and money.

Every figure is derived from the ledger and the appointment table; nothing is
stored as a running counter. A report snapshots its own arithmetic so a
finalised period can always be re-derived and defended.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from .. import db

DEFINITION_VERSION = "value-report-v1"

# Response targets used to decide whether a report was closed in time.
SLA_MINUTES = {"urgent": 60, "soon": 240, "routine": 1440, None: 1440}


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


def economics(practice_id: str, on: date | None = None) -> dict[str, Any]:
    """Current assumption set, creating a default one if the practice has none."""
    row = db.fetch_one(
        """
        SELECT * FROM practice_economics
         WHERE practice_id = %s AND effective_from <= COALESCE(%s, current_date)
         ORDER BY effective_from DESC LIMIT 1
        """,
        (practice_id, on),
    )
    if row:
        return row
    return db.insert(
        """
        INSERT INTO practice_economics (practice_id, effective_from)
        VALUES (%s, date '2026-01-01')
        ON CONFLICT (practice_id, effective_from) DO UPDATE
          SET chair_minute_value = practice_economics.chair_minute_value
        RETURNING *
        """,
        (practice_id,),
    )


def set_economics(practice_id: str, payload: dict[str, Any], actor: str | None) -> dict[str, Any]:
    """Write a new versioned assumption set effective from a date."""
    effective = _as_date(payload.get("effective_from") or date.today())
    row = db.insert(
        """
        INSERT INTO practice_economics
            (practice_id, effective_from, chair_minute_cost, chair_minute_value,
             no_show_minutes, emergency_minutes, refinement_minutes, currency, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (practice_id, effective_from) DO UPDATE
          SET chair_minute_cost  = EXCLUDED.chair_minute_cost,
              chair_minute_value = EXCLUDED.chair_minute_value,
              no_show_minutes    = EXCLUDED.no_show_minutes,
              emergency_minutes  = EXCLUDED.emergency_minutes,
              refinement_minutes = EXCLUDED.refinement_minutes,
              currency           = EXCLUDED.currency,
              created_by         = EXCLUDED.created_by
        RETURNING *
        """,
        (
            practice_id, effective, payload.get("chair_minute_cost", 3.50),
            payload.get("chair_minute_value", 9.00), payload.get("no_show_minutes", 60),
            payload.get("emergency_minutes", 45), payload.get("refinement_minutes", 40),
            payload.get("currency", "USD"), actor,
        ),
    )
    return row


def _row(r: dict[str, Any]) -> dict[str, Any]:
    """Serialise an economics row for JSON."""
    out = {k: (str(v) if k == "id" else v) for k, v in r.items()}
    for key in ("chair_minute_cost", "chair_minute_value"):
        out[key] = float(out[key])
    out["effective_from"] = out["effective_from"].isoformat()
    out["created_at"] = out["created_at"].isoformat() if out["created_at"] else None
    return out


def compute(practice_id: str, start: date, end: date) -> dict[str, Any]:
    """Live (preliminary) computation for a period."""
    eco = economics(practice_id, end)
    cost = float(eco["chair_minute_cost"])
    value = float(eco["chair_minute_value"])
    no_show = int(eco["no_show_minutes"])
    emergency = int(eco["emergency_minutes"])
    refinement = int(eco["refinement_minutes"])

    line_items: list[dict[str, Any]] = []

    # --- 1. emergencies triaged inside their response target -----------------
    reports = db.fetch_all(
        """
        SELECT id, title, urgency, created_at, triaged_at
          FROM problem_reports
         WHERE practice_id = %s AND triaged_at IS NOT NULL
           AND triaged_at::date BETWEEN %s AND %s
        """,
        (practice_id, start, end),
    )
    emergency_ids = []
    for r in reports:
        target = SLA_MINUTES.get(r["urgency"], 1440)
        elapsed = (r["triaged_at"] - r["created_at"]).total_seconds() / 60
        if elapsed <= target:
            emergency_ids.append(str(r["id"]))
    if emergency_ids:
        line_items.append({
            "key": "recovered_emergencies",
            "label": "Emergencies answered inside target",
            "count": len(emergency_ids),
            "minutes_each": emergency,
            "minutes": len(emergency_ids) * emergency,
            "event_ids": emergency_ids,
        })

    # --- 2. no-shows prevented by a reminder that actually went out ----------
    appts = db.fetch_all(
        """
        SELECT a.id
          FROM appointments a
         WHERE a.practice_id = %s AND a.starts_at::date BETWEEN %s AND %s
           AND a.status IN ('complete','checked_in','in_chair')
           AND EXISTS (
                SELECT 1 FROM notification_commands nc
                 WHERE nc.practice_id = a.practice_id
                   AND nc.patient_id = a.patient_id
                   AND nc.created_at < a.starts_at
           )
        """,
        (practice_id, start, end),
    )
    if appts:
        ids = [str(a["id"]) for a in appts]
        line_items.append({
            "key": "prevented_no_shows",
            "label": "Attended visits with a reminder loop closed",
            "count": len(ids),
            "minutes_each": no_show,
            "minutes": len(ids) * no_show,
            "event_ids": ids,
        })

    # --- 3. refinement reviews closed before their deadline ------------------
    cards = db.fetch_all(
        """
        SELECT id, title, due_at, closed_at
          FROM cards
         WHERE practice_id = %s AND card_type = 'clinical_review'
           AND state = 'closed' AND due_at IS NOT NULL AND closed_at IS NOT NULL
           AND closed_at::date BETWEEN %s AND %s AND closed_at <= due_at
        """,
        (practice_id, start, end),
    )
    if cards:
        ids = [str(c["id"]) for c in cards]
        line_items.append({
            "key": "recovered_refinements",
            "label": "Review loops closed on time",
            "count": len(ids),
            "minutes_each": refinement,
            "minutes": len(ids) * refinement,
            "event_ids": ids,
        })

    recovered_minutes = sum(item["minutes"] for item in line_items)

    # --- 4. exposure still open at period end --------------------------------
    open_cards = db.fetch_all(
        """
        SELECT id, title, due_at
          FROM cards
         WHERE practice_id = %s AND state NOT IN ('closed','cancelled')
           AND due_at IS NOT NULL AND due_at < %s AND due_at >= %s
        """,
        (practice_id, end + timedelta(days=1), start),
    )
    at_risk_minutes = len(open_cards) * refinement
    if open_cards:
        line_items.append({
            "key": "value_at_risk",
            "label": "Loops still open past their deadline",
            "count": len(open_cards),
            "minutes_each": refinement,
            "minutes": at_risk_minutes,
            "event_ids": [str(c["id"]) for c in open_cards],
            "exposure": True,
        })

    return {
        "practice_id": practice_id,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "economics_id": str(eco["id"]),
        "chair_minutes_recovered": recovered_minutes,
        "chair_minutes_lost": at_risk_minutes,
        "value_recovered": round(recovered_minutes * value, 2),
        "value_at_risk": round(at_risk_minutes * value, 2),
        "chair_cost_of_lost": round(at_risk_minutes * cost, 2),
        "line_items": line_items,
        "definition_version": DEFINITION_VERSION,
        "currency": eco["currency"],
        "state": "preliminary",
    }


def finalise(practice_id: str, start: date, end: date) -> dict[str, Any]:
    """Snapshot a period. Re-finalising replaces the snapshot for that period."""
    result = compute(practice_id, start, end)
    row = db.insert(
        """
        INSERT INTO value_reports
            (practice_id, period_start, period_end, economics_id, chair_minutes_recovered,
             chair_minutes_lost, value_recovered, value_at_risk, line_items, definition_version)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (practice_id, period_start, period_end) DO UPDATE
          SET economics_id = EXCLUDED.economics_id,
              chair_minutes_recovered = EXCLUDED.chair_minutes_recovered,
              chair_minutes_lost = EXCLUDED.chair_minutes_lost,
              value_recovered = EXCLUDED.value_recovered,
              value_at_risk = EXCLUDED.value_at_risk,
              line_items = EXCLUDED.line_items,
              definition_version = EXCLUDED.definition_version,
              generated_at = now()
        RETURNING *
        """,
        (
            practice_id, start, end, result["economics_id"],
            result["chair_minutes_recovered"], result["chair_minutes_lost"],
            result["value_recovered"], result["value_at_risk"],
            db_json(result["line_items"]), DEFINITION_VERSION,
        ),
    )
    out = {k: (str(v) if k == "id" else v) for k, v in row.items()}
    out["period_start"] = out["period_start"].isoformat()
    out["period_end"] = out["period_end"].isoformat()
    out["line_items"] = db.as_json(out["line_items"]) or []
    out["value_recovered"] = float(out["value_recovered"])
    out["value_at_risk"] = float(out["value_at_risk"])
    out["generated_at"] = out["generated_at"].isoformat()
    out["state"] = "finalised"
    return out


def history(practice_id: str, limit: int = 24) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT * FROM value_reports WHERE practice_id = %s
         ORDER BY period_end DESC LIMIT %s
        """,
        (practice_id, limit),
    )
    out = []
    for r in rows:
        item = {k: (str(v) if k == "id" else v) for k, v in r.items()}
        item["period_start"] = item["period_start"].isoformat()
        item["period_end"] = item["period_end"].isoformat()
        item["value_recovered"] = float(item["value_recovered"])
        item["value_at_risk"] = float(item["value_at_risk"])
        item["line_items"] = db.as_json(item["line_items"]) or []
        item["generated_at"] = item["generated_at"].isoformat()
        out.append(item)
    return out


def summarise(report: dict[str, Any]) -> str:
    """One sentence an owner can read aloud."""
    hours = report["chair_minutes_recovered"] / 60
    return (
        f"Care Circle recovered {hours:,.1f} chair hours "
        f"and ${report['value_recovered']:,.0f} of treatment value between "
        f"{report['period_start']} and {report['period_end']}."
    )


def db_json(value: Any) -> str:
    import json

    return json.dumps(value, default=str)
