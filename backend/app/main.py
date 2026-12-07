"""WZDM LiveRecord — Phase 1 API."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .config import BASE_DIR, settings
from .errors import AppError, app_error_handler, unhandled_handler
from .routers import (
    admin,
    auth,
    badge,
    cards,
    clinical,
    frontdesk,
    household,
    imports,
    messaging,
    operations,
    owner,
    patients,
    protocols,
    referrals,
    reports,
    retention,
    scheduling,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("liverecord")

app = FastAPI(
    title="WZDM LiveRecord",
    version="1.0.0-phase1",
    description=(
        "Phase 1 of WZDM LiveRecord: authenticated care-circle records, human triage, "
        "governed content and routing, and the practice loop console."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://127.0.0.1:5173", "http://localhost:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_handler)

for router in (
    auth.router,
    patients.router,
    reports.router,
    cards.router,
    clinical.router,
    frontdesk.router,
    operations.router,
    imports.router,
    messaging.router,
    admin.router,
    owner.router,
    retention.router,
    scheduling.router,
    badge.router,
    protocols.router,
    referrals.router,
    household.router,
):
    app.include_router(router)


@app.get("/health")
def health() -> dict[str, Any]:
    database = "ok"
    try:
        db.fetch_value("SELECT 1")
    except Exception as exc:  # pragma: no cover - surfaced to the operator
        database = f"error: {type(exc).__name__}"
    return {"status": "ok" if database == "ok" else "degraded", "database": database,
            "version": "1.0.0-phase1", "env": settings.env}


@app.get("/v1/public/practice")
def public_practice() -> dict[str, Any]:
    """Safe-route payload: usable without a session."""
    row = db.fetch_one(
        """
        SELECT name, phone, emergency_text, timezone, address FROM practices
         WHERE status = 'active' ORDER BY created_at LIMIT 1
        """
    )
    if not row:
        return {
            "name": "WZDM LiveRecord",
            "phone": None,
            "emergency_text": "If this is a medical emergency, call your local emergency number.",
            "timezone": None,
            "address": None,
        }
    return {
        "name": row["name"],
        "phone": row["phone"],
        "emergency_text": row["emergency_text"],
        "timezone": row["timezone"],
        "address": row["address"],
    }


# --------------------------------------------------------------- static build
DIST = BASE_DIR.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str, request: Request):
        if full_path.startswith(("v1/", "health", "docs", "openapi.json")):
            return JSONResponse({"error": {"code": "not_found", "message": "Not found"}}, status_code=404)
        candidate = DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        index = DIST / "index.html"
        if index.exists():
            return FileResponse(index)
        return JSONResponse({"error": {"code": "build_missing", "message": "Frontend build not found"}}, 404)


@app.on_event("shutdown")
def shutdown() -> None:
    db.close_pool()
