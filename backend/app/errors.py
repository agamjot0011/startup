"""Typed API errors with stable codes and predictable HTTP statuses."""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}


def not_found(what: str = "record") -> AppError:
    return AppError("not_found", f"The {what} could not be found.", 404)


def forbidden(message: str = "You do not have access to this resource.") -> AppError:
    return AppError("forbidden", message, 403)


def unauthorised(message: str = "Sign in to continue.") -> AppError:
    return AppError("unauthenticated", message, 401)


def conflict(code: str, message: str) -> AppError:
    return AppError(code, message, 409)


def invalid(message: str, details: dict | None = None) -> AppError:
    return AppError("invalid_request", message, 422, details)


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
    )


async def unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "internal_error",
                "message": "Something went wrong on our side. The action was not applied.",
                "details": {},
            }
        },
    )
