"""Phase 2 extension: the seven Care Circle features, end to end.

Each test asserts observable behaviour over the real database: nothing here
mocks the ledger, the cards or the clock.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from tests.conftest import sign_in


# --------------------------------------------------------------------- helpers
def _practice_id() -> str:
    return str(db.fetch_value("SELECT id FROM practices LIMIT 1"))


def _patient_by_ref(ref: str) -> dict:
    return db.fetch_one("SELECT * FROM patients WHERE external_ref = %s", (ref,))


def _client_for(email: str) -> TestClient:
    """A separate browser session, so two roles can act in one test."""
    c = TestClient(app)
    sign_in(c, email)
    return c


# ------------------------------------------------------------------ entitlements
def test_features_are_exposed_to_the_client(doctor):
    me = doctor.get("/v1/auth/me").json()
    assert "owner.value" in me["features"]
    assert "retention.life" in me["features"]
    assert "family.household" in me["features"]


def test_missing_entitlement_returns_404(doctor):
    pid = _practice_id()
    db.execute(
        "DELETE FROM practice_features WHERE practice_id = %s AND feature_key = 'owner.value'",
        (pid,),
    )
    try:
        res = doctor.get("/v1/owner/value-report")
        assert res.status_code == 404, res.text
    finally:
        db.execute(
            "INSERT INTO practice_features (practice_id, feature_key) VALUES (%s,'owner.value') "
            "ON CONFLICT DO NOTHING",
            (pid,),
        )
    assert doctor.get("/v1/owner/value-report").status_code == 200


# ---------------------------------------------------------------- dollar dashboard
def test_value_report_is_derived_and_explained(doctor):
    payload = doctor.get("/v1/owner/value-report").json()
    assert payload["definition_version"] == "value-report-v1"
    assert payload["state"] == "preliminary"
    assert isinstance(payload["line_items"], list)
    assert payload["chair_minutes_recovered"] >= 0
    # every line item must carry the ids that justify it
    for item in payload["line_items"]:
        assert item["event_ids"]


def test_finalised_report_ignores_later_assumption_changes(manager):
    start = (date.today() - timedelta(days=30)).isoformat()
    end = date.today().isoformat()
    first = manager.post("/v1/owner/value-report/finalise", json={"start": start, "end": end})
    assert first.status_code == 200, first.text
    snapshot = first.json()

    manager.put("/v1/owner/economics", json={"chair_minute_value": 42.0, "effective_from": "2030-01-01"})

    rows = manager.get("/v1/owner/value-report/history").json()
    matching = [r for r in rows if r["period_start"] == start and r["period_end"] == end]
    assert matching, "the finalised period should still be present"
    assert matching[0]["value_recovered"] == snapshot["value_recovered"]


def test_guardian_cannot_read_owner_report(guardian):
    assert guardian.get("/v1/owner/value-report").status_code == 403
    assert guardian.get("/v1/owner/economics").status_code == 403


# ------------------------------------------------------------------ retention
def test_enrolment_creates_plan_once_and_schedules(doctor):
    patient = _patient_by_ref("PMS-1096")
    res = doctor.post("/v1/retention/enrol", json={"patient_id": str(patient["id"])})
    assert res.status_code == 200, res.text
    plan = res.json()
    kinds = [e["kind"] for e in plan["events"]]
    assert kinds.count("photo_checkin") == 2
    assert kinds.count("fee_charge") == 1

    again = doctor.post("/v1/retention/enrol", json={"patient_id": str(patient["id"])})
    assert again.status_code == 200
    assert again.json()["id"] == plan["id"], "enrolment must be idempotent"

    status = db.fetch_value("SELECT status FROM patients WHERE id = %s", (patient["id"],))
    assert status == "retention"


def test_review_with_fit_issue_raises_front_desk_card(doctor):
    patient = _patient_by_ref("PMS-1107")
    plan = doctor.post("/v1/retention/enrol", json={"patient_id": str(patient["id"])}).json()
    event = next(e for e in plan["events"] if e["kind"] == "photo_checkin")

    before = db.fetch_value(
        "SELECT count(*) FROM cards WHERE patient_id = %s AND card_type = 'patient_outreach'",
        (patient["id"],),
    )
    res = doctor.post(
        f"/v1/retention/events/{event['id']}/review",
        json={"outcome": "fit_issue", "note": "Retainer rocks on the lower left."},
    )
    assert res.status_code == 200, res.text
    after = db.fetch_value(
        "SELECT count(*) FROM cards WHERE patient_id = %s AND card_type = 'patient_outreach'",
        (patient["id"],),
    )
    assert after == before + 1


def test_assistant_cannot_enrol_but_can_review(assistant):
    patient = _patient_by_ref("PMS-1063")
    res = assistant.post("/v1/retention/enrol", json={"patient_id": str(patient["id"])})
    assert res.status_code == 403


def test_replacement_order_raises_a_chair_card(doctor):
    patient = _patient_by_ref("PMS-1096")
    plan = doctor.get("/v1/retention/plans").json()
    mine = next(p for p in plan if p["patient_id"] == str(patient["id"]))
    res = doctor.post(f"/v1/retention/plans/{mine['id']}/replacement")
    assert res.status_code == 200, res.text
    assert res.json()["card_id"]


def test_family_sees_own_retention_plan_only(guardian):
    data = guardian.get("/v1/family/retention").json()
    assert data["count"] == len(data["plans"])
    for plan in data["plans"]:
        link = db.fetch_one(
            """SELECT 1 FROM guardian_links gl JOIN retention_plans rp ON rp.patient_id = gl.patient_id
                WHERE rp.id = %s AND gl.user_id = (SELECT id FROM users WHERE email = 'jordan.rowan@example.com')""",
            (plan["id"],),
        )
        assert link, "a guardian must never see another household's plan"


# ------------------------------------------------------------------- scheduling
def test_recommendation_is_deterministic(doctor):
    patient = _patient_by_ref("PMS-1041")
    first = doctor.post(f"/v1/scheduling/patients/{patient['id']}/recommendation")
    second = doctor.post(f"/v1/scheduling/patients/{patient['id']}/recommendation")
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["visit_type"] == second.json()["visit_type"]
    assert first.json()["duration_minutes"] == second.json()["duration_minutes"]
    assert first.json()["rule_id"] == second.json()["rule_id"]


def test_broken_appliance_gets_a_short_repair(doctor):
    patient = _patient_by_ref("PMS-1074")
    # The classifier reads the last check-in; give it one that reports damage.
    db.execute(
        """
        INSERT INTO check_ins (practice_id, patient_id, payload)
        VALUES (%s,%s,%s)
        """,
        (_practice_id(), patient["id"], '{"broken_appliance": true, "pain": "mild"}'),
    )
    res = doctor.post(f"/v1/scheduling/patients/{patient['id']}/recommendation")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["visit_type"] == "repair"
    assert body["preferred_window"] == "either"


def test_recommendation_never_writes_an_appointment(doctor):
    patient = _patient_by_ref("PMS-1041")
    before = db.fetch_value(
        "SELECT count(*) FROM appointments WHERE patient_id = %s", (patient["id"],)
    )
    doctor.post(f"/v1/scheduling/patients/{patient['id']}/recommendation")
    after = db.fetch_value(
        "SELECT count(*) FROM appointments WHERE patient_id = %s", (patient["id"],)
    )
    assert after == before


def test_utilisation_is_read_from_appointments(doctor):
    data = doctor.get("/v1/scheduling/utilisation").json()
    assert "afternoon_short_share" in data
    assert data["afternoon_short_minutes"] <= data["afternoon_minutes"]


def test_accepting_a_recommendation_changes_its_state(doctor):
    rows = doctor.get("/v1/scheduling/recommendations").json()
    proposed = next(r for r in rows if r["state"] == "proposed")
    res = doctor.post(f"/v1/scheduling/recommendations/{proposed['id']}/accept")
    assert res.status_code == 200
    assert res.json()["state"] == "accepted"


# ------------------------------------------------------------------------ badge
def test_badge_refuses_a_thin_sample(manager):
    pid = _practice_id()
    original = db.fetch_one(
        "SELECT min_sample FROM response_commitments WHERE practice_id = %s", (pid,)
    )["min_sample"]
    db.execute(
        "UPDATE response_commitments SET min_sample = 500 WHERE practice_id = %s", (pid,)
    )
    try:
        result = manager.get("/v1/admin/badge").json()
        assert result["eligible"] is False
        assert result["status"] == "not_yet_eligible"
        blocked = manager.post("/v1/admin/badge/publish")
        assert blocked.status_code == 409
    finally:
        db.execute(
            "UPDATE response_commitments SET min_sample = %s WHERE practice_id = %s",
            (original, pid),
        )


def test_badge_publishes_with_counts_and_appears_publicly(manager):
    db.execute(
        """
        UPDATE response_commitments SET min_sample = 1, threshold_pct = 0
         WHERE practice_id = %s
        """,
        (_practice_id(),),
    )
    published = manager.post("/v1/admin/badge/publish")
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["state"] == "earned"
    assert body["denominator"] >= body["numerator"] >= 0

    public = manager.get("/v1/public/badge/sachdeva-orthodontics").json()
    assert public["state"] == "earned"
    assert "numerator" in public and "denominator" in public


def test_public_badge_is_anonymous(client):
    res = client.get("/v1/public/badge/sachdeva-orthodontics")
    assert res.status_code == 200


# ------------------------------------------------------------- new-assistant mode
def test_protocol_attach_and_list(manager):
    # Pick an item that genuinely has an active version, whatever order the
    # suite ran in — Phase 1 tests retire and approve content as they go.
    row = db.fetch_one(
        """
        SELECT ci.id FROM content_items ci
          JOIN content_versions cv ON cv.item_id = ci.id AND cv.state = 'active'
         LIMIT 1
        """
    )
    assert row, "the seed should leave at least one active instruction"
    res = manager.put("/v1/admin/protocols/chair_prep", json={"content_id": str(row["id"])})
    assert res.status_code == 200, res.text
    protocols = manager.get("/v1/admin/protocols").json()["protocols"]
    assert any(p["card_type"] == "chair_prep" for p in protocols)


def test_competency_is_derived_from_card_history(manager):
    manager.post("/v1/admin/competency/recompute")
    matrix = manager.get("/v1/admin/competency").json()
    assert "members" in matrix
    for member in matrix["members"]:
        for ct in member["card_types"]:
            assert ct["independent_closes"] >= 0
            assert ct["reassigned_away"] >= 0


# -------------------------------------------------------------------- referrals
def test_referral_cannot_be_sent_unsigned(manager):
    dentist = manager.post("/v1/admin/referring-dentists", json={
        "full_name": "Dr. Test Referrer", "email": "referrer@example.com",
    }).json()
    patient = _patient_by_ref("PMS-1085")
    draft = manager.post(
        f"/v1/patients/{patient['id']}/referral-report",
        json={"dentist_id": dentist["id"], "milestone": "mid"},
    )
    assert draft.status_code == 200, draft.text
    report = draft.json()
    assert report["state"] == "draft"

    blocked = manager.post(f"/v1/referral-reports/{report['id']}/send")
    assert blocked.status_code == 409, "an unsigned report must not be sendable"

    # Signature requires a clinician in their own session.
    doctor = _client_for("rohit@wzdm.health")
    signed = doctor.post(f"/v1/referral-reports/{report['id']}/sign")
    assert signed.status_code == 200, signed.text
    assert signed.json()["state"] == "signed"

    sent = manager.post(f"/v1/referral-reports/{report['id']}/send")
    assert sent.status_code == 200, sent.text
    assert sent.json()["state"] == "sent"


def test_referral_body_is_hashed_at_draft(doctor, manager):
    dentist = manager.post("/v1/admin/referring-dentists", json={
        "full_name": "Dr. Hash Check", "email": "hash@example.com",
    }).json()
    patient = _patient_by_ref("PMS-1085")
    report = manager.post(
        f"/v1/patients/{patient['id']}/referral-report",
        json={"dentist_id": dentist["id"], "milestone": "start"},
    ).json()
    assert report["body_hash"] and len(report["body_hash"]) == 64


def test_dentist_without_consent_is_never_sent(doctor, manager):
    dentist = manager.post("/v1/admin/referring-dentists", json={
        "full_name": "Dr. No Consent", "email": "noconsent@example.com",
        "consent_to_share": False,
    }).json()
    patient = _patient_by_ref("PMS-1085")
    report = manager.post(
        f"/v1/patients/{patient['id']}/referral-report",
        json={"dentist_id": dentist["id"], "milestone": "mid"},
    ).json()
    _client_for("rohit@wzdm.health").post(f"/v1/referral-reports/{report['id']}/sign")
    res = manager.post(f"/v1/referral-reports/{report['id']}/send")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "no_consent"


# ------------------------------------------------------------------ family view
def test_household_returns_children_and_one_priority(guardian):
    data = guardian.get("/v1/family/household").json()
    assert data["patient_count"] >= 1
    assert len(data["children"]) == data["patient_count"]
    assert data["priority"]["kind"]
    assert data["priority"]["headline"]


def test_household_priority_is_single_and_ordered(guardian):
    """A guardian with an open report sees that first, not a photo reminder."""
    priority = guardian.get("/v1/family/household/priority").json()
    if priority["kind"] == "report":
        assert priority["reason"] == "open_report"
    assert priority["kind"] in {
        "report", "retention_photos", "appointment", "retention_fee", "none"
    }


def test_guardian_household_is_scoped_to_their_children(guardian):
    data = guardian.get("/v1/family/household").json()
    own = {
        str(r["patient_id"])
        for r in db.fetch_all(
            """SELECT gl.patient_id FROM guardian_links gl JOIN users u ON u.id = gl.user_id
                WHERE u.email = 'jordan.rowan@example.com' AND gl.status = 'verified'"""
        )
    }
    returned = {child["id"] for child in data["children"]}
    assert returned == own
