"""New-Assistant mode: protocols per card type and derived competency."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..deps import audit, load_context, require_feature, require_staff
from ..services import competency as competency_service

router = APIRouter(prefix="/v1/admin", tags=["workforce"])


class AttachIn(BaseModel):
    content_id: str
    roles: list[str] = Field(default_factory=lambda: ["assistant"])


@router.get("/protocols")
def protocols(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("protocols.read")
    require_feature(ctx, "workforce.assistant_mode")
    return {"protocols": competency_service.protocols(ctx.practice_id)}


@router.put("/protocols/{card_type}")
def attach(card_type: str, payload: AttachIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("protocols.write")
    require_feature(ctx, "workforce.assistant_mode")
    result = competency_service.attach(
        ctx.practice_id, card_type, payload.content_id, payload.roles, ctx.user_id
    )
    audit(ctx, "protocol.attached", "card_protocol", result["id"],
          metadata={"card_type": card_type})
    return result


@router.get("/competency")
def competency(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("competency.read")
    require_feature(ctx, "workforce.assistant_mode")
    return competency_service.matrix(ctx.practice_id)


@router.post("/competency/recompute")
def recompute(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("protocols.write")
    require_feature(ctx, "workforce.assistant_mode")
    result = competency_service.recompute(ctx.practice_id)
    audit(ctx, "competency.recomputed", "practice", ctx.practice_id, metadata=result)
    return result
