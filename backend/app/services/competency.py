"""New-Assistant mode: practice protocol on every card, competence as a number.

A close counts as independent only when the assignee closed it, with no
reassignment and no escalation. All four conditions are already recorded in
``card_events``; nothing here asks a manager to tick a box.
"""
from __future__ import annotations

from typing import Any

from .. import db
from ..errors import AppError, not_found

DEFINITION_VERSION = "competency-v1"
DEFAULT_INDEPENDENT_TARGET = 5


def protocols(practice_id: str) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT cp.*, ci.title, ci.slug, cv.version, cv.body, cv.state
          FROM card_protocols cp
          JOIN content_items ci ON ci.id = cp.content_id
          JOIN content_versions cv ON cv.id = cp.content_version_id
         WHERE cp.practice_id = %s
         ORDER BY cp.card_type
        """,
        (practice_id,),
    )
    out = []
    for r in rows:
        out.append({
            "id": str(r["id"]),
            "card_type": r["card_type"],
            "content_id": str(r["content_id"]),
            "content_version_id": str(r["content_version_id"]),
            "title": r["title"],
            "version": r["version"],
            "body": r["body"],
            "state": r["state"],
            "required_for_roles": list(r["required_for_roles"] or []),
            "active": r["active"],
        })
    return out


def protocol_for(practice_id: str, card_type: str) -> dict[str, Any] | None:
    for p in protocols(practice_id):
        if p["card_type"] == card_type and p["active"]:
            return p
    return None


def attach(practice_id: str, card_type: str, content_id: str,
           roles: list[str], actor: str | None) -> dict[str, Any]:
    version = db.fetch_one(
        """
        SELECT * FROM content_versions
         WHERE item_id = %s AND state = 'active'
         ORDER BY version DESC LIMIT 1
        """,
        (content_id,),
    )
    if not version:
        raise AppError("no_active_version", "That content item has no active version.", 422)
    row = db.insert(
        """
        INSERT INTO card_protocols
            (practice_id, card_type, content_id, content_version_id, required_for_roles, active)
        VALUES (%s,%s,%s,%s,%s,true)
        ON CONFLICT (practice_id, card_type) DO UPDATE
          SET content_id = EXCLUDED.content_id,
              content_version_id = EXCLUDED.content_version_id,
              required_for_roles = EXCLUDED.required_for_roles,
              active = true
        RETURNING *
        """,
        (practice_id, card_type, content_id, version["id"], roles or ["assistant"]),
    )
    db.execute(
        "INSERT INTO audit_entries (practice_id, actor_user_id, action, resource_type, resource_id, outcome, metadata) "
        "VALUES (%s,%s,'protocol.attached','card_protocol',%s,'allow',%s)",
        (practice_id, actor, str(row["id"]), '{"card_type": "%s"}' % card_type),
    )
    return {
        "id": str(row["id"]),
        "card_type": row["card_type"],
        "content_version_id": str(row["content_version_id"]),
    }


def recompute(practice_id: str) -> dict[str, Any]:
    """Rebuild competency counters from card history for every member."""
    rows = db.fetch_all(
        """
        SELECT c.card_type, c.owner_membership_id, c.owner_role,
               count(*) AS closes
          FROM cards c
         WHERE c.practice_id = %s AND c.state = 'closed'
           AND c.owner_membership_id IS NOT NULL
           AND c.result_code IS NOT NULL
           AND c.result_code <> 'escalated_to_doctor'
           AND NOT EXISTS (
                SELECT 1 FROM card_events ce
                 WHERE ce.card_id = c.id AND ce.action = 'reassign'
           )
           AND NOT EXISTS (
                SELECT 1 FROM card_events ce
                 WHERE ce.card_id = c.id AND ce.to_state = 'blocked'
           )
         GROUP BY c.card_type, c.owner_membership_id, c.owner_role
        """,
        (practice_id,),
    )
    reassigned = db.fetch_all(
        """
        SELECT c.card_type, c.owner_membership_id, count(*) AS n
          FROM cards c
         WHERE c.practice_id = %s AND c.owner_membership_id IS NOT NULL
           AND EXISTS (SELECT 1 FROM card_events ce
                        WHERE ce.card_id = c.id AND ce.action = 'reassign')
         GROUP BY c.card_type, c.owner_membership_id
        """,
        (practice_id,),
    )
    first_at = db.fetch_one(
        """
        SELECT min(c.closed_at) AS first_close
          FROM cards c
         WHERE c.practice_id = %s AND c.state = 'closed'
           AND c.owner_membership_id IS NOT NULL
        """,
        (practice_id,),
    )

    reassigned_map = {
        (r["card_type"], str(r["owner_membership_id"])): int(r["n"]) for r in reassigned
    }

    updated = 0
    for r in rows:
        membership = str(r["owner_membership_id"])
        key = (r["card_type"], membership)
        db.execute(
            """
            INSERT INTO competency_records
                (practice_id, membership_id, card_type, independent_closes,
                 reassigned_away, first_independent_at, definition_version)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (membership_id, card_type) DO UPDATE
              SET independent_closes = EXCLUDED.independent_closes,
                  reassigned_away = EXCLUDED.reassigned_away,
                  first_independent_at = COALESCE(competency_records.first_independent_at,
                                                  EXCLUDED.first_independent_at),
                  updated_at = now()
            """,
            (
                practice_id, membership, r["card_type"], int(r["closes"]),
                reassigned_map.get(key, 0), first_at["first_close"] if first_at else None,
                DEFINITION_VERSION,
            ),
        )
        updated += 1

    # Derive the training flag from competence instead of asking a manager.
    db.execute(
        """
        UPDATE practice_memberships pm
           SET training_complete = true
         WHERE pm.practice_id = %s
           AND NOT pm.training_complete
           AND EXISTS (
                SELECT 1 FROM competency_records cr
                 WHERE cr.membership_id = pm.id AND cr.independent_closes >= %s
           )
        """,
        (practice_id, DEFAULT_INDEPENDENT_TARGET),
    )
    return {"memberships_updated": updated}


def matrix(practice_id: str) -> dict[str, Any]:
    """Per-member progression, with time-to-independent in days."""
    rows = db.fetch_all(
        """
        SELECT cr.*, pm.title, pm.created_at AS member_since, pm.training_complete,
               u.full_name, u.email, pm.id AS membership_id
          FROM competency_records cr
          JOIN practice_memberships pm ON pm.id = cr.membership_id
          JOIN users u ON u.id = pm.user_id
         WHERE cr.practice_id = %s
         ORDER BY u.full_name, cr.card_type
        """,
        (practice_id,),
    )
    members: dict[str, dict[str, Any]] = {}
    for r in rows:
        mid = str(r["membership_id"])
        m = members.setdefault(mid, {
            "membership_id": mid,
            "full_name": r["full_name"],
            "email": r["email"],
            "title": r["title"],
            "training_complete": r["training_complete"],
            "member_since": r["member_since"].isoformat(),
            "card_types": [],
            "independent_total": 0,
        })
        days = None
        if r["first_independent_at"] and r["member_since"]:
            days = max(0, (r["first_independent_at"] - r["member_since"]).days)
        m["card_types"].append({
            "card_type": r["card_type"],
            "independent_closes": r["independent_closes"],
            "reassigned_away": r["reassigned_away"],
            "days_to_independent": days,
            "first_independent_at": r["first_independent_at"].isoformat() if r["first_independent_at"] else None,
        })
        m["independent_total"] += r["independent_closes"]

    out = sorted(members.values(), key=lambda m: m["full_name"])
    return {
        "members": out,
        "target": DEFAULT_INDEPENDENT_TARGET,
        "definition_version": DEFINITION_VERSION,
        "as_of": db.now().isoformat(),
    }
