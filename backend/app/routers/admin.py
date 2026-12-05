"""Administration: workforce, invitations, proxy/consent, rules, content, audit."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, EmailStr, Field

from .. import db
from ..deps import audit, load_context, require_patient, require_staff
from ..errors import AppError, not_found
from ..events import emit_event
from ..security import checksum, new_token, token_hash
from ..services import routing

router = APIRouter(prefix="/v1/admin", tags=["admin"])

ROLES = ["orthodontist", "assistant", "front_desk", "practice_manager"]
CONTENT_STATES = ["draft", "in_review", "approved", "active", "retired", "withdrawn"]


# ------------------------------------------------------------------ workforce
@router.get("/workforce")
def workforce(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("workforce.view")
    members = db.fetch_all(
        """
        SELECT pm.*, u.email, u.full_name, u.last_login_at, u.mfa_enabled,
               COALESCE(array_agg(DISTINCT mr.role) FILTER (WHERE mr.role IS NOT NULL), '{}') AS roles
          FROM practice_memberships pm
          JOIN users u ON u.id = pm.user_id
          LEFT JOIN membership_roles mr ON mr.membership_id = pm.id
         WHERE pm.practice_id = %s AND u.kind = 'staff'
         GROUP BY pm.id, u.email, u.full_name, u.last_login_at, u.mfa_enabled
         ORDER BY u.full_name
        """,
        (ctx.practice_id,),
    )
    invites = db.fetch_all(
        """
        SELECT i.*, u.full_name AS invited_by_name FROM invitations i
          LEFT JOIN users u ON u.id = i.invited_by
         WHERE i.practice_id = %s AND i.used_at IS NULL AND i.revoked_at IS NULL
         ORDER BY i.created_at DESC
        """,
        (ctx.practice_id,),
    )
    can_manage = ctx.can("admin.workforce")
    return {
        "members": [
            {
                "membership_id": str(m["id"]),
                "name": m["full_name"],
                "email": m["email"],
                "status": m["status"],
                "title": m["title"],
                "roles": list(m["roles"] or []),
                "on_call": m["on_call"],
                "training_complete": m["training_complete"],
                "mfa_enabled": m["mfa_enabled"],
                "last_login_at": m["last_login_at"].isoformat() if m["last_login_at"] else None,
            }
            for m in members
        ],
        "invitations": [
            {
                "id": str(i["id"]),
                "email": i["email"],
                "role": i["role"],
                "kind": i["kind"],
                "expires_at": i["expires_at"].isoformat(),
                "created_at": i["created_at"].isoformat(),
                "invited_by": i["invited_by_name"],
            }
            for i in invites
        ],
        "can_manage": can_manage,
    }


class InviteIn(BaseModel):
    email: EmailStr
    role: str = Field(default="assistant")
    full_name: str = ""


@router.post("/workforce/invitations")
def invite_staff(payload: InviteIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.workforce")
    if payload.role not in ROLES:
        raise AppError("invalid_role", "Choose a practice role.", 422)
    existing = db.fetch_one(
        """
        SELECT 1 FROM practice_memberships pm JOIN users u ON u.id = pm.user_id
         WHERE pm.practice_id = %s AND lower(u.email) = lower(%s) AND pm.status = 'active'
        """,
        (ctx.practice_id, payload.email),
    )
    if existing:
        raise AppError("already_member", "That email already has an active membership.", 409)

    token = new_token(24)
    invite = db.insert(
        """
        INSERT INTO invitations (practice_id, email, kind, role, token_hash, invited_by, expires_at)
        VALUES (%s,%s,'staff',%s,%s,%s, now() + interval '7 days') RETURNING *
        """,
        (ctx.practice_id, str(payload.email).lower(), payload.role, token_hash(token), ctx.user_id),
    )
    user = db.fetch_one("SELECT id FROM users WHERE lower(email) = lower(%s)", (payload.email,))
    if not user:
        db.insert(
            "INSERT INTO users (email, full_name, kind, status) VALUES (%s,%s,'staff','invited') RETURNING id",
            (str(payload.email).lower(), payload.full_name or str(payload.email).split("@")[0].title()),
        )
    emit_event(
        practice_id=ctx.practice_id, patient_id=None, event_type="staff_invited",
        summary=f"Invitation issued for {payload.email} ({payload.role})",
        payload={"invitation_id": str(invite["id"]), "role": payload.role},
        visibility="staff", actor_user_id=ctx.user_id, source_type="invitation",
        source_id=str(invite["id"]),
    )
    audit(ctx, "workforce.invited", "invitation", str(invite["id"]),
          metadata={"email": str(payload.email), "role": payload.role})
    return {
        "id": str(invite["id"]),
        "email": invite["email"],
        "role": invite["role"],
        "expires_at": invite["expires_at"].isoformat(),
        "activation_token": token,
        "activation_path": f"/activate-account?token={token}",
    }


class MemberUpdate(BaseModel):
    status: str | None = Field(default=None, pattern="^(active|suspended|terminated)$")
    roles: list[str] | None = None
    on_call: bool | None = None
    training_complete: bool | None = None
    title: str | None = None


@router.patch("/workforce/{membership_id}")
def update_member(membership_id: str, payload: MemberUpdate, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.workforce")
    member = db.fetch_one(
        "SELECT * FROM practice_memberships WHERE id = %s AND practice_id = %s",
        (membership_id, ctx.practice_id),
    )
    if not member:
        raise not_found("membership")
    if payload.status:
        db.execute(
            "UPDATE practice_memberships SET status = %s, updated_at = now() WHERE id = %s",
            (payload.status, membership_id),
        )
        if payload.status in {"suspended", "terminated"}:
            db.execute(
                "UPDATE sessions SET revoked_at = now(), revoke_reason = 'membership_%s' WHERE active_membership_id = %s AND revoked_at IS NULL",
                (payload.status, membership_id),
            )
    if payload.on_call is not None:
        db.execute("UPDATE practice_memberships SET on_call = %s WHERE id = %s",
                   (payload.on_call, membership_id))
    if payload.training_complete is not None:
        db.execute("UPDATE practice_memberships SET training_complete = %s WHERE id = %s",
                   (payload.training_complete, membership_id))
    if payload.title is not None:
        db.execute("UPDATE practice_memberships SET title = %s WHERE id = %s",
                   (payload.title, membership_id))
    if payload.roles is not None:
        if not payload.roles or not set(payload.roles) <= set(ROLES):
            raise AppError("invalid_roles", "Choose at least one valid role.", 422)
        db.execute("DELETE FROM membership_roles WHERE membership_id = %s", (membership_id,))
        for role in sorted(set(payload.roles)):
            db.execute(
                "INSERT INTO membership_roles (membership_id, practice_id, role) VALUES (%s,%s,%s)",
                (membership_id, ctx.practice_id, role),
            )
    roles = [
        r["role"] for r in db.fetch_all(
            "SELECT role FROM membership_roles WHERE membership_id = %s", (membership_id,)
        )
    ]
    audit(ctx, "workforce.updated", "membership", membership_id,
          metadata=payload.model_dump(exclude_none=True))
    return {"membership_id": membership_id, "roles": roles}


class FamilyInviteIn(BaseModel):
    patient_id: str
    email: EmailStr
    relationship: str = "parent"


@router.post("/family-invitations")
def invite_family(payload: FamilyInviteIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.proxy")
    patient = require_patient(ctx, payload.patient_id)
    token = new_token(24)
    invite = db.insert(
        """
        INSERT INTO invitations (practice_id, email, kind, role, patient_id, relationship,
                                 token_hash, invited_by, expires_at)
        VALUES (%s,%s,'family','guardian',%s,%s,%s,%s, now() + interval '14 days') RETURNING *
        """,
        (ctx.practice_id, str(payload.email).lower(), payload.patient_id,
         payload.relationship, token_hash(token), ctx.user_id),
    )
    user = db.fetch_one("SELECT id FROM users WHERE lower(email) = lower(%s)", (payload.email,))
    if not user:
        user = db.insert(
            "INSERT INTO users (email, full_name, kind, status) VALUES (%s,%s,'family','invited') RETURNING id",
            (str(payload.email).lower(), f"{patient['first_name']} family"),
        )
    db.execute(
        """
        INSERT INTO guardian_links (practice_id, patient_id, user_id, relationship, status)
        VALUES (%s,%s,%s,%s,'pending')
        ON CONFLICT (patient_id, user_id) DO NOTHING
        """,
        (ctx.practice_id, payload.patient_id, user["id"], payload.relationship),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=payload.patient_id, event_type="family_invited",
        summary=f"Guardian invitation issued to {payload.email}",
        payload={"invitation_id": str(invite["id"]), "relationship": payload.relationship},
        visibility="both", actor_user_id=ctx.user_id, source_type="invitation",
        source_id=str(invite["id"]),
    )
    audit(ctx, "family.invited", "invitation", str(invite["id"]),
          metadata={"patient_id": payload.patient_id, "email": str(payload.email)})
    return {
        "id": str(invite["id"]),
        "activation_token": token,
        "activation_path": f"/activate-account?token={token}",
        "expires_at": invite["expires_at"].isoformat(),
    }


# ------------------------------------------------------- proxy and consent
@router.get("/proxy-and-consent")
def proxy_and_consent(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.proxy")
    links = db.fetch_all(
        """
        SELECT g.*, u.email, u.full_name, p.first_name, p.last_name
          FROM guardian_links g
          JOIN users u ON u.id = g.user_id
          JOIN patients p ON p.id = g.patient_id
         WHERE g.practice_id = %s ORDER BY g.status, p.last_name
        """,
        (ctx.practice_id,),
    )
    consents = db.fetch_all(
        """
        SELECT c.*, u.email, p.first_name, p.last_name FROM consents c
          LEFT JOIN users u ON u.id = c.user_id
          LEFT JOIN patients p ON p.id = c.patient_id
         WHERE c.practice_id = %s ORDER BY c.granted_at DESC LIMIT 100
        """,
        (ctx.practice_id,),
    )
    pending = [l for l in links if l["status"] == "pending"]
    return {
        "links": [
            {
                "id": str(l["id"]),
                "patient": f"{l['first_name']} {l['last_name']}",
                "patient_id": str(l["patient_id"]),
                "guardian": l["full_name"],
                "email": l["email"],
                "relationship": l["relationship"],
                "scope": l["scope"],
                "status": l["status"],
                "verified_at": l["verified_at"].isoformat() if l["verified_at"] else None,
            }
            for l in links
        ],
        "consents": [
            {
                "id": str(c["id"]),
                "patient": f"{c['first_name']} {c['last_name']}" if c["first_name"] else None,
                "user_email": c["email"],
                "purpose": c["purpose"],
                "version": c["version"],
                "decision": c["decision"],
                "channel": c["channel"],
                "granted_at": c["granted_at"].isoformat(),
                "withdrawn_at": c["withdrawn_at"].isoformat() if c["withdrawn_at"] else None,
            }
            for c in consents
        ],
        "pending_count": len(pending),
    }


@router.post("/proxy/{link_id}/verify")
def verify_proxy(link_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.proxy")
    link = db.fetch_one(
        "SELECT * FROM guardian_links WHERE id = %s AND practice_id = %s", (link_id, ctx.practice_id)
    )
    if not link:
        raise not_found("guardian link")
    db.execute(
        "UPDATE guardian_links SET status = 'verified', verified_at = now(), verified_by = %s WHERE id = %s",
        (ctx.user_id, link_id),
    )
    emit_event(
        practice_id=ctx.practice_id, patient_id=str(link["patient_id"]),
        event_type="proxy_verified", summary="Guardian relationship verified in practice",
        payload={"link_id": link_id}, visibility="staff", actor_user_id=ctx.user_id,
        source_type="guardian_link", source_id=link_id,
    )
    audit(ctx, "proxy.verified", "guardian_link", link_id)
    return {"id": link_id, "status": "verified"}


@router.post("/proxy/{link_id}/revoke")
def revoke_proxy(link_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.proxy")
    link = db.fetch_one(
        "SELECT * FROM guardian_links WHERE id = %s AND practice_id = %s", (link_id, ctx.practice_id)
    )
    if not link:
        raise not_found("guardian link")
    db.execute("UPDATE guardian_links SET status = 'revoked' WHERE id = %s", (link_id,))
    db.execute(
        "UPDATE sessions SET revoked_at = now(), revoke_reason = 'proxy_revoked' WHERE user_id = %s AND revoked_at IS NULL",
        (link["user_id"],),
    )
    audit(ctx, "proxy.revoked", "guardian_link", link_id)
    return {"id": link_id, "status": "revoked"}


# --------------------------------------------------------------------- rules
@router.get("/rules")
def list_rules(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.rules")
    sets = db.fetch_all(
        "SELECT * FROM rule_sets WHERE practice_id = %s ORDER BY created_at", (ctx.practice_id,)
    )
    versions = db.fetch_all(
        """
        SELECT rv.*, u.full_name AS author, a.full_name AS approver
          FROM rule_versions rv
          LEFT JOIN users u ON u.id = rv.author_user_id
          LEFT JOIN users a ON a.id = rv.approver_user_id
         WHERE rv.practice_id = %s ORDER BY rv.rule_set_id, rv.version DESC
        """,
        (ctx.practice_id,),
    )
    by_set: dict[str, list[dict[str, Any]]] = {}
    for v in versions:
        by_set.setdefault(str(v["rule_set_id"]), []).append(
            {
                "id": str(v["id"]),
                "version": v["version"],
                "state": v["state"],
                "checksum": v["checksum"][:12],
                "tests_passed": v["tests_passed"],
                "author": v["author"],
                "approver": v["approver"],
                "approved_at": v["approved_at"].isoformat() if v["approved_at"] else None,
                "activated_at": v["activated_at"].isoformat() if v["activated_at"] else None,
                "definition": db.as_json(v["definition"]),
            }
        )
    return {
        "rule_sets": [
            {"id": str(s["id"]), "name": s["name"], "versions": by_set.get(str(s["id"]), [])}
            for s in sets
        ],
        "allowed_facts": sorted(routing.ALLOWED_FACTS),
        "allowed_operators": sorted(routing.ALLOWED_OPERATORS),
        "default_definition": routing.DEFAULT_DEFINITION,
    }


class RuleSetIn(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    definition: dict[str, Any] | None = None


@router.post("/rules")
def create_rule_set(payload: RuleSetIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.rules")
    definition = payload.definition or routing.DEFAULT_DEFINITION
    routing.validate(definition)
    existing = db.fetch_one(
        "SELECT 1 FROM rule_sets WHERE practice_id = %s AND name = %s", (ctx.practice_id, payload.name)
    )
    if existing:
        raise AppError("duplicate_rule_set", "A rule set with that name already exists.", 409)
    rule_set = db.insert(
        "INSERT INTO rule_sets (practice_id, name) VALUES (%s,%s) RETURNING *",
        (ctx.practice_id, payload.name),
    )
    version = db.insert(
        """
        INSERT INTO rule_versions (rule_set_id, practice_id, version, definition, checksum, author_user_id)
        VALUES (%s,%s,1,%s,%s,%s) RETURNING *
        """,
        (rule_set["id"], ctx.practice_id, json.dumps(definition),
         routing.definition_checksum(definition), ctx.user_id),
    )
    audit(ctx, "rules.set_created", "rule_set", str(rule_set["id"]))
    return {"rule_set_id": str(rule_set["id"]), "version_id": str(version["id"])}


class RuleVersionIn(BaseModel):
    definition: dict[str, Any]


@router.post("/rules/{rule_set_id}/versions")
def add_rule_version(rule_set_id: str, payload: RuleVersionIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.rules")
    rule_set = db.fetch_one(
        "SELECT * FROM rule_sets WHERE id = %s AND practice_id = %s", (rule_set_id, ctx.practice_id)
    )
    if not rule_set:
        raise not_found("rule set")
    routing.validate(payload.definition)
    next_version = int(db.fetch_value(
        "SELECT COALESCE(max(version),0) + 1 FROM rule_versions WHERE rule_set_id = %s", (rule_set_id,)
    ))
    version = db.insert(
        """
        INSERT INTO rule_versions (rule_set_id, practice_id, version, definition, checksum, author_user_id)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (rule_set_id, ctx.practice_id, next_version, json.dumps(payload.definition),
         routing.definition_checksum(payload.definition), ctx.user_id),
    )
    audit(ctx, "rules.version_created", "rule_version", str(version["id"]),
          metadata={"version": next_version})
    return {"version_id": str(version["id"]), "version": next_version, "state": version["state"]}


@router.post("/rules/versions/{version_id}/simulate")
def simulate_rule(version_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.rules")
    version = db.fetch_one(
        "SELECT * FROM rule_versions WHERE id = %s AND practice_id = %s", (version_id, ctx.practice_id)
    )
    if not version:
        raise not_found("rule version")
    definition = db.as_json(version["definition"])
    results = routing.simulate(definition, routing.golden_fixtures())
    passed = all(r["route"].get("urgency") in {"routine", "soon", "urgent"} for r in results)
    db.execute("UPDATE rule_versions SET tests_passed = %s WHERE id = %s", (passed, version_id))
    audit(ctx, "rules.simulated", "rule_version", version_id, metadata={"passed": passed})
    return {"passed": passed, "results": results}


class StateChangeIn(BaseModel):
    note: str | None = None


@router.post("/rules/versions/{version_id}/{action}")
def rule_action(version_id: str, action: str, payload: StateChangeIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.rules")
    if action not in {"submit", "approve", "activate", "retire"}:
        raise AppError("unknown_action", "Unknown rule action.", 422)
    version = db.fetch_one(
        "SELECT * FROM rule_versions WHERE id = %s AND practice_id = %s", (version_id, ctx.practice_id)
    )
    if not version:
        raise not_found("rule version")

    if action == "submit":
        if version["state"] != "draft":
            raise AppError("invalid_state", "Only a draft can be submitted.", 409)
        if not version["tests_passed"]:
            raise AppError("tests_required", "Run the golden-route tests before submitting.", 409)
        db.execute("UPDATE rule_versions SET state = 'in_review' WHERE id = %s", (version_id,))
    elif action == "approve":
        if version["state"] != "in_review":
            raise AppError("invalid_state", "Only a version in review can be approved.", 409)
        if "orthodontist" not in ctx.roles:
            raise AppError("approver_forbidden", "A practice orthodontist must approve routing.", 403)
        if str(version["author_user_id"]) == ctx.user_id:
            raise AppError("self_approval", "The author cannot approve their own rule version.", 403)
        db.execute(
            "UPDATE rule_versions SET state = 'approved', approver_user_id = %s, approved_at = now() WHERE id = %s",
            (ctx.user_id, version_id),
        )
    elif action == "activate":
        if version["state"] != "approved":
            raise AppError("invalid_state", "Only an approved version can be activated.", 409)
        db.execute(
            """
            UPDATE rule_versions SET state = 'retired', retired_at = now()
             WHERE practice_id = %s AND state = 'active' AND id <> %s
            """,
            (ctx.practice_id, version_id),
        )
        db.execute(
            "UPDATE rule_versions SET state = 'active', activated_at = now() WHERE id = %s",
            (version_id,),
        )
    else:  # retire
        db.execute(
            "UPDATE rule_versions SET state = 'retired', retired_at = now() WHERE id = %s",
            (version_id,),
        )
    updated = db.fetch_one("SELECT state FROM rule_versions WHERE id = %s", (version_id,))
    audit(ctx, f"rules.{action}", "rule_version", version_id, metadata={"note": payload.note})
    return {"id": version_id, "state": updated["state"]}


# ------------------------------------------------------------------- content
@router.get("/content")
def list_content(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.content")
    items = db.fetch_all(
        "SELECT * FROM content_items WHERE practice_id = %s ORDER BY kind, title", (ctx.practice_id,)
    )
    versions = db.fetch_all(
        """
        SELECT cv.*, u.full_name AS author, a.full_name AS approver
          FROM content_versions cv
          LEFT JOIN users u ON u.id = cv.author_user_id
          LEFT JOIN users a ON a.id = cv.approver_user_id
         WHERE cv.practice_id = %s ORDER BY cv.item_id, cv.version DESC
        """,
        (ctx.practice_id,),
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for v in versions:
        grouped.setdefault(str(v["item_id"]), []).append(
            {
                "id": str(v["id"]),
                "version": v["version"],
                "state": v["state"],
                "checksum": v["checksum"][:12],
                "body": v["body"],
                "author": v["author"],
                "approver": v["approver"],
                "approved_at": v["approved_at"].isoformat() if v["approved_at"] else None,
                "activated_at": v["activated_at"].isoformat() if v["activated_at"] else None,
                "withdrawn_at": v["withdrawn_at"].isoformat() if v["withdrawn_at"] else None,
                "withdrawal_reason": v["withdrawal_reason"],
            }
        )
    return {
        "items": [
            {
                "id": str(i["id"]),
                "slug": i["slug"],
                "title": i["title"],
                "kind": i["kind"],
                "versions": grouped.get(str(i["id"]), []),
            }
            for i in items
        ]
    }


class ContentItemIn(BaseModel):
    slug: str = Field(min_length=3, max_length=60, pattern="^[a-z0-9-]+$")
    title: str = Field(min_length=3, max_length=120)
    kind: str = "instruction"
    body: str = Field(min_length=10)


@router.post("/content/items")
def create_content_item(payload: ContentItemIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.content")
    exists = db.fetch_one(
        "SELECT 1 FROM content_items WHERE practice_id = %s AND slug = %s",
        (ctx.practice_id, payload.slug),
    )
    if exists:
        raise AppError("duplicate_slug", "That slug already exists.", 409)
    item = db.insert(
        "INSERT INTO content_items (practice_id, slug, kind, title) VALUES (%s,%s,%s,%s) RETURNING *",
        (ctx.practice_id, payload.slug, payload.kind, payload.title),
    )
    version = db.insert(
        """
        INSERT INTO content_versions (item_id, practice_id, version, body, checksum, author_user_id)
        VALUES (%s,%s,1,%s,%s,%s) RETURNING *
        """,
        (item["id"], ctx.practice_id, payload.body, checksum(payload.body), ctx.user_id),
    )
    audit(ctx, "content.item_created", "content_item", str(item["id"]))
    return {"item_id": str(item["id"]), "version_id": str(version["id"])}


class ContentVersionIn(BaseModel):
    body: str = Field(min_length=10)


@router.post("/content/items/{item_id}/versions")
def add_content_version(item_id: str, payload: ContentVersionIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.content")
    item = db.fetch_one(
        "SELECT * FROM content_items WHERE id = %s AND practice_id = %s", (item_id, ctx.practice_id)
    )
    if not item:
        raise not_found("content item")
    next_version = int(db.fetch_value(
        "SELECT COALESCE(max(version),0) + 1 FROM content_versions WHERE item_id = %s", (item_id,)
    ))
    version = db.insert(
        """
        INSERT INTO content_versions (item_id, practice_id, version, body, checksum, author_user_id)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (item_id, ctx.practice_id, next_version, payload.body, checksum(payload.body), ctx.user_id),
    )
    audit(ctx, "content.version_created", "content_version", str(version["id"]))
    return {"version_id": str(version["id"]), "version": next_version}


@router.post("/content/versions/{version_id}/{action}")
def content_action(version_id: str, action: str, payload: StateChangeIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.content")
    if action not in {"submit", "approve", "activate", "retire", "withdraw"}:
        raise AppError("unknown_action", "Unknown content action.", 422)
    version = db.fetch_one(
        "SELECT * FROM content_versions WHERE id = %s AND practice_id = %s",
        (version_id, ctx.practice_id),
    )
    if not version:
        raise not_found("content version")

    if action == "submit":
        if version["state"] != "draft":
            raise AppError("invalid_state", "Only a draft can be submitted for review.", 409)
        db.execute("UPDATE content_versions SET state = 'in_review' WHERE id = %s", (version_id,))
    elif action == "approve":
        if version["state"] != "in_review":
            raise AppError("invalid_state", "Only a version in review can be approved.", 409)
        if not ({"orthodontist", "practice_manager"} & set(ctx.roles)):
            raise AppError("approver_forbidden", "A clinical or practice approver is required.", 403)
        if str(version["author_user_id"]) == ctx.user_id:
            raise AppError("self_approval", "The author cannot approve their own content.", 403)
        db.execute(
            "UPDATE content_versions SET state = 'approved', approver_user_id = %s, approved_at = now() WHERE id = %s",
            (ctx.user_id, version_id),
        )
    elif action == "activate":
        if version["state"] != "approved":
            raise AppError("invalid_state", "Only approved content can be activated.", 409)
        db.execute(
            "UPDATE content_versions SET state = 'retired', retired_at = now() WHERE item_id = %s AND state = 'active'",
            (version["item_id"],),
        )
        db.execute(
            "UPDATE content_versions SET state = 'active', activated_at = now() WHERE id = %s",
            (version_id,),
        )
    elif action == "retire":
        db.execute(
            "UPDATE content_versions SET state = 'retired', retired_at = now() WHERE id = %s",
            (version_id,),
        )
    else:  # withdraw for safety
        db.execute(
            """
            UPDATE content_versions SET state = 'withdrawn', withdrawn_at = now(), withdrawal_reason = %s
             WHERE id = %s
            """,
            (payload.note or "Safety withdrawal", version_id),
        )
    updated = db.fetch_one("SELECT state FROM content_versions WHERE id = %s", (version_id,))
    audit(ctx, f"content.{action}", "content_version", version_id, metadata={"note": payload.note})
    return {"id": version_id, "state": updated["state"]}


# --------------------------------------------------------------- readiness
@router.get("/practice-readiness")
def readiness(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.readiness")
    practice = ctx["practice"]
    checks = []

    def check(key: str, label: str, ok: bool, detail: str, owner: str, fix_to: str | None = None) -> None:
        checks.append(
            {"key": key, "label": label, "ok": bool(ok), "detail": detail,
             "owner": owner, "fix_to": fix_to}
        )

    staff = db.fetch_value(
        "SELECT count(*) FROM practice_memberships pm JOIN users u ON u.id = pm.user_id WHERE pm.practice_id = %s AND u.kind='staff' AND pm.status='active'",
        (ctx.practice_id,),
    )
    consultants = db.fetch_value(
        """
        SELECT count(DISTINCT pm.id) FROM practice_memberships pm
          JOIN membership_roles mr ON mr.membership_id = pm.id
         WHERE pm.practice_id = %s AND pm.status='active' AND mr.role IN ('orthodontist','assistant')
        """,
        (ctx.practice_id,),
    )
    active_rules = db.fetch_value(
        "SELECT count(*) FROM rule_versions WHERE practice_id = %s AND state='active'", (ctx.practice_id,)
    )
    active_content = db.fetch_value(
        "SELECT count(*) FROM content_versions WHERE practice_id = %s AND state='active'", (ctx.practice_id,)
    )
    pending_proxy = db.fetch_value(
        "SELECT count(*) FROM guardian_links WHERE practice_id = %s AND status='pending'", (ctx.practice_id,)
    )
    mfa_count = db.fetch_value(
        """
        SELECT count(*) FROM practice_memberships pm JOIN users u ON u.id = pm.user_id
         WHERE pm.practice_id = %s AND pm.status='active' AND u.mfa_enabled
        """,
        (ctx.practice_id,),
    )
    imports_ok = db.fetch_value(
        "SELECT count(*) FROM imports WHERE practice_id = %s AND state='committed'", (ctx.practice_id,)
    )
    check("phone", "Practice phone number published", bool(practice and practice.get("phone")),
          practice.get("phone") if practice else "not set", "practice_manager")
    check("emergency", "Emergency route text approved", bool(practice and practice.get("emergency_text")),
          "safe-route banner copy", "orthodontist")
    check("roster", "Clinical roster live", consultants >= 2,
          f"{consultants} clinical members", "practice_manager")
    check("training", "Staff training recorded", db.fetch_value(
        "SELECT count(*) > 0 FROM practice_memberships WHERE practice_id = %s AND training_complete",
        (ctx.practice_id,)) is True,
        "training attestations", "practice_manager")
    check("rules", "Routing rule set active", active_rules > 0, f"{active_rules} active version", "orthodontist",
          "/admin/rules")
    check("content", "Approved instruction library active", active_content >= 3,
          f"{active_content} active instructions", "orthodontist", "/admin/content")
    check("proxy", "No unverified guardian links", pending_proxy == 0,
          f"{pending_proxy} pending", "admin", "/admin/proxy")
    check("mfa", "Clinicians enrolled in MFA", mfa_count > 0, f"{mfa_count} enrolled", "practice_manager",
          "/admin/workforce")
    check("import", "PMS mapping rehearsed", imports_ok > 0, f"{imports_ok} committed packages", "front_desk",
          "/staff/imports")
    check("staff", "Minimum staff active", staff >= 4, f"{staff} active staff", "practice_manager",
          "/admin/workforce")

    gates = [
        {"gate": "G1", "label": "Architecture and contracts frozen", "met": active_rules > 0 and active_content > 0},
        {"gate": "G2", "label": "Human-reviewed core loop proven", "met": db.fetch_value(
            "SELECT count(*) FROM cards WHERE practice_id = %s AND state='closed' AND result_code IS NOT NULL",
            (ctx.practice_id,)) > 0},
        {"gate": "G3", "label": "Release candidate frozen", "met": all(c["ok"] for c in checks)},
        {"gate": "G4", "label": "Independent assurance passed", "met": False},
        {"gate": "G5", "label": "Site activation approved", "met": False},
    ]
    return {
        "practice": {
            "name": practice["name"] if practice else None,
            "timezone": practice["timezone"] if practice else None,
            "phone": practice["phone"] if practice else None,
            "emergency_text": practice["emergency_text"] if practice else None,
            "quiet_hours": f"{practice['quiet_start']}–{practice['quiet_end']}" if practice else None,
        },
        "checks": checks,
        "checks_passed": sum(1 for c in checks if c["ok"]),
        "checks_total": len(checks),
        "gates": gates,
    }


# --------------------------------------------------------------------- audit
@router.get("/audit")
def audit_log(
    request: Request,
    limit: int = Query(default=100, le=500),
    action: str | None = None,
    actor: str | None = None,
) -> list[dict[str, Any]]:
    ctx = load_context(request)
    ctx.require("admin.audit")
    clauses = ["practice_id = %s"]
    params: list[Any] = [ctx.practice_id]
    if action:
        clauses.append("action ILIKE %s")
        params.append(f"%{action}%")
    if actor:
        clauses.append("actor_email ILIKE %s")
        params.append(f"%{actor}%")
    rows = db.fetch_all(
        f"""
        SELECT * FROM audit_entries WHERE {' AND '.join(clauses)}
         ORDER BY created_at DESC LIMIT %s
        """,
        (*params, limit),
    )
    return [
        {
            "id": str(r["id"]),
            "action": r["action"],
            "resource_type": r["resource_type"],
            "resource_id": r["resource_id"],
            "actor": r["actor_email"],
            "outcome": r["outcome"],
            "metadata": db.as_json(r["metadata"]),
            "at": r["created_at"].isoformat(),
            "ip": r["ip"],
        }
        for r in rows
    ]


@router.get("/audit/summary")
def audit_summary(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.audit")
    rows = db.fetch_all(
        """
        SELECT action, count(*) AS n FROM audit_entries
         WHERE practice_id = %s AND created_at > now() - interval '30 days'
         GROUP BY action ORDER BY n DESC LIMIT 25
        """,
        (ctx.practice_id,),
    )
    denials = db.fetch_value(
        "SELECT count(*) FROM audit_entries WHERE practice_id = %s AND outcome = 'deny' AND created_at > now() - interval '30 days'",
        (ctx.practice_id,),
    )
    return {"actions": [{"action": r["action"], "count": r["n"]} for r in rows],
            "denied_30d": denials}


# ------------------------------------------------------------- support grants
@router.get("/support-grants")
def support_grants(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    ctx.require("admin.support")
    rows = db.fetch_all(
        """
        SELECT sg.*, u.full_name AS granted_by_name FROM support_grants sg
          LEFT JOIN users u ON u.id = sg.granted_by
         WHERE sg.practice_id = %s ORDER BY sg.starts_at DESC
        """,
        (ctx.practice_id,),
    )
    now = db.now()
    return [
        {
            "id": str(r["id"]),
            "subject_email": r["subject_email"],
            "scope": r["scope"],
            "ticket_ref": r["ticket_ref"],
            "reason": r["reason"],
            "starts_at": r["starts_at"].isoformat(),
            "expires_at": r["expires_at"].isoformat(),
            "active": r["expires_at"] > now and not r["revoked_at"],
            "granted_by": r["granted_by_name"],
        }
        for r in rows
    ]


class GrantIn(BaseModel):
    subject_email: EmailStr
    scope: str = Field(min_length=3, max_length=200)
    ticket_ref: str = Field(min_length=3, max_length=40)
    reason: str = ""
    hours: int = Field(default=24, ge=1, le=168)


@router.post("/support-grants")
def create_grant(payload: GrantIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.support")
    row = db.insert(
        """
        INSERT INTO support_grants (practice_id, subject_email, granted_by, scope, ticket_ref, reason, expires_at)
        VALUES (%s,%s,%s,%s,%s,%s, now() + (%s || ' hours')::interval) RETURNING *
        """,
        (ctx.practice_id, str(payload.subject_email), ctx.user_id, payload.scope,
         payload.ticket_ref, payload.reason, str(payload.hours)),
    )
    audit(ctx, "support.granted", "support_grant", str(row["id"]),
          metadata={"scope": payload.scope, "ticket": payload.ticket_ref})
    return {"id": str(row["id"]), "expires_at": row["expires_at"].isoformat()}


@router.delete("/support-grants/{grant_id}")
def revoke_grant(grant_id: str, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.support")
    db.execute(
        "UPDATE support_grants SET revoked_at = now() WHERE id = %s AND practice_id = %s",
        (grant_id, ctx.practice_id),
    )
    audit(ctx, "support.revoked", "support_grant", grant_id)
    return {"revoked": True}


# ------------------------------------------------------------- record exports
@router.get("/exports")
def list_exports(request: Request) -> list[dict[str, Any]]:
    ctx = load_context(request)
    ctx.require("admin.exports")
    rows = db.fetch_all(
        """
        SELECT re.*, p.first_name, p.last_name, u.full_name AS requested_by_name
          FROM record_exports re
          LEFT JOIN patients p ON p.id = re.patient_id
          LEFT JOIN users u ON u.id = re.requested_by
         WHERE re.practice_id = %s ORDER BY re.created_at DESC LIMIT 50
        """,
        (ctx.practice_id,),
    )
    return [
        {
            "id": str(r["id"]),
            "patient": f"{r['first_name']} {r['last_name']}" if r["first_name"] else "Practice-wide",
            "scope": r["scope"],
            "state": r["state"],
            "created_at": r["created_at"].isoformat(),
            "expires_at": r["expires_at"].isoformat(),
            "checksum": r["checksum"][:16] if r["checksum"] else None,
            "requested_by": r["requested_by_name"],
        }
        for r in rows
    ]


class ExportIn(BaseModel):
    patient_id: str
    scope: str = "full_record"


@router.post("/exports")
def create_export(payload: ExportIn, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.exports")
    require_patient(ctx, payload.patient_id)
    events = db.fetch_all(
        "SELECT id, event_type, summary, recorded_at FROM care_events WHERE patient_id = %s ORDER BY sequence_no",
        (payload.patient_id,),
    )
    manifest = json.dumps(
        [{"id": str(e["id"]), "type": e["event_type"], "at": e["recorded_at"].isoformat()} for e in events],
        sort_keys=True,
    )
    row = db.insert(
        """
        INSERT INTO record_exports (practice_id, patient_id, requested_by, scope, expires_at, checksum)
        VALUES (%s,%s,%s,%s, now() + interval '7 days', %s) RETURNING *
        """,
        (ctx.practice_id, payload.patient_id, ctx.user_id, payload.scope, checksum(manifest)),
    )
    audit(ctx, "export.created", "record_export", str(row["id"]),
          metadata={"patient_id": payload.patient_id, "events": len(events)})
    return {
        "id": str(row["id"]),
        "events": len(events),
        "checksum": row["checksum"],
        "expires_at": row["expires_at"].isoformat(),
        "manifest": [{"id": str(e["id"]), "type": e["event_type"], "summary": e["summary"],
                      "at": e["recorded_at"].isoformat()} for e in events],
    }


# ------------------------------------------------------------ practice settings
@router.get("/practice")
def get_practice(request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.readiness")
    p = ctx["practice"]
    return {
        "id": str(p["id"]),
        "name": p["name"],
        "timezone": p["timezone"],
        "phone": p["phone"],
        "address": p["address"],
        "emergency_text": p["emergency_text"],
        "quiet_start": p["quiet_start"].strftime("%H:%M"),
        "quiet_end": p["quiet_end"].strftime("%H:%M"),
        "booking_horizon_days": p["booking_horizon_days"],
        "settings": db.as_json(p["settings"]),
    }


class PracticeUpdate(BaseModel):
    name: str | None = None
    phone: str | None = None
    address: str | None = None
    emergency_text: str | None = None
    quiet_start: str | None = Field(default=None, pattern="^\\d{2}:\\d{2}$")
    quiet_end: str | None = Field(default=None, pattern="^\\d{2}:\\d{2}$")
    booking_horizon_days: int | None = Field(default=None, ge=7, le=180)


@router.patch("/practice")
def update_practice(payload: PracticeUpdate, request: Request) -> dict[str, Any]:
    ctx = load_context(request)
    ctx.require("admin.readiness")
    fields = payload.model_dump(exclude_none=True)
    if not fields:
        return get_practice(request)
    sets, params = [], []
    for key, value in fields.items():
        sets.append(f"{key} = %s")
        params.append(value)
    params.append(ctx.practice_id)
    db.execute(
        f"UPDATE practices SET {', '.join(sets)}, updated_at = now() WHERE id = %s", params
    )
    audit(ctx, "practice.updated", "practice", ctx.practice_id, metadata=fields)
    return get_practice(request)


@router.get("/overview")
def admin_overview(request: Request) -> dict[str, Any]:
    """Compact admin landing: counts that matter to a practice manager."""
    ctx = load_context(request)
    require_staff(ctx)
    pid = ctx.practice_id
    tz = (ctx.get("practice") or {}).get("timezone") or "UTC"
    return {
        "patients": db.fetch_value("SELECT count(*) FROM patients WHERE practice_id = %s AND status='active'", (pid,)),
        "appointments_today": db.fetch_value(
            """
            SELECT count(*) FROM appointments
             WHERE practice_id = %s AND (starts_at AT TIME ZONE %s)::date = (now() AT TIME ZONE %s)::date
            """,
            (pid, tz, tz),
        ),
        "open_cards": db.fetch_value(
            "SELECT count(*) FROM cards WHERE practice_id = %s AND state NOT IN ('closed','cancelled')", (pid,)),
        "overdue_cards": db.fetch_value(
            "SELECT count(*) FROM cards WHERE practice_id = %s AND state NOT IN ('closed','cancelled') AND due_at < now()", (pid,)),
        "new_reports": db.fetch_value(
            "SELECT count(*) FROM problem_reports WHERE practice_id = %s AND status='new'", (pid,)),
        "pending_promises": db.fetch_value(
            "SELECT count(*) FROM promises WHERE practice_id = %s AND state IN ('open','missed','escalated')", (pid,)),
        "recent_activity": [
            {
                "summary": r["summary"],
                "at": r["recorded_at"].isoformat(),
                "type": r["event_type"],
            }
            for r in db.fetch_all(
                "SELECT summary, recorded_at, event_type FROM care_events WHERE practice_id = %s ORDER BY recorded_at DESC LIMIT 8",
                (pid,),
            )
        ],
    }
