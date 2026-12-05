"""In-app messaging between the practice and the family."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .. import db
from ..deps import audit, load_context, require_patient, require_staff
from ..errors import not_found
from ..events import emit_event

router = APIRouter(prefix="/v1", tags=["messaging"])


@router.get("/patients/{patient_id}/messages")
def list_messages(patient_id: str, request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    audience = "family" if ctx.is_family else None
    clauses = ["m.patient_id = %s"]
    params: list[Any] = [patient_id]
    if audience:
        clauses.append("m.audience = %s")
        params.append(audience)
    rows = db.fetch_all(
        f"""
        SELECT m.*, u.full_name AS author_name,
               (SELECT bool_or(mv.is_acknowledgement) FROM message_views mv
                 WHERE mv.message_id = m.id AND mv.viewer_user_id = %s) AS acknowledged
          FROM messages m LEFT JOIN users u ON u.id = m.author_user_id
         WHERE {' AND '.join(clauses)}
         ORDER BY m.published_at
        """,
        (ctx.user_id, *params),
    )
    return [
        {
            "id": str(r["id"]),
            "body": r["body"],
            "audience": r["audience"],
            "author": r["author_name"] or "Care team",
            "published_at": r["published_at"].isoformat(),
            "acknowledged": bool(r["acknowledged"]),
        }
        for r in rows
    ]


class MessageIn(BaseModel):
    body: str = Field(min_length=2, max_length=2000)
    audience: str = Field(default="family", pattern="^(family|staff)$")


@router.post("/patients/{patient_id}/messages")
def send_message(patient_id: str, payload: MessageIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_patient(ctx, patient_id)
    if not ctx.is_family:
        require_staff(ctx)
    row = db.insert(
        """
        INSERT INTO messages (practice_id, patient_id, author_user_id, audience, body)
        VALUES (%s,%s,%s,%s,%s) RETURNING *
        """,
        (ctx.practice_id, patient_id, ctx.user_id, payload.audience, payload.body),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=patient_id, event_type="message",
        summary=("Practice replied" if not ctx.is_family else "Family message received"),
        payload={"message_id": str(row["id"]), "audience": payload.audience,
                 "preview": payload.body[:120]},
        visibility="both" if payload.audience == "family" else "staff",
        actor_user_id=ctx.user_id, source_type="message", source_id=str(row["id"]),
    )
    audit(ctx, "message.sent", "message", str(row["id"]), metadata={"audience": payload.audience})
    return {"id": str(row["id"]), "published_at": row["published_at"].isoformat()}


@router.post("/messages/{message_id}/acknowledge")
def acknowledge(message_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    message = db.fetch_one("SELECT * FROM messages WHERE id = %s", (message_id,))
    if not message:
        raise not_found("message")
    require_patient(ctx, str(message["patient_id"]))
    db.execute(
        """
        INSERT INTO message_views (message_id, viewer_user_id, is_acknowledgement)
        VALUES (%s,%s,true) ON CONFLICT (message_id, viewer_user_id)
        DO UPDATE SET is_acknowledgement = true, viewed_at = now()
        """,
        (message_id, ctx.user_id),
    )
    audit(ctx, "message.acknowledged", "message", message_id)
    return {"acknowledged": True}
