"""Owner reporting: Dollar Dashboard and its economics assumptions."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Query, Request

from ..deps import audit, load_context, require_feature, require_staff
from ..errors import AppError
from ..services import value as value_service

router = APIRouter(prefix="/v1/owner", tags=["owner"])


def _period(start: str | None, end: str | None) -> tuple[date, date]:
    today = date.today()
    if start and end:
        try:
            return date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            raise AppError("bad_period", "Dates must be YYYY-MM-DD.", 422)
    first = today.replace(day=1)
    return first, today


@router.get("/economics")
def get_economics(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("owner.value.read")
    require_feature(ctx, "owner.value")
    row = value_service.economics(ctx.practice_id)
    return value_service._row(row)


@router.put("/economics")
def put_economics(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("owner.value.write")
    require_feature(ctx, "owner.value")
    row = value_service.set_economics(ctx.practice_id, payload, ctx.user_id)
    audit(ctx, "owner.economics_updated", "practice", ctx.practice_id,
          metadata={k: payload.get(k) for k in
                    ("chair_minute_cost", "chair_minute_value", "effective_from")})
    return value_service._row(row)


@router.get("/value-report")
def value_report(request: Request, start: str | None = Query(default=None),
                 end: str | None = Query(default=None)) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("owner.value.read")
    require_feature(ctx, "owner.value")
    period_start, period_end = _period(start, end)
    result = value_service.compute(ctx.practice_id, period_start, period_end)
    result["sentence"] = value_service.summarise(result)
    return result


@router.get("/value-report/history")
def value_history(request: Request, limit: int = Query(default=24, ge=1, le=60)) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("owner.value.read")
    require_feature(ctx, "owner.value")
    return value_service.history(ctx.practice_id, limit)


@router.post("/value-report/finalise")
def finalise(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("owner.value.write")
    require_feature(ctx, "owner.value")
    payload = payload or {}
    period_start, period_end = _period(payload.get("start"), payload.get("end"))
    report = value_service.finalise(ctx.practice_id, period_start, period_end)
    report["sentence"] = value_service.summarise(report)
    audit(ctx, "owner.value_report_finalised", "value_report", report["id"],
          metadata={"period_start": report["period_start"], "period_end": report["period_end"],
                    "value_recovered": report["value_recovered"]})
    return report
