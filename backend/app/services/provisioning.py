"""Per-practice provisioning for the Phase 2 extension.

Called when a practice is created (and safe to re-run). A practice with no
entitlement rows would see 404s on every extension screen, so defaults are
written explicitly rather than implied.
"""
from __future__ import annotations

from .. import db

FEATURE_KEYS = (
    "owner.value",
    "retention.life",
    "scheduling.visit_light",
    "badge.response",
    "workforce.assistant_mode",
    "referrals.dentist_report",
    "family.household",
)

DEFAULT_VISIT_RULES = (
    ("repair", "Repair visit", 30, "either", {"require_broken": True}, 10),
    ("debond_review", "Debond review", 60, "morning", {"require_finish_within_days": 30}, 20),
    ("adjustment", "Full adjustment", 45, "morning", {"require_adjustment_due": True}, 30),
    ("verification", "Quick verification", 15, "afternoon", {}, 90),
)


def ensure_practice_defaults(practice_id: str) -> dict[str, int]:
    """Idempotently give a practice the extension and its default settings."""
    import json

    features = 0
    for key in FEATURE_KEYS:
        features += db.execute(
            """
            INSERT INTO practice_features (practice_id, feature_key)
            VALUES (%s,%s) ON CONFLICT (practice_id, feature_key) DO NOTHING
            """,
            (practice_id, key),
        )

    economics = db.execute(
        """
        INSERT INTO practice_economics (practice_id, effective_from)
        VALUES (%s, date '2026-01-01') ON CONFLICT (practice_id, effective_from) DO NOTHING
        """,
        (practice_id,),
    )

    commitment = db.execute(
        """
        INSERT INTO response_commitments (practice_id)
        VALUES (%s) ON CONFLICT (practice_id, tier) DO NOTHING
        """,
        (practice_id,),
    )

    rules = 0
    for visit_type, label, duration, window, facts, priority in DEFAULT_VISIT_RULES:
        rules += db.execute(
            """
            INSERT INTO visit_type_rules
                (practice_id, visit_type, label, duration_minutes, preferred_window,
                 trigger_facts, priority)
            SELECT %s,%s,%s,%s,%s,%s,%s
             WHERE NOT EXISTS (
                SELECT 1 FROM visit_type_rules
                 WHERE practice_id = %s AND visit_type = %s
             )
            """,
            (practice_id, visit_type, label, duration, window,
             json.dumps(facts), priority, practice_id, visit_type),
        )

    return {"features": features, "economics": economics,
            "commitment": commitment, "visit_rules": rules}
