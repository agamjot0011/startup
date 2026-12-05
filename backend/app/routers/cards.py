"""Card inbox and the card/loop action surface."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import audit, load_context, role_holder
from ..errors import not_found
from ..services import cards as card_service

router = APIRouter(prefix="/v1/cards", tags=["cards"])


@router.get("/meta")
def meta() -> dict[str, Any]:
    return {
        "types": card_service.catalogue(),
        "states": ["available", "acknowledged", "in_progress", "blocked", "awaiting_signoff", "closed", "cancelled"],
        "actions": ["acknowledge", "start", "block", "unblock", "submit_result", "close", "cancel", "reschedule", "reassign"],
    }


@router.get("")
def list_cards(
    request: Request,
    scope: str = Query(default="mine", pattern="^(mine|all|overdue|closed)$"),
    state: str | None = None,
    patient_id: str | None = None,
    limit: int = Query(default=100, le=300),
) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("cards.view")
    role = role_holder(ctx)
    states = None
    if scope == "closed":
        states = ["closed", "cancelled"]
    elif state:
        states = [state]
    else:
        states = ["available", "acknowledged", "in_progress", "blocked", "awaiting_signoff"]

    rows = card_service.inbox(
        ctx.practice_id,
        role=None if scope == "all" or {"orthodontist", "practice_manager", "admin"} & set(ctx.roles) else role,
        membership_id=ctx["membership_id"],
        states=states,
        patient_id=patient_id,
        overdue_only=scope == "overdue",
        limit=limit,
    )
    grouped: dict[str, list[dict[str, Any]]] = {s: [] for s in states}
    for row in rows:
        grouped.setdefault(row["state"], []).append(_serialise(row))
    return {
        "cards": [_serialise(r) for r in rows],
        "grouped": grouped,
        "counts": {
            "total": len(rows),
            "available": len(grouped.get("available", [])),
            "active": len(grouped.get("in_progress", [])),
            "awaiting_signoff": len(grouped.get("awaiting_signoff", [])),
            "overdue": sum(1 for r in rows if r["is_overdue"]),
            "urgent": sum(1 for r in rows if r["priority"] == "urgent"),
        },
        "role": role,
    }


def _serialise(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "patient_id": str(row["patient_id"]) if row.get("patient_id") else None,
        "patient": f"{row.get('first_name') or ''} {row.get('last_name') or ''}".strip() or None,
        "external_ref": row.get("external_ref"),
        "card_type": row["card_type"],
        "type_label": row.get("type_label"),
        "title": row["title"],
        "context": row["context"],
        "state": row["state"],
        "owner_role": row["owner_role"],
        "priority": row["priority"],
        "due_at": row["due_at"].isoformat() if row["due_at"] else None,
        "is_overdue": row["is_overdue"],
        "allowed_results": row.get("allowed_results", []),
        "result_code": row["result_code"],
        "result_note": row["result_note"],
        "source_type": row["source_type"],
        "source_id": str(row["source_id"]) if row["source_id"] else None,
        "row_version": row["row_version"],
        "created_at": row["created_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
        "closed_at": row["closed_at"].isoformat() if row["closed_at"] else None,
    }


@router.get("/{card_id}")
def get_card(card_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("cards.view")
    card = card_service.get_card(card_id)
    if str(card["practice_id"]) != ctx.practice_id:
        raise not_found("card")
    events = db.fetch_all(
        """
        SELECT ce.*, u.full_name FROM card_events ce
          LEFT JOIN users u ON u.id = ce.actor_user_id
         WHERE ce.card_id = %s ORDER BY ce.created_at
        """,
        (card_id,),
    )
    data = _serialise(card)
    data["evidence"] = card.get("evidence", {})
    data["events"] = [
        {
            "action": e["action"],
            "from_state": e["from_state"],
            "to_state": e["to_state"],
            "note": e["note"],
            "actor": e["full_name"],
            "at": e["created_at"].isoformat(),
        }
        for e in events
    ]
    return data


class ActionIn(BaseModel):
    action: str = Field(pattern="^(acknowledge|start|block|unblock|submit_result|close|cancel|reschedule|reassign)$")
    note: str | None = Field(default=None, max_length=1200)
    result_code: str | None = None
    reassign_role: str | None = None
    due_at: datetime | None = None


@router.post("/{card_id}/actions")
def act(card_id: str, payload: ActionIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("cards.act")
    card = card_service.get_card(card_id)
    if str(card["practice_id"]) != ctx.practice_id:
        raise not_found("card")
    if payload.action in {"close", "cancel", "submit_result"} and not payload.note:
        from ..errors import AppError

        raise AppError("note_required", "Add a short note with the outcome.", 422)
    result = card_service.transition(
        card_id,
        payload.action,
        actor_user_id=ctx.user_id,
        actor_roles=ctx.roles,
        actor_membership_id=ctx["membership_id"],
        note=payload.note,
        result_code=payload.result_code,
        reassign_role=payload.reassign_role,
        due_at=payload.due_at,
    )
    audit(ctx, f"card.{payload.action}", "card", card_id,
          metadata={"result_code": payload.result_code, "to_state": result["state"]})
    if payload.action == "close" and result.get("patient_id"):
        from ..events import emit_event

        emit_event(
            practice_id=ctx.practice_id, patient_id=str(result["patient_id"]),
            event_type="card_closed",
            summary=f"Loop closed: {result['title']}" + (f" — {result['result_code']}" if result.get("result_code") else ""),
            payload={"card_id": card_id, "result_code": result.get("result_code")},
            visibility="staff", actor_user_id=ctx.user_id, source_type="card", source_id=card_id,
        )
    return _serialise(result)
