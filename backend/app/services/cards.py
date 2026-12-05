"""Ten-part card contract and card/loop state machine."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import db
from ..errors import AppError, conflict, forbidden, not_found

CARD_TYPES: dict[str, dict[str, Any]] = {
    "clinical_review": {
        "label": "Clinical review",
        "owner_role": "orthodontist",
        "results": ["assessed_no_change", "plan_changed", "visit_added", "escalated_to_doctor"],
        "requires_signoff": False,
    },
    "patient_outreach": {
        "label": "Patient outreach",
        "owner_role": "front_desk",
        "results": ["reached_patient", "left_message", "unable_to_reach", "resolved_by_message"],
        "requires_signoff": False,
    },
    "chair_prep": {
        "label": "Chair preparation",
        "owner_role": "assistant",
        "results": ["prepared", "materials_missing", "patient_not_ready"],
        "requires_signoff": False,
    },
    "booking": {
        "label": "Booking follow-up",
        "owner_role": "front_desk",
        "results": ["booked", "declined", "no_response"],
        "requires_signoff": False,
    },
    "promise_followup": {
        "label": "Promise follow-up",
        "owner_role": "front_desk",
        "results": ["kept", "missed", "renegotiated"],
        "requires_signoff": False,
    },
    "brief_signoff": {
        "label": "Visit brief sign-off",
        "owner_role": "orthodontist",
        "results": ["signed", "returned_for_correction"],
        "requires_signoff": True,
    },
    "import_error": {
        "label": "Import reconciliation",
        "owner_role": "front_desk",
        "results": ["corrected", "rejected"],
        "requires_signoff": False,
    },
}

TRANSITIONS: dict[str, set[str]] = {
    "available": {"acknowledged", "cancelled"},
    "acknowledged": {"in_progress", "cancelled"},
    "in_progress": {"blocked", "awaiting_signoff", "closed", "cancelled"},
    "blocked": {"in_progress", "cancelled"},
    "awaiting_signoff": {"closed", "in_progress"},
    "closed": set(),
    "cancelled": set(),
}

ACTION_TARGET = {
    "acknowledge": ("available", "acknowledged"),
    "start": ("acknowledged", "in_progress"),
    "unblock": ("blocked", "in_progress"),
    "block": ("in_progress", "blocked"),
    "submit_result": ("in_progress", "awaiting_signoff"),
    "close": (None, "closed"),
    "cancel": (None, "cancelled"),
    "reschedule": (None, None),
}

TERMINAL = {"closed", "cancelled"}


def catalogue() -> list[dict[str, Any]]:
    return [{"type": key, **value} for key, value in CARD_TYPES.items()]


def membership_for_role(practice_id: str, role: str) -> str | None:
    row = db.fetch_one(
        """
        SELECT pm.id FROM practice_memberships pm
          JOIN membership_roles mr ON mr.membership_id = pm.id
         WHERE pm.practice_id = %s AND pm.status = 'active' AND mr.role = %s
         ORDER BY pm.on_call DESC, pm.created_at ASC
         LIMIT 1
        """,
        (practice_id, role),
    )
    return str(row["id"]) if row else None


def create_card(
    *,
    practice_id: str,
    card_type: str,
    title: str,
    patient_id: str | None = None,
    context: str = "",
    owner_role: str | None = None,
    priority: str = "routine",
    due_at: datetime | None = None,
    source_type: str | None = None,
    source_id: str | None = None,
    evidence: dict[str, Any] | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    spec = CARD_TYPES.get(card_type)
    if not spec:
        raise AppError("unknown_card_type", f"Card type '{card_type}' is not part of the contract.", 422)
    role = owner_role or spec["owner_role"]
    membership_id = membership_for_role(practice_id, role)
    due = due_at or db.now() + timedelta(hours=24)
    row = db.insert(
        """
        INSERT INTO cards
            (practice_id, patient_id, card_type, title, context, state, owner_role,
             owner_membership_id, priority, due_at, source_type, source_id, evidence)
        VALUES (%s,%s,%s,%s,%s,'available',%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (
            practice_id, patient_id, card_type, title, context, role, membership_id,
            priority, due, source_type, source_id,
            json.dumps({"allowed_results": spec["results"], **(evidence or {})}),
        ),
    )
    db.execute(
        """
        INSERT INTO card_events (card_id, practice_id, action, from_state, to_state, actor_user_id, note)
        VALUES (%s,%s,'created',NULL,'available',%s,%s)
        """,
        (row["id"], practice_id, actor_user_id, f"Routed to {role}"),
    )
    return row


def _hydrate(row: dict[str, Any]) -> dict[str, Any]:
    row["evidence"] = db.as_json(row["evidence"])
    row["is_overdue"] = bool(
        row["due_at"] and row["due_at"] < db.now() and row["state"] not in TERMINAL
    )
    spec = CARD_TYPES.get(row["card_type"], {})
    row["allowed_results"] = spec.get("results", [])
    row["type_label"] = spec.get("label", row["card_type"])
    return row


def get_card(card_id: str) -> dict[str, Any]:
    row = db.fetch_one(
        """
        SELECT c.*, p.first_name, p.last_name, p.external_ref,
               u.full_name AS owner_name
          FROM cards c
          LEFT JOIN patients p ON p.id = c.patient_id
          LEFT JOIN practice_memberships pm ON pm.id = c.owner_membership_id
          LEFT JOIN users u ON u.id = pm.user_id
         WHERE c.id = %s
        """,
        (card_id,),
    )
    if not row:
        raise not_found("card")
    return _hydrate(row)


def add_event(card_id: str, practice_id: str, action: str, actor: str | None,
              from_state: str | None, to_state: str | None, note: str | None = None) -> None:
    db.execute(
        """
        INSERT INTO card_events (card_id, practice_id, action, from_state, to_state, actor_user_id, note)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        """,
        (card_id, practice_id, action, from_state, to_state, actor, note),
    )


def transition(
    card_id: str,
    action: str,
    *,
    actor_user_id: str,
    actor_roles: list[str],
    actor_membership_id: str | None,
    note: str | None = None,
    result_code: str | None = None,
    reassign_role: str | None = None,
    due_at: datetime | None = None,
) -> dict[str, Any]:
    card = get_card(card_id)
    spec = CARD_TYPES.get(card["card_type"], {})
    if card["state"] in TERMINAL:
        raise conflict("card_closed", "This card is already closed.")

    privileged = bool({"orthodontist", "practice_manager", "admin"} & set(actor_roles))
    owns = card["owner_membership_id"] and str(card["owner_membership_id"]) == str(actor_membership_id)
    if not (owns or privileged):
        raise forbidden("This card is owned by another role.")

    if action == "reschedule":
        new_due = due_at or db.now() + timedelta(hours=24)
        db.execute(
            "UPDATE cards SET due_at = %s, row_version = row_version + 1, updated_at = now() WHERE id = %s",
            (new_due, card_id),
        )
        add_event(card_id, card["practice_id"], "rescheduled", actor_user_id, card["state"], card["state"],
                  f"Due {new_due.isoformat()}")
        return get_card(card_id)

    if action == "reassign":
        if not reassign_role:
            raise AppError("role_required", "Choose a role to reassign to.", 422)
        if reassign_role not in {"orthodontist", "assistant", "front_desk", "practice_manager"}:
            raise AppError("invalid_role", "That role cannot own cards.", 422)
        target = membership_for_role(card["practice_id"], reassign_role)
        db.execute(
            """
            UPDATE cards SET owner_role = %s, owner_membership_id = %s,
                   row_version = row_version + 1, updated_at = now()
             WHERE id = %s
            """,
            (reassign_role, target, card_id),
        )
        db.execute(
            """
            INSERT INTO card_events (card_id, practice_id, action, from_state, to_state, actor_user_id, note)
            VALUES (%s,%s,'reassigned',%s,%s,%s,%s)
            """,
            (card_id, card["practice_id"], card["state"], card["state"], actor_user_id,
             f"Reassigned to {reassign_role}"),
        )
        return get_card(card_id)

    target = ACTION_TARGET.get(action)
    if not target:
        raise AppError("unknown_action", f"'{action}' is not a card action.", 422)

    expected_from, to_state = target
    if expected_from and card["state"] != expected_from:
        raise conflict(
            "invalid_transition",
            f"Cannot {action} a card in '{card['state']}'. Required state: '{expected_from}'.",
        )
    if card["state"] not in TRANSITIONS or to_state not in TRANSITIONS[card["state"]]:
        raise conflict("invalid_transition", f"'{card['state']}' cannot move to '{to_state}'.")

    if action == "submit_result":
        allowed = spec.get("results", [])
        if not result_code or result_code not in allowed:
            raise AppError(
                "result_required",
                "Choose one of the typed outcomes for this card.",
                422,
                {"allowed": allowed},
            )
        # Cards that need a doctor's signature pause for it; everything else
        # closes on its typed outcome — delivery alone never closes a loop.
        to_state = "awaiting_signoff" if spec.get("requires_signoff") else "closed"

    closed_at = db.now() if to_state == "closed" else None
    db.execute(
        """
        UPDATE cards
           SET state = %s,
               result_code = COALESCE(%s, result_code),
               result_note = COALESCE(%s, result_note),
               cancellation_reason = CASE WHEN %s = 'cancelled' THEN %s ELSE cancellation_reason END,
               row_version = row_version + 1,
               updated_at = now(),
               closed_at = COALESCE(%s, closed_at)
         WHERE id = %s
        """,
        (to_state, result_code, note, to_state, note if to_state == "cancelled" else None,
         closed_at, card_id),
    )
    add_event(card_id, card["practice_id"], action, actor_user_id, card["state"], to_state, note)

    # Keep the owning loop synchronised: closing a review closes its report.
    if to_state == "closed" and card["source_type"] == "problem_report" and card["source_id"]:
        db.execute(
            "UPDATE problem_reports SET status = 'closed' WHERE id = %s",
            (card["source_id"],),
        )
    if to_state == "closed" and card["source_type"] == "promise" and card["source_id"]:
        db.execute(
            "UPDATE promises SET state = 'kept', updated_at = now() WHERE id = %s",
            (card["source_id"],),
        )
    return get_card(card_id)


def inbox(practice_id: str, *, role: str | None, membership_id: str | None,
          states: list[str] | None = None, patient_id: str | None = None,
          overdue_only: bool = False, limit: int = 200) -> list[dict[str, Any]]:
    clauses = ["c.practice_id = %s"]
    params: list[Any] = [practice_id]
    if states:
        clauses.append("c.state = ANY(%s)")
        params.append(states)
    if patient_id:
        clauses.append("c.patient_id = %s")
        params.append(patient_id)
    if role:
        clauses.append("(c.owner_role = %s OR c.owner_membership_id = %s)")
        params.extend([role, membership_id])
    if overdue_only:
        clauses.append("c.due_at < now() AND c.state NOT IN ('closed','cancelled')")
    rows = db.fetch_all(
        f"""
        SELECT c.*, p.first_name, p.last_name, p.external_ref
          FROM cards c LEFT JOIN patients p ON p.id = c.patient_id
         WHERE {' AND '.join(clauses)}
         ORDER BY CASE c.priority WHEN 'urgent' THEN 0 WHEN 'soon' THEN 1 ELSE 2 END,
                  c.due_at ASC NULLS LAST, c.created_at DESC
         LIMIT %s
        """,
        (*params, limit),
    )
    return [_hydrate(row) for row in rows]


def sweep_overdue(practice_id: str) -> int:
    """Escalate cards past their deadline; idempotent (only raises priority once)."""
    rows = db.fetch_all(
        """
        SELECT id, owner_role, priority, title, patient_id, due_at FROM cards
         WHERE practice_id = %s AND state NOT IN ('closed','cancelled')
           AND due_at < now() AND priority <> 'urgent'
        """,
        (practice_id,),
    )
    for row in rows:
        db.execute(
            "UPDATE cards SET priority = 'urgent', updated_at = now() WHERE id = %s",
            (row["id"],),
        )
        add_event(row["id"], practice_id, "escalated", None, "overdue", row["priority"], "urgent",
                  "Deadline passed — priority raised to urgent")
    return len(rows)
