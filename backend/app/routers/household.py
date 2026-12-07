"""Family view: household roll-up and the single priority card."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from ..deps import load_context, require_feature
from ..services import household as household_service

router = APIRouter(prefix="/v1/family", tags=["family"])


@router.get("/household")
def household(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_feature(ctx, "family.household")
    data = household_service.household(ctx.user_id, ctx.practice_id)
    data["priority"] = household_service.priority(ctx.user_id, ctx.practice_id)
    return data


@router.get("/household/priority")
def priority(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_feature(ctx, "family.household")
    return household_service.priority(ctx.user_id, ctx.practice_id)
