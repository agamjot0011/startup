"""Retainer-for-Life: enrolment, check-in photography, replacements, sweep."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, File, Query, Request, UploadFile
from pydantic import BaseModel, Field

from ..deps import audit, load_context, require_feature, require_staff
from ..errors import forbidden, not_found
from ..services import retention as retention_service

router = APIRouter(prefix="/v1", tags=["retention"])


class EnrolIn(BaseModel):
    patient_id: str
    debond_date: str | None = None
    fee: float | None = Field(default=None, ge=0, le=5000)


class PhotosIn(BaseModel):
    photos: list[str]


class ReviewIn(BaseModel):
    outcome: str = Field(pattern="^(fit_ok|fit_issue|unreadable)$")
    note: str = Field(default="", max_length=800)


@router.get("/retention/summary")
def summary(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.read")
    require_feature(ctx, "retention.life")
    return retention_service.summary(ctx.practice_id)


@router.get("/retention/plans")
def plans(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.read")
    require_feature(ctx, "retention.life")
    return retention_service.list_plans(ctx.practice_id)


@router.post("/retention/enrol")
def enrol(payload: EnrolIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.write")
    require_feature(ctx, "retention.life")
    debond = date.fromisoformat(payload.debond_date) if payload.debond_date else None
    plan = retention_service.enrol(
        ctx.practice_id, payload.patient_id, debond_date=debond,
        fee=payload.fee, actor=ctx.user_id,
    )
    audit(ctx, "retention.enrolled", "retention_plan", plan["id"],
          metadata={"patient_id": payload.patient_id})
    return plan


@router.get("/retention/plans/{plan_id}")
def plan_detail(plan_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.read")
    require_feature(ctx, "retention.life")
    plan = retention_service.get_plan(plan_id)
    if str(plan["practice_id"]) != ctx.practice_id:
        raise not_found("retention plan")
    return retention_service.hydrate(plan)


@router.post("/retention/events/{event_id}/review")
def review(event_id: str, payload: ReviewIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.review")
    require_feature(ctx, "retention.life")
    result = retention_service.review(
        event_id, ctx.practice_id, outcome=payload.outcome,
        note=payload.note, reviewer=ctx.user_id,
    )
    audit(ctx, "retention.reviewed", "retention_event", event_id,
          metadata={"outcome": payload.outcome})
    return result


@router.post("/retention/plans/{plan_id}/replacement")
def replacement(plan_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.write")
    require_feature(ctx, "retention.life")
    result = retention_service.order_replacement(plan_id, ctx.practice_id, ctx.user_id)
    audit(ctx, "retention.replacement_requested", "retention_plan", plan_id)
    return result


@router.post("/retention/sweep")
def sweep(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("retention.write")
    require_feature(ctx, "retention.life")
    result = retention_service.sweep(ctx.practice_id)
    audit(ctx, "retention.sweep", "practice", ctx.practice_id, metadata=result)
    return result


# ------------------------------------------------------------------- family
@router.get("/family/retention")
def family_retention(request: Request, patient_id: str | None = Query(default=None)) -> dict[str, Any]:
    ctx = load_context(request)
    from .. import db

    ids = [str(r["patient_id"]) for r in db.fetch_all(
        "SELECT patient_id FROM guardian_links WHERE user_id = %s AND practice_id = %s AND status = 'verified'",
        (ctx.user_id, ctx.practice_id),
    )]
    if patient_id:
        if patient_id not in ids:
            raise forbidden("This patient is not in your care circle.")
        ids = [patient_id]
    plans = retention_service.family_plans(ctx.practice_id, ids)
    return {"plans": plans, "count": len(plans)}


@router.post("/family/retention/events/{event_id}/photos")
def family_photos(event_id: str, payload: PhotosIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    from .. import db

    row = db.fetch_one(
        """
        SELECT e.id FROM retention_events e
          JOIN retention_plans rp ON rp.id = e.plan_id
          JOIN guardian_links gl ON gl.patient_id = rp.patient_id
         WHERE e.id = %s AND gl.user_id = %s AND gl.status = 'verified'
        """,
        (event_id, ctx.user_id),
    )
    if not row:
        raise not_found("check-in")
    result = retention_service.add_photo(event_id, ctx.practice_id, payload.photos, ctx.user_id)
    audit(ctx, "retention.photos_submitted", "retention_event", event_id,
          metadata={"photos": len(payload.photos)})
    return result


@router.post("/family/retention/events/{event_id}/upload")
async def family_photo_upload(event_id: str, request: Request,
                             file: UploadFile = File(...)) -> dict[str, Any]:
    """Accept one photograph for a retention check-in.

    Files are validated by magic bytes and size, then written to the practice
    folder. Stored under the practice id, referenced by an opaque key that the
    event keeps — the same discipline the problem-report photos already use.
    """
    ctx = load_context(request)
    from .. import db
    from .reports import _store_photo

    row = db.fetch_one(
        """
        SELECT e.id FROM retention_events e
          JOIN retention_plans rp ON rp.id = e.plan_id
          JOIN guardian_links gl ON gl.patient_id = rp.patient_id
         WHERE e.id = %s AND gl.user_id = %s AND gl.status = 'verified'
        """,
        (event_id, ctx.user_id),
    )
    if not row:
        raise not_found("check-in")
    data = await file.read()
    ref = _store_photo(data, ctx.practice_id)
    return {"ref": ref, "size": len(data)}


@router.post("/family/retention/plans/{plan_id}/replacement")
def family_replacement(plan_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    from .. import db

    row = db.fetch_one(
        """
        SELECT rp.id FROM retention_plans rp
          JOIN guardian_links gl ON gl.patient_id = rp.patient_id
         WHERE rp.id = %s AND gl.user_id = %s AND gl.status = 'verified'
        """,
        (plan_id, ctx.user_id),
    )
    if not row:
        raise not_found("retention plan")
    return retention_service.order_replacement(plan_id, ctx.practice_id, ctx.user_id)
