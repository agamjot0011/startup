"""Operational projections: loop metrics, alert budget, family digest."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .. import db


def loop_report(practice_id: str) -> dict[str, Any]:
    rows = db.fetch_all(
        """
        SELECT c.id, c.state, c.priority, c.owner_role, c.card_type, c.title, c.due_at,
               c.created_at, c.closed_at, c.patient_id,
               p.first_name, p.last_name,
               (SELECT min(created_at) FROM card_events ce
                 WHERE ce.card_id = c.id AND ce.action = 'acknowledge') AS acked_at
          FROM cards c LEFT JOIN patients p ON p.id = c.patient_id
         WHERE c.practice_id = %s
        """,
        (practice_id,),
    )
    now = db.now()
    open_cards = [r for r in rows if r["state"] not in {"closed", "cancelled"}]
    overdue = [r for r in open_cards if r["due_at"] and r["due_at"] < now]
    urgent = [r for r in open_cards if r["priority"] == "urgent"]
    closed = [r for r in rows if r["state"] == "closed"]
    closed_recent = [r for r in closed if r["closed_at"] and r["closed_at"] > now - timedelta(days=7)]

    ack_deltas = [
        (r["acked_at"] - r["created_at"]).total_seconds() / 60
        for r in rows if r["acked_at"] and r["created_at"]
    ]
    close_deltas = [
        (r["closed_at"] - r["created_at"]).total_seconds() / 3600
        for r in closed if r["closed_at"] and r["created_at"]
    ]

    by_state: dict[str, int] = {}
    by_role: dict[str, int] = {}
    for r in open_cards:
        by_state[r["state"]] = by_state.get(r["state"], 0) + 1
        by_role[r["owner_role"] or "unassigned"] = by_role.get(r["owner_role"] or "unassigned", 0) + 1

    def median(values: list[float]) -> float | None:
        if not values:
            return None
        values = sorted(values)
        mid = len(values) // 2
        if len(values) % 2:
            return round(values[mid], 1)
        return round((values[mid - 1] + values[mid]) / 2, 1)

    return {
        "open": len(open_cards),
        "overdue": len(overdue),
        "urgent": len(urgent),
        "closed_7d": len(closed_recent),
        "by_state": by_state,
        "by_role": by_role,
        "median_ack_minutes": median(ack_deltas),
        "median_close_hours": median(close_deltas),
        "oldest_open": (
            min(open_cards, key=lambda r: r["created_at"])["created_at"].isoformat()
            if open_cards else None
        ),
        "cards": [
            {
                "id": str(r["id"]),
                "title": r["title"],
                "state": r["state"],
                "priority": r["priority"],
                "owner_role": r["owner_role"],
                "card_type": r["card_type"],
                "due_at": r["due_at"].isoformat() if r["due_at"] else None,
                "patient": f"{r['first_name'] or ''} {r['last_name'] or ''}".strip() or None,
                "age_hours": round((now - r["created_at"]).total_seconds() / 3600, 1),
                "is_overdue": bool(r["due_at"] and r["due_at"] < now),
            }
            for r in sorted(open_cards, key=lambda r: (r["due_at"] or now))[:50]
        ],
    }


def alert_budget(practice_id: str) -> dict[str, Any]:
    rows = db.fetch_all(
        """
        SELECT channel, state, blocked_reason, created_at, not_before, template_id
          FROM notification_commands
         WHERE practice_id = %s AND created_at > now() - interval '7 days'
        """,
        (practice_id,),
    )
    suppressed = [r for r in rows if r["blocked_reason"] == "quiet_hours"]
    by_channel: dict[str, int] = {}
    by_template: dict[str, int] = {}
    for r in rows:
        by_channel[r["channel"]] = by_channel.get(r["channel"], 0) + 1
        by_template[r["template_id"]] = by_template.get(r["template_id"], 0) + 1

    last_24h = [r for r in rows if r["created_at"] > db.now() - timedelta(hours=24)]
    budget = 120
    return {
        "window_days": 7,
        "total": len(rows),
        "last_24h": len(last_24h),
        "budget_24h": budget,
        "budget_used_pct": round(min(100, len(last_24h) / budget * 100), 1),
        "suppressed_quiet_hours": len(suppressed),
        "by_channel": by_channel,
        "by_template": by_template,
        "queued": [r for r in rows if r["state"] == "queued"][:10],
    }


def huddle(practice_id: str, local_date: str | None = None) -> dict[str, Any]:
    practice = db.fetch_one("SELECT * FROM practices WHERE id = %s", (practice_id,))
    tz = practice["timezone"] if practice else "UTC"
    day = local_date or db.fetch_value("SELECT (now() AT TIME ZONE %s)::date::text", (tz,))

    appts = db.fetch_all(
        """
        SELECT a.*, p.first_name, p.last_name, p.appliance, p.external_ref
          FROM appointments a JOIN patients p ON p.id = a.patient_id
         WHERE a.practice_id = %s
           AND (a.starts_at AT TIME ZONE %s)::date = %s::date
         ORDER BY a.starts_at
        """,
        (practice_id, tz, day),
    )
    reports = db.fetch_all(
        """
        SELECT r.id, r.title, r.category, r.status, r.urgency, r.created_at,
               p.first_name, p.last_name
          FROM problem_reports r JOIN patients p ON p.id = r.patient_id
         WHERE r.practice_id = %s AND r.status IN ('new','triaged','actioned')
         ORDER BY r.created_at DESC LIMIT 20
        """,
        (practice_id,),
    )
    open_promises = db.fetch_all(
        """
        SELECT pr.*, p.first_name, p.last_name
          FROM promises pr JOIN patients p ON p.id = pr.patient_id
         WHERE pr.practice_id = %s AND pr.state IN ('open','escalated','missed')
         ORDER BY pr.due_at LIMIT 20
        """,
        (practice_id,),
    )
    cards = loop_report(practice_id)
    return {
        "date": day,
        "timezone": tz,
        "appointments": [
            {
                "id": str(a["id"]),
                "starts_at": a["starts_at"].isoformat(),
                "chair": a["chair"],
                "kind": a["kind"],
                "status": a["status"],
                "patient": f"{a['first_name']} {a['last_name']}",
                "patient_id": str(a["patient_id"]),
                "appliance": a["appliance"],
                "external_ref": a["external_ref"],
            }
            for a in appts
        ],
        "reports": [
            {
                "id": str(r["id"]),
                "title": r["title"],
                "category": r["category"],
                "status": r["status"],
                "created_at": r["created_at"].isoformat(),
                "patient": f"{r['first_name']} {r['last_name']}",
            }
            for r in reports
        ],
        "promises": [
            {
                "id": str(pr["id"]),
                "text": pr["text"],
                "state": pr["state"],
                "due_at": pr["due_at"].isoformat(),
                "patient": f"{pr['first_name']} {pr['last_name']}",
                "owner_membership_id": str(pr["owner_membership_id"]) if pr["owner_membership_id"] else None,
            }
            for pr in open_promises
        ],
        "cards": cards,
    }


def family_digest(practice_id: str, patient_id: str) -> dict[str, Any]:
    since = db.now() - timedelta(days=7)
    events = db.fetch_all(
        """
        SELECT summary, event_type, recorded_at FROM care_events
         WHERE practice_id = %s AND patient_id = %s AND recorded_at >= %s
           AND visibility IN ('family','both')
         ORDER BY recorded_at DESC LIMIT 40
        """,
        (practice_id, patient_id, since),
    )
    next_appt = db.fetch_one(
        """
        SELECT starts_at, chair, kind FROM appointments
         WHERE practice_id = %s AND patient_id = %s AND starts_at > now()
           AND status IN ('scheduled','checked_in')
         ORDER BY starts_at LIMIT 1
        """,
        (practice_id, patient_id),
    )
    open_tasks = db.fetch_all(
        "SELECT id, title, due_at FROM patient_tasks WHERE practice_id = %s AND patient_id = %s AND state = 'open'",
        (practice_id, patient_id),
    )
    return {
        "window_days": 7,
        "published_at": db.now().isoformat(),
        "next_visit": next_appt["starts_at"].isoformat() if next_appt else None,
        "tasks": [
            {"id": str(t["id"]), "title": t["title"], "due_at": t["due_at"].isoformat() if t["due_at"] else None}
            for t in open_tasks
        ],
        "highlights": [
            {"summary": e["summary"], "type": e["event_type"], "at": e["recorded_at"].isoformat()}
            for e in events
        ],
    }


def record_metric_snapshot(practice_id: str) -> dict[str, Any]:
    report = loop_report(practice_id)
    metrics = [
        ("loop_open", report["open"], 1),
        ("loop_overdue", report["overdue"], 1),
        ("loop_closed_7d", report["closed_7d"], 1),
        ("loop_median_ack_minutes", int(report["median_ack_minutes"] or 0), 1),
    ]
    for metric_id, value, denom in metrics:
        db.execute(
            """
            INSERT INTO metric_facts (practice_id, metric_id, numerator, denominator, value)
            VALUES (%s,%s,%s,%s,%s)
            """,
            (practice_id, metric_id, value, denom, value),
        )
    return {"recorded": len(metrics), **report}
