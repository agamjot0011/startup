"""Verified Response badge: a recomputable public claim, earned not asserted.

The badge is derived from the hash-chained ledger, so a claim published to
families can always be traced to individual reports. Thin samples and broken
chains cannot earn it, and it lapses on its own when the practice stops
meeting the commitment.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .. import db, events
from ..errors import AppError, not_found

DEFINITION_VERSION = "response-badge-v1"


def commitment(practice_id: str) -> dict[str, Any]:
    row = db.fetch_one(
        "SELECT * FROM response_commitments WHERE practice_id = %s AND active = true LIMIT 1",
        (practice_id,),
    )
    if not row:
        row = db.insert(
            "INSERT INTO response_commitments (practice_id) VALUES (%s) RETURNING *",
            (practice_id,),
        )
    item = {k: (str(v) if k == "id" else v) for k, v in row.items()}
    item["threshold_pct"] = float(item["threshold_pct"])
    return item


def set_commitment(practice_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    current = commitment(practice_id)
    row = db.insert(
        """
        UPDATE response_commitments
           SET target_minutes = COALESCE(%s, target_minutes),
               threshold_pct  = COALESCE(%s, threshold_pct),
               min_sample     = COALESCE(%s, min_sample),
               window_days    = COALESCE(%s, window_days),
               tier           = COALESCE(%s, tier)
         WHERE id = %s RETURNING *
        """,
        (
            payload.get("target_minutes"), payload.get("threshold_pct"),
            payload.get("min_sample"), payload.get("window_days"),
            payload.get("tier"), current["id"],
        ),
    )
    item = {k: (str(v) if k == "id" else v) for k, v in row.items()}
    item["threshold_pct"] = float(item["threshold_pct"])
    return item


def evaluate(practice_id: str) -> dict[str, Any]:
    """Compute the current period from the ledger and decide earned or lapsed."""
    c = commitment(practice_id)
    window_days = int(c["window_days"])
    end = date.today()
    start = end - timedelta(days=window_days)

    rows = db.fetch_all(
        """
        SELECT id, created_at, triaged_at
          FROM problem_reports
         WHERE practice_id = %s AND created_at::date BETWEEN %s AND %s
        """,
        (practice_id, start, end),
    )
    denominator = len(rows)
    numerator = 0
    for r in rows:
        if not r["triaged_at"]:
            continue
        minutes = (r["triaged_at"] - r["created_at"]).total_seconds() / 60
        if minutes <= int(c["target_minutes"]):
            numerator += 1

    value = round((numerator / denominator) * 100, 2) if denominator else 0.0
    chain_ok = _chain_ok(practice_id)
    eligible = denominator >= int(c["min_sample"])
    earned = eligible and chain_ok and value >= float(c["threshold_pct"])

    if not eligible:
        status = "not_yet_eligible"
    elif not chain_ok:
        status = "chain_failed"
    else:
        status = "earned" if earned else "lapsed"

    return {
        "commitment": c,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "numerator": numerator,
        "denominator": denominator,
        "value": value,
        "chain_valid": chain_ok,
        "eligible": eligible,
        "state": "earned" if earned else "lapsed",
        "status": status,
        "definition_version": DEFINITION_VERSION,
        "headline": _headline(c, numerator, denominator, value, earned, eligible, chain_ok),
    }


def _headline(c: dict[str, Any], num: int, den: int, value: float,
              earned: bool, eligible: bool, chain_ok: bool) -> str:
    if not eligible:
        return f"Not yet eligible — {den} of {c['min_sample']} reports needed."
    if not chain_ok:
        return "Not published — the care ledger could not be verified."
    label = c["tier"].replace("_", " ")
    if earned:
        return f"{label.title()} — {num} of {den} reports answered in time ({value:.0f}%)."
    return f"Lapsed — {num} of {den} answered in time ({value:.0f}%), below {c['threshold_pct']:.0f}%."


def _chain_ok(practice_id: str) -> bool:
    """Verify the ledger chain across every patient in this practice."""
    rows = db.fetch_all(
        "SELECT DISTINCT patient_id FROM care_events WHERE practice_id = %s AND patient_id IS NOT NULL",
        (practice_id,),
    )
    for r in rows:
        if not events.chain_valid(practice_id, str(r["patient_id"])):
            return False
    return True


def publish(practice_id: str, actor: str | None = None) -> dict[str, Any]:
    """Persist the evaluation as an award or a lapse."""
    result = evaluate(practice_id)
    if result["status"] == "not_yet_eligible":
        raise AppError("not_eligible", result["headline"], 409)
    row = db.insert(
        """
        INSERT INTO badge_awards
            (practice_id, commitment_id, period_start, period_end, numerator,
             denominator, value, definition_version, state, public_since, revoked_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (practice_id, commitment_id, period_start, period_end) DO UPDATE
          SET numerator = EXCLUDED.numerator,
              denominator = EXCLUDED.denominator,
              value = EXCLUDED.value,
              state = EXCLUDED.state,
              public_since = CASE WHEN EXCLUDED.state = 'earned'
                                  THEN COALESCE(badge_awards.public_since, now()) ELSE NULL END,
              revoked_at = CASE WHEN EXCLUDED.state = 'lapsed' THEN now() ELSE NULL END,
              generated_at = now()
        RETURNING *
        """,
        (
            practice_id, result["commitment"]["id"], result["period_start"],
            result["period_end"], result["numerator"], result["denominator"],
            result["value"], DEFINITION_VERSION, result["state"],
            db.now() if result["state"] == "earned" else None,
            db.now() if result["state"] == "lapsed" else None,
        ),
    )
    return {
        "id": str(row["id"]),
        "state": row["state"],
        "numerator": row["numerator"],
        "denominator": row["denominator"],
        "value": float(row["value"]),
        "period_start": row["period_start"].isoformat(),
        "period_end": row["period_end"].isoformat(),
        "headline": result["headline"],
    }


def history(practice_id: str, limit: int = 12) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT * FROM badge_awards WHERE practice_id = %s
         ORDER BY period_end DESC LIMIT %s
        """,
        (practice_id, limit),
    )
    out = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "state": r["state"],
            "value": float(r["value"]),
            "numerator": r["numerator"],
            "denominator": r["denominator"],
            "period_start": r["period_start"].isoformat(),
            "period_end": r["period_end"].isoformat(),
            "public_since": r["public_since"].isoformat() if r["public_since"] else None,
            "revoked_at": r["revoked_at"].isoformat() if r["revoked_at"] else None,
        })
    return out


def public_badge(slug: str) -> dict[str, Any]:
    """Unauthenticated. Returns only the claim and its two counts."""
    practice = db.fetch_one(
        "SELECT id, name, slug FROM practices WHERE slug = %s", (slug,)
    )
    if not practice:
        raise not_found("practice")
    row = db.fetch_one(
        """
        SELECT * FROM badge_awards
         WHERE practice_id = %s AND state = 'earned' AND revoked_at IS NULL
         ORDER BY period_end DESC LIMIT 1
        """,
        (practice["id"],),
    )
    if not row:
        return {
            "practice": practice["name"], "slug": slug, "state": "none",
            "headline": "No verified response claim is published for this practice.",
        }
    c = commitment(str(practice["id"]))
    return {
        "practice": practice["name"],
        "slug": slug,
        "state": "earned",
        "tier": c["tier"],
        "numerator": row["numerator"],
        "denominator": row["denominator"],
        "value": float(row["value"]),
        "period_start": row["period_start"].isoformat(),
        "period_end": row["period_end"].isoformat(),
        "headline": (
            f"{c['tier'].replace('_', ' ').title()} — "
            f"{row['numerator']} of {row['denominator']} reports answered in time"
        ),
    }
