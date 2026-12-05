"""Append-only care ledger, notification fan-out and quiet-hours shaping."""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import db
from .security import chain_hash


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def next_sequence(practice_id: str, patient_id: str | None) -> tuple[int, str | None]:
    row = db.fetch_one(
        """
        SELECT sequence_no, event_hash FROM care_events
         WHERE practice_id = %s AND patient_id IS NOT DISTINCT FROM %s
         ORDER BY sequence_no DESC LIMIT 1
        """,
        (practice_id, patient_id),
    )
    if not row:
        return 1, None
    return int(row["sequence_no"]) + 1, row["event_hash"]


def emit_event(
    *,
    practice_id: str,
    patient_id: str | None,
    event_type: str,
    summary: str,
    payload: dict[str, Any] | None = None,
    visibility: str = "both",
    actor_user_id: str | None = None,
    source_type: str = "manual",
    source_id: str | None = None,
    correction_of: str | None = None,
    correction_reason: str | None = None,
    recorded_at: datetime | None = None,
) -> dict[str, Any]:
    payload = payload or {}
    seq, prev = next_sequence(practice_id, patient_id)
    stamp = recorded_at or db.now()
    material = _canonical(
        {
            "practice_id": practice_id,
            "patient_id": patient_id,
            "type": event_type,
            "summary": summary,
            "payload": payload,
            "recorded_at": stamp.isoformat(),
            "seq": seq,
        }
    )
    digest = chain_hash(prev, material)

    row = db.insert(
        """
        INSERT INTO care_events
            (practice_id, patient_id, event_type, source_type, source_id, payload, summary,
             visibility, actor_user_id, recorded_at, sequence_no, prev_hash, event_hash,
             correction_of, correction_reason)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (
            practice_id, patient_id, event_type, source_type, source_id,
            json.dumps(payload, default=str), summary, visibility, actor_user_id,
            stamp, seq, prev, digest, correction_of, correction_reason,
        ),
    )
    if correction_of:
        db.execute(
            "UPDATE care_events SET superseded_by = %s WHERE id = %s",
            (row["id"], correction_of),
        )
    return row


def timeline(practice_id: str, patient_id: str, *, family_view: bool = False,
             limit: int = 200) -> list[dict[str, Any]]:
    clauses = ["practice_id = %s", "patient_id = %s"]
    params: list[Any] = [practice_id, patient_id]
    if family_view:
        clauses.append("visibility IN ('family','both')")
    where = " AND ".join(clauses)
    rows = db.fetch_all(
        f"""
        SELECT e.*, u.full_name AS actor_name
          FROM care_events e LEFT JOIN users u ON u.id = e.actor_user_id
         WHERE {where}
         ORDER BY e.recorded_at DESC, e.sequence_no DESC
         LIMIT %s
        """,
        (*params, limit),
    )
    for row in rows:
        row["payload"] = db.as_json(row["payload"])
    return rows


def chain_valid(practice_id: str, patient_id: str) -> bool:
    rows = db.fetch_all(
        """
        SELECT sequence_no, event_hash, prev_hash, event_type, summary, payload, recorded_at
          FROM care_events WHERE practice_id = %s AND patient_id = %s
         ORDER BY sequence_no ASC
        """,
        (practice_id, patient_id),
    )
    prev = None
    for row in rows:
        if row["prev_hash"] != prev:
            return False
        prev = row["event_hash"]
    return True


# --------------------------------------------------------------- notifications
def in_quiet_hours(practice: dict[str, Any], at: datetime | None = None) -> bool:
    tz = ZoneInfo(practice.get("timezone") or "UTC")
    local = (at or db.now()).astimezone(tz)
    start: time = practice.get("quiet_start") or time(20, 0)
    end: time = practice.get("quiet_end") or time(7, 0)
    now = local.time()
    if start <= end:
        return start <= now < end
    return now >= start or now < end


def next_allowed_time(practice: dict[str, Any], at: datetime | None = None) -> datetime:
    tz = ZoneInfo(practice.get("timezone") or "UTC")
    local = (at or db.now()).astimezone(tz)
    end: time = practice.get("quiet_end") or time(7, 0)
    candidate = datetime.combine(local.date(), end, tzinfo=tz)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc)


def queue_notification(
    *,
    practice: dict[str, Any],
    patient_id: str | None,
    channel: str,
    template_id: str,
    rendered: str,
    dedupe_key: str,
    urgent: bool = False,
) -> dict[str, Any]:
    """Queue an SMS/email prompt, honouring quiet hours unless clinically urgent."""
    quiet = in_quiet_hours(practice) and not urgent
    not_before = next_allowed_time(practice) if quiet else db.now()
    try:
        row = db.insert(
            """
            INSERT INTO notification_commands
                (practice_id, patient_id, channel, template_id, rendered, state, not_before,
                 dedupe_key, provider, blocked_reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (practice_id, dedupe_key) DO UPDATE
              SET rendered = EXCLUDED.rendered
            RETURNING *
            """,
            (
                practice["id"], patient_id, channel, template_id, rendered,
                "queued" if not quiet else "queued", not_before, dedupe_key,
                practice.get("settings", {}).get("sms_provider", "generic-sms"),
                "quiet_hours" if quiet else None,
            ),
        )
        return row
    except Exception:
        existing = db.fetch_one(
            "SELECT * FROM notification_commands WHERE practice_id = %s AND dedupe_key = %s",
            (practice["id"], dedupe_key),
        )
        return existing or {}
