"""Verified Response badge: commitment, evaluation, publication, public read."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..deps import audit, load_context, require_feature, require_staff
from ..services import badge as badge_service

router = APIRouter(prefix="/v1", tags=["badge"])


class CommitmentIn(BaseModel):
    tier: str | None = None
    target_minutes: int | None = Field(default=None, ge=30, le=10080)
    threshold_pct: float | None = Field(default=None, ge=50, le=100)
    min_sample: int | None = Field(default=None, ge=1, le=500)
    window_days: int | None = Field(default=None, ge=7, le=180)


@router.get("/admin/response-commitment")
def get_commitment(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("badge.manage")
    require_feature(ctx, "badge.response")
    return badge_service.commitment(ctx.practice_id)


@router.put("/admin/response-commitment")
def put_commitment(payload: CommitmentIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("badge.manage")
    require_feature(ctx, "badge.response")
    result = badge_service.set_commitment(ctx.practice_id, payload.model_dump(exclude_none=True))
    audit(ctx, "badge.commitment_updated", "response_commitment", result["id"],
          metadata=payload.model_dump(exclude_none=True))
    return result


@router.get("/admin/badge")
def evaluate(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("badge.manage")
    require_feature(ctx, "badge.response")
    return badge_service.evaluate(ctx.practice_id)


@router.post("/admin/badge/publish")
def publish(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("badge.manage")
    require_feature(ctx, "badge.response")
    result = badge_service.publish(ctx.practice_id, ctx.user_id)
    audit(ctx, "badge.published", "badge_award", result["id"],
          metadata={"state": result["state"], "value": result["value"]})
    return result


@router.get("/admin/badge/history")
def history(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("badge.manage")
    require_feature(ctx, "badge.response")
    return badge_service.history(ctx.practice_id)


@router.get("/public/badge/{practice_slug}")
def public_badge(practice_slug: str) -> dict[str, Any]:
    """Unauthenticated and deliberately minimal: a claim and its two counts."""
    return badge_service.public_badge(practice_slug)
