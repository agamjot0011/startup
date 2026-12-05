"""Deterministic routing engine.

No model, no scoring, no inference: a versioned rule document is matched against
a small, whitelisted set of facts. The first matching rule wins (explicit
precedence = array order), which makes every route reproducible and reviewable.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .. import db
from ..errors import AppError

ALLOWED_FACTS = {
    "category",
    "urgency_hint",
    "appliance",
    "patient_age_years",
    "days_since_last_visit",
    "hour_of_day",
    "weekday",
    "has_photo",
}
ALLOWED_OPERATORS = {"equals", "not_equals", "in", "not_in", "gte", "lte", "exists"}
ALLOWED_ACTIONS = {"urgency", "roles", "sla_minutes", "instruction_slot", "notify"}

DEFAULT_DEFINITION: dict[str, Any] = {
    "version": 1,
    "description": "Baseline response profile — human triage still assigns final urgency.",
    "rules": [
        {
            "id": "R-URGENT-1",
            "when": {"all": [{"fact": "category", "op": "equals", "value": "trauma"}]},
            "then": {
                "urgency": "urgent",
                "roles": ["orthodontist", "assistant"],
                "sla_minutes": 30,
                "instruction_slot": "urgent_contact",
                "notify": ["sms", "in_app"],
            },
        },
        {
            "id": "R-URGENT-2",
            "when": {"all": [{"fact": "urgency_hint", "op": "equals", "value": "severe"}]},
            "then": {
                "urgency": "urgent",
                "roles": ["orthodontist"],
                "sla_minutes": 60,
                "instruction_slot": "urgent_contact",
                "notify": ["in_app"],
            },
        },
        {
            "id": "R-SOON-1",
            "when": {
                "all": [
                    {"fact": "category", "op": "in", "value": ["broken_appliance", "pain"]}
                ]
            },
            "then": {
                "urgency": "soon",
                "roles": ["orthodontist", "assistant"],
                "sla_minutes": 240,
                "instruction_slot": "soon_contact",
                "notify": ["in_app"],
            },
        },
        {
            "id": "R-ROUTINE-1",
            "when": {"all": [{"fact": "category", "op": "exists", "value": True}]},
            "then": {
                "urgency": "routine",
                "roles": ["assistant"],
                "sla_minutes": 1440,
                "instruction_slot": "routine_reassurance",
                "notify": ["in_app"],
            },
        },
    ],
    "default": {
        "urgency": "routine",
        "roles": ["assistant"],
        "sla_minutes": 1440,
        "instruction_slot": "routine_reassurance",
        "notify": ["in_app"],
    },
}


class RuleError(AppError):
    def __init__(self, message: str):
        super().__init__("invalid_rule", message, 422)


def validate(definition: dict[str, Any]) -> None:
    if not isinstance(definition, dict) or "rules" not in definition:
        raise RuleError("Rule document needs a 'rules' array.")
    if not isinstance(definition["rules"], list) or not definition["rules"]:
        raise RuleError("At least one rule is required.")
    for idx, rule in enumerate(definition["rules"]):
        if not rule.get("id"):
            raise RuleError(f"Rule {idx} is missing an id.")
        when = rule.get("when") or {}
        clauses = when.get("all")
        if not isinstance(clauses, list) or not clauses:
            raise RuleError(f"Rule {rule['id']} needs a non-empty 'when.all' array.")
        for clause in clauses:
            fact = clause.get("fact")
            op = clause.get("op")
            if fact not in ALLOWED_FACTS:
                raise RuleError(f"Rule {rule['id']}: fact '{fact}' is not permitted.")
            if op not in ALLOWED_OPERATORS:
                raise RuleError(f"Rule {rule['id']}: operator '{op}' is not permitted.")
        then = rule.get("then") or {}
        for key in then:
            if key not in ALLOWED_ACTIONS:
                raise RuleError(f"Rule {rule['id']}: action '{key}' is not permitted.")
        if then.get("urgency") not in {"routine", "soon", "urgent"}:
            raise RuleError(f"Rule {rule['id']}: urgency must be routine, soon or urgent.")
        roles = then.get("roles") or []
        if not roles or not set(roles) <= {"orthodontist", "assistant", "front_desk", "practice_manager"}:
            raise RuleError(f"Rule {rule['id']}: roles must name routing destinations.")


def _matches(clause: dict[str, Any], facts: dict[str, Any]) -> bool:
    fact, op, want = clause["fact"], clause["op"], clause.get("value")
    have = facts.get(fact)
    if op == "exists":
        return (have is not None) == bool(want)
    if have is None:
        return False
    if op == "equals":
        return str(have).lower() == str(want).lower()
    if op == "not_equals":
        return str(have).lower() != str(want).lower()
    if op == "in":
        return str(have).lower() in {str(v).lower() for v in (want or [])}
    if op == "not_in":
        return str(have).lower() not in {str(v).lower() for v in (want or [])}
    if op == "gte":
        try:
            return float(have) >= float(want)
        except (TypeError, ValueError):
            return False
    if op == "lte":
        try:
            return float(have) <= float(want)
        except (TypeError, ValueError):
            return False
    return False


def evaluate(definition: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    for rule in definition.get("rules", []):
        clauses = (rule.get("when") or {}).get("all") or []
        if all(_matches(clause, facts) for clause in clauses):
            result = dict(rule["then"])
            result["rule_id"] = rule["id"]
            return result
    fallback = dict(definition.get("default") or {})
    fallback["rule_id"] = "default"
    return fallback


def active_definition(practice_id: str) -> dict[str, Any]:
    row = db.fetch_one(
        """
        SELECT rv.*, rs.name AS set_name
          FROM rule_versions rv JOIN rule_sets rs ON rs.id = rv.rule_set_id
         WHERE rv.practice_id = %s AND rv.state = 'active'
         ORDER BY rv.activated_at DESC NULLS LAST
         LIMIT 1
        """,
        (practice_id,),
    )
    if not row:
        return DEFAULT_DEFINITION
    return db.as_json(row["definition"])


def facts_for_report(report: dict[str, Any], patient: dict[str, Any]) -> dict[str, Any]:
    now = db.now()
    age = None
    if patient.get("date_of_birth"):
        dob = patient["date_of_birth"]
        age = (now.date() - dob).days // 365 if hasattr(dob, "year") else None
    return {
        "category": report.get("category"),
        "urgency_hint": report.get("severity_hint"),
        "appliance": patient.get("appliance"),
        "patient_age_years": age,
        "has_photo": bool(report.get("photo_ref")),
        "hour_of_day": now.hour,
        "weekday": now.strftime("%a").lower(),
    }


def simulate(definition: dict[str, Any], facts_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for facts in facts_list:
        routed = evaluate(definition, facts)
        out.append({"facts": facts, "route": routed})
    return out


def golden_fixtures() -> list[dict[str, Any]]:
    return [
        {"category": "trauma", "urgency_hint": "moderate"},
        {"category": "broken_appliance", "urgency_hint": "moderate"},
        {"category": "pain", "urgency_hint": "mild"},
        {"category": "hygiene", "urgency_hint": "low"},
        {"category": "other", "urgency_hint": None},
    ]


def definition_checksum(definition: dict[str, Any]) -> str:
    from ..security import checksum

    return checksum(json.dumps(definition, sort_keys=True, separators=(",", ":")))
