"""Request context: sessions, role checks, patient-scope enforcement."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Request

from . import db
from .config import settings
from .errors import AppError, forbidden, unauthorised
from .security import token_hash

SESSION_COOKIE = "lr_session"
CSRF_COOKIE = "lr_csrf"

# Capability matrix per practice role (server-side source of truth).
CAPABILITIES: dict[str, set[str]] = {
    "orthodontist": {
        "clinical.view", "clinical.capture", "clinical.sign", "triage", "cards.view",
        "cards.act", "ops.view", "metrics.view", "frontdesk.manage", "import.run",
        "admin.rules", "admin.content", "admin.audit", "admin.exports", "admin.readiness",
        "admin.proxy", "workforce.view",
        # Phase 2 extension
        "owner.value.read", "scheduling.read", "scheduling.write",
        "retention.read", "retention.write", "retention.review", "admin.referrals",
        "badge.manage", "protocols.read", "protocols.write", "competency.read",
    },
    "assistant": {
        "clinical.view", "clinical.capture", "cards.view", "cards.act", "ops.view",
        "frontdesk.manage", "import.run",
        # Phase 2 extension
        "scheduling.read", "retention.read", "retention.review",
        "protocols.read", "competency.read",
    },
    "front_desk": {
        "cards.view", "cards.act", "frontdesk.manage", "import.run", "ops.view",
        "clinical.limited", "workforce.view",
        # Phase 2 extension
        "scheduling.read", "scheduling.write", "retention.read", "retention.write",
        "protocols.read",
    },
    "practice_manager": {
        "cards.view", "cards.act", "ops.view", "metrics.view", "frontdesk.manage",
        "import.run", "admin.workforce", "admin.rules", "admin.content", "admin.audit",
        "admin.exports", "admin.readiness", "admin.proxy", "admin.support", "workforce.view",
        "clinical.limited",
        # Phase 2 extension
        "owner.value.read", "owner.value.write", "scheduling.read", "scheduling.write",
        "retention.read", "retention.write", "retention.review", "admin.referrals",
        "badge.manage", "protocols.read", "protocols.write", "competency.read",
    },
    "guardian": {"family.view", "family.report", "family.share", "family.retention"},
    "patient": {"family.view", "family.report", "family.share", "family.retention"},
    "admin": {
        "admin.workforce", "admin.rules", "admin.content", "admin.audit", "admin.exports",
        "admin.readiness", "admin.proxy", "admin.support", "workforce.view", "ops.view",
        "metrics.view",
        # Phase 2 extension
        "owner.value.read", "owner.value.write", "badge.manage",
        "protocols.read", "protocols.write", "competency.read", "admin.referrals",
        "scheduling.read", "scheduling.write",
        "retention.read", "retention.write", "retention.review",
    },
}

STAFF_ROLES = {"orthodontist", "assistant", "front_desk", "practice_manager", "admin"}
PRIVILEGED_ROLES = {"orthodontist", "practice_manager", "admin"}


class Context(dict):
    """Request context (dict for easy JSON use) with helpers."""

    @property
    def user_id(self) -> str:
        return str(self["user"]["id"])

    @property
    def practice_id(self) -> str:
        return str(self["practice_id"])

    @property
    def roles(self) -> list[str]:
        return list(self["roles"])

    @property
    def is_family(self) -> bool:
        return self["user"]["kind"] == "family"

    def can(self, capability: str) -> bool:
        return any(capability in CAPABILITIES.get(role, set()) for role in self.roles)

    def require(self, capability: str) -> None:
        if not self.can(capability):
            raise forbidden("Your role does not include this action.")


def session_token(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        return token
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def _session_row(token: str) -> dict[str, Any] | None:
    """Everything a request needs about its session, in one round trip.

    Against a remote database each round trip is hundreds of milliseconds, so
    session, user, membership, roles and practice are fetched together instead
    of in five separate queries.
    """
    return db.fetch_one(
        """
        SELECT s.*, u.email, u.full_name, u.kind, u.status AS user_status, u.mfa_enabled,
               pm.status AS membership_status, pm.title AS membership_title,
               pm.on_call, pm.training_complete,
               p.name AS practice_name, p.timezone AS practice_timezone,
               p.phone AS practice_phone, p.emergency_text AS practice_emergency,
               p.quiet_start AS practice_quiet_start, p.quiet_end AS practice_quiet_end,
               p.address AS practice_address, p.booking_horizon_days AS practice_horizon,
               p.settings AS practice_settings, p.status AS practice_status,
               COALESCE(array_agg(DISTINCT mr.role) FILTER (WHERE mr.role IS NOT NULL), '{}') AS roles
          FROM sessions s
          JOIN users u ON u.id = s.user_id
          LEFT JOIN practice_memberships pm ON pm.id = s.active_membership_id
          LEFT JOIN practices p ON p.id = s.active_practice_id
          LEFT JOIN membership_roles mr ON mr.membership_id = pm.id
         WHERE s.token_hash = %s AND s.revoked_at IS NULL
         GROUP BY s.id, u.id, pm.id, p.id
        """,
        (token_hash(token),),
    )


def load_context(request: Request, *, allow_mfa_pending: bool = False) -> Context:
    token = session_token(request)
    if not token:
        raise unauthorised()
    row = _session_row(token)
    if not row:
        raise unauthorised("Your session has ended. Please sign in again.")

    now = db.now()
    if row["absolute_expires_at"] <= now or row["idle_expires_at"] <= now:
        raise unauthorised("Your session expired. Please sign in again.")
    if row["user_status"] != "active":
        raise unauthorised("This account is not active.")
    if row["mfa_pending"] and not allow_mfa_pending:
        raise AppError("mfa_required", "Enter your verification code to continue.", 401)

    # Slide the idle window, but only once a minute: this write is not worth a
    # round trip on every single request.
    if (row["idle_expires_at"] - now).total_seconds() < (settings.idle_minutes * 60) - 60:
        db.execute(
            """
            UPDATE sessions
               SET last_seen_at = now(),
                   idle_expires_at = least(absolute_expires_at, now() + (%s || ' minutes')::interval)
             WHERE id = %s
            """,
            (str(settings.idle_minutes), row["id"]),
        )

    active_practice = row["active_practice_id"]
    membership = None
    practice = None
    roles: list[str] = list(row["roles"] or [])

    if active_practice:
        if row["membership_status"] and row["membership_status"] != "active":
            raise forbidden("Your practice membership is not active.")
        if row["active_membership_id"]:
            membership = {
                "id": row["active_membership_id"],
                "practice_id": active_practice,
                "user_id": row["user_id"],
                "status": row["membership_status"],
                "title": row["membership_title"],
                "on_call": row["on_call"],
                "training_complete": row["training_complete"],
            }
        practice = {
            "id": active_practice,
            "name": row["practice_name"],
            "timezone": row["practice_timezone"],
            "phone": row["practice_phone"],
            "address": row["practice_address"],
            "emergency_text": row["practice_emergency"],
            "quiet_start": row["practice_quiet_start"],
            "quiet_end": row["practice_quiet_end"],
            "booking_horizon_days": row["practice_horizon"],
            "settings": db.as_json(row["practice_settings"]) or {},
            "status": row["practice_status"],
        }

    return Context(
        {
            "session_id": str(row["id"]),
            "assurance": row["assurance"],
            "user": {
                "id": str(row["user_id"]),
                "email": row["email"],
                "full_name": row["full_name"],
                "kind": row["kind"],
                "mfa_enabled": row["mfa_enabled"],
            },
            "practice_id": str(active_practice) if active_practice else None,
            "practice": practice,
            "membership": membership,
            "membership_id": str(row["active_membership_id"]) if row["active_membership_id"] else None,
            "roles": roles,
        }
    )


def context_optional(request: Request) -> Context | None:
    try:
        return load_context(request)
    except AppError:
        return None


def role_holder(ctx: Context) -> str | None:
    for role in ("orthodontist", "practice_manager", "assistant", "front_desk", "admin"):
        if role in ctx.roles:
            return role
    return None


def patient_visible(ctx: Context, patient_row: dict[str, Any]) -> bool:
    if str(patient_row["practice_id"]) != ctx.practice_id:
        return False
    if ctx.is_family:
        link = db.fetch_one(
            """
            SELECT 1 FROM guardian_links
             WHERE patient_id = %s AND user_id = %s AND status = 'verified'
            """,
            (patient_row["id"], ctx.user_id),
        )
        return bool(link)
    return any(role in STAFF_ROLES for role in ctx.roles)


def require_patient(ctx: Context, patient_id: str) -> dict[str, Any]:
    row = db.fetch_one("SELECT * FROM patients WHERE id = %s", (patient_id,))
    if not row:
        from .errors import not_found
        raise not_found("patient")
    if not patient_visible(ctx, row):
        raise forbidden("This patient is not in your care circle.")
    return row


def require_staff(ctx: Context) -> None:
    if ctx.is_family or not any(role in STAFF_ROLES for role in ctx.roles):
        raise forbidden("Staff access required.")


def require_practice_settings(ctx: Context) -> dict[str, Any]:
    if not ctx.get("practice"):
        raise AppError("practice_required", "Select a practice to continue.", 409)
    return ctx["practice"]


# --------------------------------------------------------------- entitlements
def enabled_features(practice_id: str) -> set[str]:
    rows = db.fetch_all(
        """
        SELECT feature_key FROM practice_features
         WHERE practice_id = %s AND (expires_at IS NULL OR expires_at > now())
        """,
        (practice_id,),
    )
    return {r["feature_key"] for r in rows}


def require_feature(ctx: Context, key: str) -> None:
    """Absent entitlement returns 404, so a practice cannot enumerate what it lacks."""
    if key not in enabled_features(ctx.practice_id):
        raise AppError("not_found", "The record could not be found.", 404)


def audit(
    ctx: Context | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    *,
    outcome: str = "allow",
    metadata: dict[str, Any] | None = None,
    practice_id: str | None = None,
    ip: str | None = None,
) -> None:
    db.execute(
        """
        INSERT INTO audit_entries
            (practice_id, actor_user_id, actor_email, action, resource_type, resource_id,
             outcome, metadata, ip)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            practice_id or (ctx.get("practice_id") if ctx else None),
            (ctx.get("user") or {}).get("id") if ctx else None,
            (ctx.get("user") or {}).get("email") if ctx else None,
            action,
            resource_type,
            str(resource_id) if resource_id else None,
            outcome,
            db_json(metadata or {}),
            ip,
        ),
    )


def db_json(value: Any) -> str:
    import json

    return json.dumps(value, default=str)
