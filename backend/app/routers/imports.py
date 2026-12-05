"""PMS CSV import endpoints."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import PlainTextResponse

from .. import db
from ..deps import audit, load_context, require_staff
from ..errors import AppError
from ..services import imports as import_service

router = APIRouter(prefix="/v1/imports", tags=["imports"])


@router.get("/pms/template", response_class=PlainTextResponse)
def template() -> str:
    header = ",".join(import_service.TEMPLATE_COLUMNS)
    sample = (
        "PMS-1001,Amelia,Rowan,2011-04-18,amelia@example.com,5125550142,"
        "2024-05-02,2026-08-30,2026-01-14,self-ligating braces,active,Dr Sachdeva"
    )
    return f"{header}\n{sample}\n"


@router.post("/pms")
async def upload(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("import.run")
    content = await file.read()
    if not content:
        raise AppError("empty_file", "The file is empty.", 422)
    if len(content) > 8 * 1024 * 1024:
        raise AppError("file_too_large", "Imports are limited to 8 MB.", 413)
    result = import_service.register(ctx.practice_id, file.filename or "pms.csv", content, ctx.user_id)
    audit(ctx, "import.registered", "import", result["batch"]["id"],
          metadata={"rows": result["batch"]["row_count"], "errors": result["batch"]["error_count"]})
    return result


@router.get("/pms")
def list_imports(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("import.run")
    rows = db.fetch_all(
        """
        SELECT i.*, u.full_name AS created_by_name FROM imports i
          LEFT JOIN users u ON u.id = i.created_by
         WHERE i.practice_id = %s ORDER BY i.created_at DESC LIMIT 25
        """,
        (ctx.practice_id,),
    )
    return [
        {
            "id": str(r["id"]),
            "filename": r["filename"],
            "state": r["state"],
            "row_count": r["row_count"],
            "ok_count": r["ok_count"],
            "error_count": r["error_count"],
            "created_at": r["created_at"].isoformat(),
            "committed_at": r["committed_at"].isoformat() if r["committed_at"] else None,
            "created_by": r["created_by_name"],
            "sha256": r["sha256"][:12],
        }
        for r in rows
    ]


@router.get("/pms/{import_id}")
def import_detail(import_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("import.run")
    data = import_service.detail(import_id)
    if str(data["batch"]["practice_id"]) != ctx.practice_id:
        from ..errors import not_found

        raise not_found("import")
    return data


@router.post("/pms/{import_id}/commit")
def commit_import(import_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    require_staff(ctx)
    ctx.require("import.run")
    detail = import_service.detail(import_id)
    if str(detail["batch"]["practice_id"]) != ctx.practice_id:
        from ..errors import not_found

        raise not_found("import")
    result = import_service.commit(import_id, ctx.user_id)
    audit(ctx, "import.committed", "import", import_id, metadata=result["summary"])
    return result
