"""Practice operations: huddle, loop report, alert budget, metric snapshots."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from .. import db
from ..deps import audit, load_context, require_staff
from ..services import metrics as metric_service
from ..services.cards import sweep_overdue

router = APIRouter(prefix="/v1/operations", tags=["operations"])


@router.get("/huddle")
def huddle(request: Request, day: str | None = Query(default=None)) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("ops.view")
    return metric_service.huddle(ctx.practice_id, day)


@router.get("/loop-report")
def loop_report(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("ops.view")
    return metric_service.loop_report(ctx.practice_id)


@router.get("/alert-budget")
def alert_budget(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("ops.view")
    practice = ctx["practice"]
    data = metric_service.alert_budget(ctx.practice_id)
    data["quiet_hours"] = {
        "start": practice["quiet_start"].strftime("%H:%M") if practice else None,
        "end": practice["quiet_end"].strftime("%H:%M") if practice else None,
        "timezone": practice["timezone"] if practice else None,
    }
    return data


@router.post("/escalations/run")
def run_escalations(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("ops.view")
    raised = sweep_overdue(ctx.practice_id)
    db.execute(
        "INSERT INTO job_runs (practice_id, job_type, state, detail) VALUES (%s,'overdue_sweep','ok',%s)",
        (ctx.practice_id, f'{{"raised": {raised}}}'),
    )
    audit(ctx, "operations.escalation_sweep", "practice", ctx.practice_id,
          metadata={"raised": raised})
    return {"raised": raised}


@router.get("/metrics")
def metrics(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("metrics.view")
    report = metric_service.loop_report(ctx.practice_id)
    volume = db.fetch_all(
        """
        SELECT date_trunc('day', created_at)::date AS day, count(*) AS reports
          FROM problem_reports
         WHERE practice_id = %s AND created_at > now() - interval '14 days'
         GROUP BY 1 ORDER BY 1
        """,
        (ctx.practice_id,),
    )
    triage = db.fetch_all(
        """
        SELECT id, created_at, triaged_at FROM problem_reports
         WHERE practice_id = %s AND triaged_at IS NOT NULL
           AND created_at > now() - interval '30 days'
        """,
        (ctx.practice_id,),
    )
    deltas = sorted((r["triaged_at"] - r["created_at"]).total_seconds() for r in triage)
    median_seconds = deltas[len(deltas) // 2] if deltas else None
    return {
        **report,
        "report_volume": [{"day": str(v["day"]), "count": v["reports"]} for v in volume],
        "median_triage_seconds": median_seconds,
        "within_60s_pct": round(
            100 * sum(1 for d in deltas if d <= 60) / len(deltas), 1
        ) if deltas else None,
        "definitions": {
            "loop_closure": "Cards closed with a typed result, measured from creation.",
            "triage_latency": "Report received to human urgency assignment.",
        },
    }


@router.post("/metrics/snapshot")
def snapshot(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("metrics.view")
    data = metric_service.record_metric_snapshot(ctx.practice_id)
    audit(ctx, "metrics.snapshot", "practice", ctx.practice_id)
    return data
