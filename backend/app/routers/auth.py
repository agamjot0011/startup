"""Authentication: invitation activation, login, MFA, sessions, recovery."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, EmailStr, Field

from .. import db
from ..config import settings
from ..deps import (
    CAPABILITIES,
    CSRF_COOKIE,
    SESSION_COOKIE,
    Context,
    audit,
    enabled_features,
    load_context,
)
from ..errors import AppError, unauthorised
from ..security import (
    hash_password,
    new_token,
    new_totp_secret,
    token_hash,
    totp_uri,
    totp_verify,
    verify_password,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])

MAX_FAILED = 5
LOCK_MINUTES = 15


class ActivateIn(BaseModel):
    token: str
    password: str = Field(min_length=8)
    full_name: str = Field(min_length=2)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class MfaIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class PracticeIn(BaseModel):
    practice_id: str


class RecoverIn(BaseModel):
    email: EmailStr


class RecoverConfirmIn(BaseModel):
    token: str
    password: str = Field(min_length=8)


def _cookie(response: Response, name: str, value: str, max_age: int | None = None) -> None:
    response.set_cookie(
        name,
        value,
        httponly=name == SESSION_COOKIE,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=max_age,
        path="/",
    )


def _clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def _practices_for(user_id: str) -> list[dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT p.id, p.name, p.slug, p.timezone, pm.id AS membership_id, pm.status,
               COALESCE(array_agg(DISTINCT mr.role) FILTER (WHERE mr.role IS NOT NULL), '{}') AS roles
          FROM practice_memberships pm
          JOIN practices p ON p.id = pm.practice_id
          LEFT JOIN membership_roles mr ON mr.membership_id = pm.id
         WHERE pm.user_id = %s AND pm.status = 'active' AND p.status = 'active'
         GROUP BY p.id, p.name, p.slug, p.timezone, pm.id, pm.status
         ORDER BY p.name
        """,
        (user_id,),
    )
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "slug": r["slug"],
            "timezone": r["timezone"],
            "membership_id": str(r["membership_id"]),
            "roles": list(r["roles"] or []),
        }
        for r in rows
    ]


def _issue_session(
    response: Response,
    *,
    user: dict[str, Any],
    practice_id: str | None,
    membership_id: str | None,
    roles: list[str],
    mfa_pending: bool = False,
    assurance: str = "single_factor",
    request: Request | None = None,
) -> dict[str, Any]:
    token = new_token(32)
    csrf = new_token(16)
    db.insert(
        """
        INSERT INTO sessions
            (user_id, token_hash, csrf_token, active_practice_id, active_membership_id,
             roles, assurance, mfa_pending, idle_expires_at, absolute_expires_at, ip, user_agent)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,
                now() + (%s || ' minutes')::interval,
                now() + (%s || ' hours')::interval,
                %s,%s)
        RETURNING id, absolute_expires_at
        """,
        (
            user["id"], token_hash(token), csrf, practice_id, membership_id, roles,
            assurance, mfa_pending,
            str(settings.idle_minutes), str(settings.session_hours),
            request.client.host if request and request.client else None,
            request.headers.get("user-agent") if request else None,
        ),
    )
    _cookie(response, SESSION_COOKIE, token, max_age=settings.session_hours * 3600)
    _cookie(response, CSRF_COOKIE, csrf, max_age=settings.session_hours * 3600)
    return {
        "user": {
            "id": str(user["id"]),
            "email": user["email"],
            "full_name": user["full_name"],
            "kind": user["kind"],
            "mfa_enabled": user.get("mfa_enabled", False),
        },
        "practice_id": practice_id,
        "membership_id": membership_id,
        "roles": roles,
        "practices": _practices_for(str(user["id"])),
        "mfa_pending": mfa_pending,
    }


@router.get("/invitation/{token}")
def preview_invitation(token: str) -> dict[str, Any]:
    row = db.fetch_one(
        """
        SELECT i.*, p.name AS practice_name
          FROM invitations i JOIN practices p ON p.id = i.practice_id
         WHERE i.token_hash = %s
        """,
        (token_hash(token),),
    )
    if not row or row["revoked_at"]:
        raise AppError("invitation_invalid", "This invitation link is not valid.", 410)
    if row["used_at"]:
        raise AppError("invitation_used", "This invitation has already been used.", 410)
    if row["expires_at"] < db.now():
        raise AppError("invitation_expired", "This invitation has expired.", 410)
    return {
        "email": row["email"],
        "kind": row["kind"],
        "role": row["role"],
        "practice_name": row["practice_name"],
        "expires_at": row["expires_at"].isoformat(),
    }


@router.post("/activate")
def activate(payload: ActivateIn, request: Request, response: Response) -> dict[str, Any]:
    invite = db.fetch_one(
        "SELECT * FROM invitations WHERE token_hash = %s", (token_hash(payload.token),)
    )
    if not invite or invite["revoked_at"] or invite["used_at"]:
        raise AppError("invitation_invalid", "This invitation link is not valid.", 410)
    if invite["expires_at"] < db.now():
        raise AppError("invitation_expired", "This invitation has expired.", 410)

    user = db.fetch_one("SELECT * FROM users WHERE email = %s", (invite["email"],))
    if user is None:
        user = db.insert(
            """
            INSERT INTO users (email, full_name, kind, status, password_hash)
            VALUES (%s,%s,%s,'active',%s) RETURNING *
            """,
            (invite["email"], payload.full_name.strip(), invite["kind"],
             hash_password(payload.password)),
        )
    else:
        db.execute(
            """
            UPDATE users SET full_name = %s, password_hash = %s, status = 'active',
                   failed_logins = 0, locked_until = NULL, updated_at = now()
             WHERE id = %s
            """,
            (payload.full_name.strip(), hash_password(payload.password), user["id"]),
        )
        user = db.fetch_one("SELECT * FROM users WHERE id = %s", (user["id"],))

    membership = db.fetch_one(
        "SELECT * FROM practice_memberships WHERE practice_id = %s AND user_id = %s",
        (invite["practice_id"], user["id"]),
    )
    if membership is None:
        membership = db.insert(
            """
            INSERT INTO practice_memberships (practice_id, user_id, status, title)
            VALUES (%s,%s,'active',%s) RETURNING *
            """,
            (invite["practice_id"], user["id"], invite["role"].replace("_", " ").title()),
        )
    else:
        db.execute(
            "UPDATE practice_memberships SET status = 'active', updated_at = now() WHERE id = %s",
            (membership["id"],),
        )
    db.execute(
        """
        INSERT INTO membership_roles (membership_id, practice_id, role)
        VALUES (%s,%s,%s) ON CONFLICT DO NOTHING
        """,
        (membership["id"], invite["practice_id"], invite["role"]),
    )

    if invite["kind"] == "family" and invite["patient_id"]:
        db.execute(
            """
            INSERT INTO guardian_links
                (practice_id, patient_id, user_id, relationship, scope, status, verified_at, verified_by)
            VALUES (%s,%s,%s,%s,'full','verified',now(),%s)
            ON CONFLICT (patient_id, user_id) DO UPDATE
              SET status = 'verified', verified_at = now()
            """,
            (invite["practice_id"], invite["patient_id"], user["id"],
             invite.get("relationship") or "parent", invite["invited_by"]),
        )

    db.execute("UPDATE invitations SET used_at = now() WHERE id = %s", (invite["id"],))
    db.execute(
        "UPDATE users SET last_login_at = now() WHERE id = %s", (user["id"],)
    )

    ctx_audit = Context(user={"id": str(user["id"]), "email": user["email"]})
    audit(ctx_audit, "auth.activate", "user", str(user["id"]), practice_id=str(invite["practice_id"]),
          metadata={"role": invite["role"], "kind": invite["kind"]})

    result = _issue_session(
        response,
        user=user,
        practice_id=str(invite["practice_id"]),
        membership_id=str(membership["id"]),
        roles=[invite["role"]],
        request=request,
    )
    result["activated"] = True
    return result


@router.post("/login")
def login(payload: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    user = db.fetch_one("SELECT * FROM users WHERE lower(email) = lower(%s)", (payload.email,))
    generic = AppError("invalid_credentials", "Email or password is incorrect.", 401)
    if not user:
        raise generic
    if user["locked_until"] and user["locked_until"] > db.now():
        raise AppError(
            "account_locked",
            "Too many attempts. Try again in a few minutes or use recovery.",
            423,
        )
    if user["status"] != "active":
        raise AppError("account_inactive", "This account is not active. Contact your practice.", 403)
    if not verify_password(payload.password, user["password_hash"]):
        fails = int(user["failed_logins"] or 0) + 1
        lock = db.now() + timedelta(minutes=LOCK_MINUTES) if fails >= MAX_FAILED else None
        db.execute(
            "UPDATE users SET failed_logins = %s, locked_until = %s WHERE id = %s",
            (fails, lock, user["id"]),
        )
        audit(Context(user={"id": str(user["id"]), "email": user["email"]}),
              "auth.login_failed", "user", str(user["id"]), outcome="deny",
              metadata={"attempt": fails})
        raise generic

    db.execute(
        """
        UPDATE users
           SET failed_logins = 0, locked_until = NULL, last_login_at = now()
         WHERE id = %s
        """,
        (user["id"],),
    )
    practices = _practices_for(str(user["id"]))
    if not practices:
        raise AppError("no_membership", "No active practice membership was found.", 403)

    active = practices[0]
    if user["mfa_enabled"]:
        session = _issue_session(
            response, user=user, practice_id=active["id"], membership_id=active["membership_id"],
            roles=active["roles"], mfa_pending=True, request=request,
        )
        audit(Context(user={"id": str(user["id"]), "email": user["email"]}),
              "auth.login_pending_mfa", "user", str(user["id"]), practice_id=active["id"])
        return {**session, "mfa_required": True}

    session = _issue_session(
        response, user=user, practice_id=active["id"], membership_id=active["membership_id"],
        roles=active["roles"], request=request,
    )
    audit(Context(user={"id": str(user["id"]), "email": user["email"]}),
          "auth.login", "user", str(user["id"]), practice_id=active["id"])
    return {**session, "mfa_required": False}


@router.post("/mfa/verify")
def mfa_verify(payload: MfaIn, request: Request, response: Response) -> dict[str, Any]:
    ctx = load_context(request, allow_mfa_pending=True)
    user = db.fetch_one("SELECT * FROM users WHERE id = %s", (ctx.user_id,))
    if not totp_verify(user["totp_secret"], payload.code):
        raise AppError("invalid_code", "That code is not valid.", 401)
    db.execute(
        "UPDATE sessions SET mfa_pending = false, assurance = 'multi_factor' WHERE id = %s",
        (ctx["session_id"],),
    )
    audit(ctx, "auth.mfa_verified", "session", ctx["session_id"])
    return {
        "verified": True,
        "user": ctx["user"],
        "practice_id": ctx["practice_id"],
        "roles": ctx["roles"],
        "practices": _practices_for(ctx.user_id),
    }


@router.post("/mfa/enroll")
def mfa_enroll(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    secret = new_totp_secret()
    db.execute("UPDATE users SET totp_secret = %s WHERE id = %s", (secret, ctx.user_id))
    return {
        "secret": secret,
        "otpauth_uri": totp_uri(secret, ctx["user"]["email"]),
    }


@router.post("/mfa/confirm")
def mfa_confirm(payload: MfaIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    user = db.fetch_one("SELECT totp_secret FROM users WHERE id = %s", (ctx.user_id,))
    if not totp_verify(user["totp_secret"], payload.code):
        raise AppError("invalid_code", "That code is not valid. Check your authenticator app.", 401)
    db.execute("UPDATE users SET mfa_enabled = true WHERE id = %s", (ctx.user_id,))
    audit(ctx, "auth.mfa_enrolled", "user", ctx.user_id)
    return {"mfa_enabled": True}


@router.get("/me")
def me(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    return {
        "user": ctx["user"],
        "practice": {
            "id": str(ctx["practice"]["id"]) if ctx.get("practice") else None,
            "name": ctx["practice"]["name"] if ctx.get("practice") else None,
            "timezone": ctx["practice"]["timezone"] if ctx.get("practice") else None,
        },
        "practice_id": ctx["practice_id"],
        "roles": ctx["roles"],
        "membership_id": ctx["membership_id"],
        "practices": _practices_for(ctx.user_id),
        "capabilities": sorted(
            {cap for role in ctx["roles"] for cap in CAPABILITIES.get(role, set())}
        ),
        "features": sorted(enabled_features(ctx.practice_id)) if ctx.practice_id else [],
    }


@router.post("/session/practice")
def select_practice(payload: PracticeIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    practices = _practices_for(ctx.user_id)
    chosen = next((p for p in practices if p["id"] == payload.practice_id), None)
    if not chosen:
        raise AppError("practice_forbidden", "You are not a member of that practice.", 403)
    db.execute(
        """
        UPDATE sessions SET active_practice_id = %s, active_membership_id = %s, roles = %s
         WHERE id = %s
        """,
        (chosen["id"], chosen["membership_id"], chosen["roles"], ctx["session_id"]),
    )
    audit(ctx, "auth.practice_selected", "practice", chosen["id"], practice_id=chosen["id"])
    return {"practice_id": chosen["id"], "roles": chosen["roles"]}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    ctx = load_context(request)
    db.execute(
        "UPDATE sessions SET revoked_at = now(), revoke_reason = 'user_logout' WHERE id = %s",
        (ctx["session_id"],),
    )
    audit(ctx, "auth.logout", "session", ctx["session_id"])
    _clear_cookies(response)
    return {"signed_out": True}


@router.post("/recover")
def recover(payload: RecoverIn) -> dict[str, Any]:
    user = db.fetch_one("SELECT * FROM users WHERE lower(email) = lower(%s)", (payload.email,))
    # Non-enumerating: always report success.
    token = None
    if user and user["status"] == "active":
        token = new_token(24)
        db.execute(
            """
            INSERT INTO password_resets (user_id, token_hash, expires_at)
            VALUES (%s,%s, now() + interval '45 minutes')
            """,
            (user["id"], token_hash(token)),
        )
        audit(Context(user={"id": str(user["id"]), "email": user["email"]}),
              "auth.recovery_requested", "user", str(user["id"]))
    body = {"sent": True, "message": "If that email is registered, a recovery link has been issued."}
    if token and settings.env != "production":
        body["recovery_token"] = token
    return body


@router.post("/recover/confirm")
def recover_confirm(payload: RecoverConfirmIn, response: Response) -> dict[str, Any]:
    row = db.fetch_one(
        "SELECT * FROM password_resets WHERE token_hash = %s", (token_hash(payload.token),)
    )
    if not row or row["used_at"] or row["expires_at"] < db.now():
        raise AppError("reset_invalid", "That recovery link is no longer valid.", 410)
    db.execute(
        "UPDATE users SET password_hash = %s, failed_logins = 0, locked_until = NULL WHERE id = %s",
        (hash_password(payload.password), row["user_id"]),
    )
    db.execute("UPDATE password_resets SET used_at = now() WHERE id = %s", (row["id"],))
    db.execute(
        "UPDATE sessions SET revoked_at = now(), revoke_reason = 'password_reset' WHERE user_id = %s",
        (row["user_id"],),
    )
    _clear_cookies(response)
    return {"reset": True}


@router.get("/sessions")
def list_sessions(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    rows = db.fetch_all(
        """
        SELECT id, issued_at, last_seen_at, ip, user_agent, revoked_at, assurance
          FROM sessions WHERE user_id = %s ORDER BY issued_at DESC LIMIT 20
        """,
        (ctx.user_id,),
    )
    return [
        {
            "id": str(r["id"]),
            "issued_at": r["issued_at"].isoformat(),
            "last_seen_at": r["last_seen_at"].isoformat(),
            "ip": r["ip"],
            "device": r["user_agent"],
            "revoked": bool(r["revoked_at"]),
            "current": str(r["id"]) == ctx["session_id"],
            "assurance": r["assurance"],
        }
        for r in rows
    ]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    db.execute(
        "UPDATE sessions SET revoked_at = now(), revoke_reason = 'user_revoked' WHERE id = %s AND user_id = %s",
        (session_id, ctx.user_id),
    )
    audit(ctx, "auth.session_revoked", "session", session_id)
    return {"revoked": True}
