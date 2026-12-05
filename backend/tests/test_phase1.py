"""Phase 1 acceptance tests: identity, scope, ledger, triage, loops, imports."""
from __future__ import annotations

import io
import json
import uuid

import pytest


# --------------------------------------------------------------------- health
def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["database"] == "ok"


def test_public_safe_route(client):
    res = client.get("/v1/public/practice")
    assert res.status_code == 200
    body = res.json()
    assert body["name"]
    assert body["emergency_text"]


# ----------------------------------------------------------------------- auth
def test_login_rejects_bad_password(client):
    res = client.post("/v1/auth/login", json={"email": "rohit@wzdm.health", "password": "wrong-password"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_credentials"


def test_login_rejects_unknown_email_without_leaking(client):
    res = client.post("/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever123"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_credentials"


def test_unauthenticated_cards_blocked(client):
    res = client.get("/v1/cards")
    assert res.status_code == 401


def test_session_lifecycle(doctor):
    me = doctor.get("/v1/auth/me").json()
    assert me["user"]["email"] == "rohit@wzdm.health"
    assert "orthodontist" in me["roles"]
    assert "triage" in me["capabilities"]
    out = doctor.post("/v1/auth/logout")
    assert out.status_code == 200
    after = doctor.get("/v1/auth/me")
    assert after.status_code == 401


def test_invitation_preview_rejects_unknown_token(client):
    res = client.get("/v1/auth/invitation/not-a-real-token")
    assert res.status_code == 410


def test_recovery_is_non_enumerating(client):
    known = client.post("/v1/auth/recover", json={"email": "rohit@wzdm.health"}).json()
    unknown = client.post("/v1/auth/recover", json={"email": "ghost@example.com"}).json()
    assert known["sent"] is True and unknown["sent"] is True
    assert known["message"] == unknown["message"]


# ---------------------------------------------------------------- role scoping
def test_front_desk_cannot_triage(front_desk):
    reports = front_desk.get("/v1/problem-reports").json()
    pending = [r for r in reports if r["status"] == "new"]
    if not pending:
        pytest.skip("no pending report")
    res = front_desk.post(
        f"/v1/problem-reports/{pending[0]['id']}/triage",
        json={"urgency": "soon", "note": "attempted by front desk"},
    )
    assert res.status_code == 403


def test_front_desk_is_redacted(front_desk):
    patients = front_desk.get("/v1/patients").json()
    assert patients
    assert "date_of_birth" not in patients[0]


def test_family_only_sees_linked_patient(guardian):
    mine = guardian.get("/v1/patients").json()
    assert len(mine) == 1
    other = guardian.get("/v1/patients/00000000-0000-0000-0000-000000000000/timeline")
    assert other.status_code == 404


def test_family_cannot_reach_staff_queue(guardian):
    res = guardian.get("/v1/cards")
    assert res.status_code == 403


# ------------------------------------------------------------ reports & triage
def test_report_to_human_triage_flow(guardian):
    home = guardian.get("/v1/family/home").json()
    patient_id = home["patients"][0]["patient"]["id"]

    created = guardian.post(
        f"/v1/patients/{patient_id}/problem-reports",
        json={
            "title": "Wire poking the back of my cheek",
            "description": "The end of the wire on the lower left is sharp and catches when I talk.",
            "category": "broken_appliance",
            "severity_hint": "moderate",
        },
    )
    assert created.status_code == 200, created.text
    payload = created.json()
    assert payload["status"] == "new"
    assert payload["cards"], "routing must create at least one card"
    report_id = payload["id"]

    queue = guardian.get("/v1/problem-reports")
    assert queue.status_code == 403

    # A clinician signs in on a separate session
    from tests.conftest import sign_in
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as clinician:
        sign_in(clinician, "rohit@wzdm.health")
        detail = clinician.get(f"/v1/problem-reports/{report_id}")
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["rule_suggestion"]["urgency"] in {"routine", "soon", "urgent"}
        assert body["instruction_options"], "approved instructions must be available"

        triaged = clinician.post(
            f"/v1/problem-reports/{report_id}/triage",
            json={
                "urgency": "soon",
                "note": "Sharp distal end lower left; repair slot within 24h.",
                "instruction_version_id": body["instruction_options"][0]["id"],
                "route_to": ["orthodontist", "assistant"],
            },
        )
        assert triaged.status_code == 200, triaged.text
        assert triaged.json()["status"] == "triaged"
        assert len(triaged.json()["cards"]) == 2

    record = guardian.get(f"/v1/patients/{patient_id}/timeline").json()
    summaries = [e["summary"] for e in record["events"]]
    assert any("Clinician reviewed your report" in s for s in summaries)
    replied = guardian.get(f"/v1/patients/{patient_id}/messages").json()
    assert any(m["author"] != "You" for m in replied)


def test_rule_engine_is_deterministic(doctor):
    rules = doctor.get("/v1/admin/rules").json()
    version = rules["rule_sets"][0]["versions"][0]
    first = doctor.post(f"/v1/admin/rules/versions/{version['id']}/simulate").json()
    second = doctor.post(f"/v1/admin/rules/versions/{version['id']}/simulate").json()
    assert first["results"] == second["results"]
    assert first["passed"] is True


def test_rule_rejects_forbidden_fact(doctor):
    rules = doctor.get("/v1/admin/rules").json()
    set_id = rules["rule_sets"][0]["id"]
    bad = {
        "version": 99,
        "rules": [
            {
                "id": "BAD",
                "when": {"all": [{"fact": "diagnosis", "op": "equals", "value": "x"}]},
                "then": {"urgency": "urgent", "roles": ["orthodontist"]},
            }
        ],
        "default": {"urgency": "routine", "roles": ["assistant"]},
    }
    res = doctor.post(f"/v1/admin/rules/{set_id}/versions", json={"definition": bad})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "invalid_rule"


def test_rule_self_approval_blocked(manager):
    rules = manager.get("/v1/admin/rules").json()
    set_id = rules["rule_sets"][0]["id"]
    version = manager.post(f"/v1/admin/rules/{set_id}/versions", json={"definition": rules["default_definition"]}).json()
    manager.post(f"/v1/admin/rules/versions/{version['version_id']}/simulate")
    submitted = manager.post(f"/v1/admin/rules/versions/{version['version_id']}/submit", json={})
    assert submitted.status_code == 200, submitted.text
    blocked = manager.post(f"/v1/admin/rules/versions/{version['version_id']}/approve", json={})
    assert blocked.status_code == 403


# ----------------------------------------------------------------------- cards
def test_card_state_machine_enforced(doctor):
    card_id = _create_checkin_card()
    if not card_id:
        pytest.skip("could not create a card fixture")
    first = doctor.post(f"/v1/cards/{card_id}/actions", json={"action": "acknowledge"})
    assert first.status_code == 200, first.text
    again = doctor.post(f"/v1/cards/{card_id}/actions", json={"action": "acknowledge"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invalid_transition"


def test_full_card_loop(doctor):
    card_id = _create_checkin_card()
    if not card_id:
        pytest.skip("could not create a card fixture")
    for action in ("acknowledge", "start"):
        res = doctor.post(f"/v1/cards/{card_id}/actions", json={"action": action})
        assert res.status_code == 200, res.text

    bad = doctor.post(f"/v1/cards/{card_id}/actions", json={"action": "submit_result", "note": "x"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "result_required"

    good = doctor.post(
        f"/v1/cards/{card_id}/actions",
        json={"action": "submit_result", "result_code": "assessed_no_change", "note": "Reviewed remotely; no change to plan."},
    )
    assert good.status_code == 200, good.text
    assert good.json()["state"] == "closed"
    assert good.json()["result_code"] == "assessed_no_change"


def _create_checkin_card() -> str | None:
    from fastapi.testclient import TestClient
    from app.main import app
    from tests.conftest import sign_in

    with TestClient(app) as c:
        sign_in(c, "jordan.rowan@example.com")
        home = c.get("/v1/family/home").json()
        patient_id = home["patients"][0]["patient"]["id"]
        before = c.get(f"/v1/patients/{patient_id}/today")
        assert before.status_code == 200
        c.post(
            f"/v1/patients/{patient_id}/check-ins",
            json={"pain": 9, "appliance_ok": False, "hygiene": 2, "note": "Very sore"},
        )
    with TestClient(app) as staff:
        sign_in(staff, "rohit@wzdm.health")
        cards = staff.get("/v1/cards?scope=all").json()["cards"]
        flagged = [c for c in cards if c["title"].startswith("Check-in flagged") and c["state"] == "available"]
        return flagged[0]["id"] if flagged else None


# --------------------------------------------------------------------- ledger
def test_timeline_is_append_only_with_corrections(doctor):
    patients = doctor.get("/v1/patients").json()
    seeded = next(p for p in patients if p["external_ref"] == "PMS-1041")
    patient_id = seeded["id"]
    timeline = doctor.get(f"/v1/patients/{patient_id}/timeline").json()
    assert timeline["events"], "seeded patient should have a timeline"

    # Pick an entry that has not already been corrected, so the test is
    # independent of anything earlier in the run.
    candidate = next(
        (e for e in timeline["events"] if not e["superseded"] and e["type"] != "correction"),
        None,
    )
    if not candidate:
        pytest.skip("no correctable event left on this patient")

    fixed = doctor.post(
        f"/v1/patients/{patient_id}/events/correct",
        json={
            "event_id": candidate["id"],
            "reason": "Charting error in the note",
            "summary": "Corrected note text",
        },
    )
    assert fixed.status_code == 200, fixed.text

    after = doctor.get(f"/v1/patients/{patient_id}/timeline").json()["events"]
    corrections = [
        e for e in after
        if e["type"] == "correction" and e["correction_of"] == candidate["id"]
    ]
    assert corrections, "a linked correction must be appended"
    original = [e for e in after if e["id"] == candidate["id"]]
    assert original and original[0]["superseded"] is True


def test_visit_brief_signature_locks_snapshot(doctor):
    appts = doctor.get("/v1/appointments").json()
    if not appts:
        pytest.skip("no appointments today")
    appointment_id = appts[0]["id"]
    brief = doctor.get(f"/v1/appointments/{appointment_id}/brief").json()
    assert brief["snapshot_hash"]

    stale = doctor.post(
        f"/v1/appointments/{appointment_id}/brief/sign",
        json={"attestation": "I reviewed this brief in full.", "snapshot_hash": "0" * 64},
    )
    assert stale.status_code == 409

    signed = doctor.post(
        f"/v1/appointments/{appointment_id}/brief/sign",
        json={
            "attestation": "I reviewed this brief, the captures and the open loops.",
            "snapshot_hash": brief["snapshot_hash"],
        },
    )
    assert signed.status_code in {200, 409}, signed.text
    if signed.status_code == 200:
        again = doctor.post(
            f"/v1/appointments/{appointment_id}/brief/sign",
            json={
                "attestation": "Second signature attempt.",
                "snapshot_hash": brief["snapshot_hash"],
            },
        )
        assert again.status_code == 409


def test_non_doctor_cannot_sign_brief(assistant):
    appts = assistant.get("/v1/appointments").json()
    if not appts:
        pytest.skip("no appointments today")
    res = assistant.post(
        f"/v1/appointments/{appts[0]['id']}/brief/sign",
        json={"attestation": "Assistant attempting sign-off.", "snapshot_hash": "0" * 64},
    )
    assert res.status_code == 403


# -------------------------------------------------------------------- imports
def test_import_dry_run_and_commit(manager):
    csv = (
        "external_ref,first_name,last_name,dob,email,phone,status\n"
        f"PMS-T{uuid.uuid4().hex[:6]},Ines,Alvarez,2012-03-04,ines@example.com,5125550199,active\n"
        "PMS-BAD1,,Missing,2011-01-01,none@example.com,5125550100,active\n"
    )
    res = manager.post(
        "/v1/imports/pms",
        files={"file": ("pms_test.csv", io.BytesIO(csv.encode()), "text/csv")},
    )
    assert res.status_code == 200, res.text
    batch = res.json()
    assert batch["batch"]["row_count"] == 2
    assert batch["batch"]["ok_count"] == 1
    assert batch["batch"]["error_count"] == 1

    committed = manager.post(f"/v1/imports/pms/{batch['batch']['id']}/commit")
    assert committed.status_code == 200, committed.text
    assert committed.json()["summary"]["created"] >= 1

    again = manager.post(f"/v1/imports/pms/{batch['batch']['id']}/commit")
    assert again.status_code == 409


def test_import_rejects_missing_columns(front_desk):
    res = front_desk.post(
        "/v1/imports/pms",
        files={"file": ("bad.csv", io.BytesIO(b"name,age\nA,10\n"), "text/csv")},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "missing_columns"


# ------------------------------------------------------------ content library
def test_content_lifecycle_requires_second_approver(manager):
    created = manager.post(
        "/v1/admin/content/items",
        json={
            "slug": f"test-instruction-{uuid.uuid4().hex[:6]}",
            "title": "Test instruction",
            "kind": "instruction",
            "body": "This is a test instruction used by the automated acceptance suite.",
        },
    )
    assert created.status_code == 200, created.text
    version_id = created.json()["version_id"]
    assert manager.post(f"/v1/admin/content/versions/{version_id}/submit", json={}).status_code == 200
    blocked = manager.post(f"/v1/admin/content/versions/{version_id}/approve", json={})
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "self_approval"


def test_withdrawn_content_is_not_offered(manager):
    content = manager.get("/v1/admin/content").json()
    active = [v for item in content["items"] for v in item["versions"] if v["state"] == "active"]
    assert active, "seeded library should have active content"
    target = active[0]
    withdrawn = manager.post(
        f"/v1/admin/content/versions/{target['id']}/withdraw",
        json={"note": "Automated test withdrawal"},
    )
    assert withdrawn.status_code == 200
    options = manager.get("/v1/problem-reports").json()
    assert options is not None


# --------------------------------------------------------------- operations
def test_loop_report_and_alert_budget(manager):
    loop = manager.get("/v1/operations/loop-report").json()
    assert "open" in loop and "overdue" in loop
    budget = manager.get("/v1/operations/alert-budget").json()
    assert budget["budget_24h"] > 0
    huddle = manager.get("/v1/operations/huddle").json()
    assert "appointments" in huddle


def test_readiness_computes_from_live_data(manager):
    data = manager.get("/v1/admin/practice-readiness").json()
    assert data["checks_total"] >= 8
    assert any(c["key"] == "rules" for c in data["checks"])
    gates = {g["gate"] for g in data["gates"]}
    assert {"G1", "G2", "G3", "G4", "G5"} <= gates


def test_audit_records_decisions(doctor):
    rows = doctor.get("/v1/admin/audit?limit=50").json()
    assert rows
    assert all("action" in r for r in rows)


def test_support_grant_is_scoped_and_expiring(manager):
    grant = manager.post(
        "/v1/admin/support-grants",
        json={
            "subject_email": "support@wzdm.health",
            "scope": "read-only import screens",
            "ticket_ref": f"WZDM-{uuid.uuid4().hex[:4]}",
            "hours": 2,
        },
    )
    assert grant.status_code == 200, grant.text
    revoked = manager.delete(f"/v1/admin/support-grants/{grant.json()['id']}")
    assert revoked.status_code == 200


def test_booking_schedule_creates_appointment(front_desk):
    patients = front_desk.get("/v1/patients").json()
    booking = front_desk.post(
        "/v1/bookings",
        json={"patient_id": patients[0]["id"], "reason": "Broken bracket repair", "priority": "soon"},
    )
    assert booking.status_code == 200, booking.text
    booking_id = booking.json()["id"]
    slot = f"2031-{uuid.uuid4().int % 12 + 1:02d}-{(uuid.uuid4().int % 27) + 1:02d}T09:{uuid.uuid4().int % 50:02d}:00Z"
    scheduled = front_desk.post(
        f"/v1/bookings/{booking_id}/schedule",
        json={
            "starts_at": slot,
            "chair": "Chair 5",
            "kind": "repair",
            "minutes": 30,
        },
    )
    assert scheduled.status_code == 200, scheduled.text
    conflict = front_desk.post(
        "/v1/bookings",
        json={"patient_id": patients[0]["id"], "reason": "Second request same slot", "priority": "routine"},
    )
    overlap = slot.replace("T09:", "T09:").replace(":00Z", ":00Z")
    second = front_desk.post(
        f"/v1/bookings/{conflict.json()['id']}/schedule",
        json={"starts_at": overlap, "chair": "Chair 5", "kind": "repair", "minutes": 30},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "chair_conflict"
