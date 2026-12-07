"""Referring-dentist registry and signed progress reports."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..deps import audit, load_context, require_feature, require_staff
from ..services import referrals as referral_service

router = APIRouter(prefix="/v1", tags=["referrals"])


class DentistIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    practice_name: str | None = None
    email: str | None = None
    phone: str | None = None
    preferred_channel: str = "email"
    consent_to_share: bool = True


class DraftIn(BaseModel):
    dentist_id: str
    milestone: str = Field(pattern="^(start|mid|debond|annual)$")


@router.get("/admin/referring-dentists")
def dentists(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("admin.referrals")
    require_feature(ctx, "referrals.dentist_report")
    return referral_service.dentists(ctx.practice_id, active_only=False)


@router.post("/admin/referring-dentists")
def add_dentist(payload: DentistIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("admin.referrals")
    require_feature(ctx, "referrals.dentist_report")
    result = referral_service.add_dentist(ctx.practice_id, payload.model_dump())
    audit(ctx, "referral.dentist_added", "referring_dentist", result["id"])
    return result


@router.get("/referral-reports")
def list_reports(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("admin.referrals")
    require_feature(ctx, "referrals.dentist_report")
    return referral_service.list_reports(ctx.practice_id)


@router.post("/patients/{patient_id}/referral-report")
def draft(patient_id: str, payload: DraftIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("admin.referrals")
    require_feature(ctx, "referrals.dentist_report")
    report = referral_service.draft(
        ctx.practice_id, patient_id, payload.dentist_id, payload.milestone, ctx.user_id
    )
    audit(ctx, "referral.drafted", "referral_report", report["id"],
          metadata={"milestone": payload.milestone})
    return report


@router.get("/referral-reports/{report_id}")
def detail(report_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("admin.referrals")
    require_feature(ctx, "referrals.dentist_report")
    return referral_service.get_report(report_id, ctx.practice_id)


@router.post("/referral-reports/{report_id}/sign")
def sign(report_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("clinical.sign")
    require_feature(ctx, "referrals.dentist_report")
    result = referral_service.sign(report_id, ctx.practice_id, ctx.user_id)
    audit(ctx, "referral.signed", "referral_report", report_id)
    return result


@router.post("/referral-reports/{report_id}/send")
def send(report_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("admin.referrals")
    require_feature(ctx, "referrals.dentist_report")
    result = referral_service.send(report_id, ctx.practice_id, ctx.user_id)
    audit(ctx, "referral.sent", "referral_report", report_id)
    return result
