"""Visit-light scheduling: visit-type rules, recommendations, utilisation."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from ..deps import audit, load_context, require_feature, require_staff
from ..services import scheduling as scheduling_service

router = APIRouter(prefix="/v1/scheduling", tags=["scheduling"])


class RuleIn(BaseModel):
    label: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=180)
    preferred_window: str | None = None
    trigger_facts: dict[str, Any] | None = None
    priority: int | None = Field(default=None, ge=1, le=999)


@router.get("/visit-rules")
def visit_rules(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("scheduling.read")
    require_feature(ctx, "scheduling.visit_light")
    return {"rules": scheduling_service.rules(ctx.practice_id, only_active=False)}


@router.put("/visit-rules/{visit_type}")
def put_rule(visit_type: str, payload: RuleIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("scheduling.write")
    require_feature(ctx, "scheduling.visit_light")
    rule = scheduling_service.update_rule(
        ctx.practice_id, visit_type, payload.model_dump(exclude_none=True)
    )
    audit(ctx, "scheduling.rule_updated", "visit_type_rule", rule["id"],
          metadata={"visit_type": visit_type})
    return rule


@router.get("/recommendations")
def recommendations(request: Request, limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("scheduling.read")
    require_feature(ctx, "scheduling.visit_light")
    return scheduling_service.list_recommendations(ctx.practice_id, limit)


@router.post("/patients/{patient_id}/recommendation")
def recommend(patient_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("scheduling.write")
    require_feature(ctx, "scheduling.visit_light")
    result = scheduling_service.recommend(ctx.practice_id, patient_id, actor=ctx.user_id)
    audit(ctx, "scheduling.recommended", "visit_recommendation", result["id"],
          metadata={"visit_type": result["visit_type"], "duration": result["duration_minutes"]})
    return result


@router.post("/recommendations/{recommendation_id}/accept")
def accept(recommendation_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("scheduling.write")
    require_feature(ctx, "scheduling.visit_light")
    result = scheduling_service.accept(ctx.practice_id, recommendation_id)
    audit(ctx, "scheduling.accepted", "visit_recommendation", recommendation_id)
    return result


@router.get("/utilisation")
def utilisation(request: Request, days: int = Query(default=30, ge=1, le=180)) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("scheduling.read")
    require_feature(ctx, "scheduling.visit_light")
    return scheduling_service.utilisation(ctx.practice_id, days)
