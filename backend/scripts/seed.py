"""Seed a realistic Phase 1 practice so every screen has something real to show.

Idempotent: exits without changes when the demo practice already exists.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402
from app.events import emit_event  # noqa: E402
from app.security import hash_password, new_totp_secret  # noqa: E402

PASSWORD = "LiveRecord!2026"
SLUG = "sachdeva-orthodontics"

STAFF = [
    ("rohit@wzdm.health", "Dr Rohit Sachdeva", "orthodontist", "Clinical director", True),
    ("priya@wzdm.health", "Priya Nair", "practice_manager", "Practice manager", False),
    ("marcus@wzdm.health", "Marcus Bell", "assistant", "Clinical assistant", False),
    ("dana@wzdm.health", "Dana Whitfield", "front_desk", "Front desk lead", False),
]

PATIENTS = [
    ("PMS-1041", "Amelia", "Rowan", date(2011, 4, 18), "self-ligating braces", date(2024, 5, 2), date(2026, 8, 30), "retainer check overdue, hygiene coaching"),
    ("PMS-1052", "Noah", "Whitaker", date(2009, 11, 2), "clear aligners", date(2024, 9, 14), date(2026, 11, 20), "high caries risk"),
    ("PMS-1063", "Sofia", "Delgado", date(2013, 2, 27), "twin-block then fixed", date(2025, 1, 8), date(2027, 3, 1), None),
    ("PMS-1074", "Ethan", "Park", date(2010, 7, 9), "self-ligating braces", date(2023, 6, 19), date(2026, 6, 30), "previous broken bracket"),
    ("PMS-1085", "Maya", "Chen", date(1996, 3, 12), "clear aligners", date(2025, 3, 3), date(2026, 10, 15), None),
    ("PMS-1096", "Liam", "Osei", date(2012, 9, 30), "fixed braces", date(2025, 2, 11), date(2027, 1, 10), "anxious at chair"),
    ("PMS-1107", "Zara", "Haddad", date(2014, 6, 5), "functional appliance", date(2025, 4, 22), date(2027, 5, 1), None),
    ("PMS-1118", "Owen", "Brennan", date(2008, 1, 21), "retention", date(2022, 3, 7), date(2025, 12, 1), "retention phase"),
]

TODAY_PLAN = [
    ("08:30", 45, "Chair 1", "adjustment", "PMS-1041"),
    ("09:15", 30, "Chair 2", "adjustment", "PMS-1063"),
    ("10:00", 30, "Chair 1", "wire_change", "PMS-1074"),
    ("11:00", 45, "Chair 3", "records", "PMS-1085"),
    ("13:30", 30, "Chair 2", "adjustment", "PMS-1096"),
    ("15:00", 45, "Chair 1", "bonding", "PMS-1107"),
    ("16:00", 30, "Chair 3", "retainer_check", "PMS-1118"),
]

CONTENT = [
    ("urgent-contact", "Urgent contact instruction", "instruction",
     "Call the practice now on (512) 555-0134. If the practice is closed and you have swelling, uncontrolled bleeding or a knocked-out tooth, go to your nearest urgent care or emergency department. Do not try to re-fit a broken appliance yourself."),
    ("soon-contact", "Within-24-hours instruction", "instruction",
     "We have flagged this for a clinician today. Keep the area clean with warm salt-water rinses, avoid hard foods on that side, and use orthodontic wax on any sharp edge. The front desk will call you within four hours during opening times to arrange a repair visit."),
    ("routine-reassurance", "Routine reassurance", "instruction",
     "This sounds manageable at home. Continue your normal cleaning routine, keep aligners or trays in as instructed, and mention it at your next visit. Reply here if anything gets worse and a clinician will review it again."),
    ("hygiene-coaching", "Hygiene coaching", "instruction",
     "Brush for two minutes twice a day with a fluoride toothpaste, clean between the teeth once a day, and use the disclosing tablets we gave you once a week to check the areas you are missing. Bring your brush to your next visit."),
    ("retainer-care", "Retainer care", "instruction",
     "Wear your retainer every night. Rinse it in cool water and clean it weekly with retainer cleaner — never hot water. If it cracks or stops fitting, contact the practice rather than forcing it."),
]

RULES_DEFINITION = {
    "version": 1,
    "description": "Sachdeva baseline response profile — human triage assigns final urgency.",
    "rules": [
        {"id": "R-TRAUMA", "when": {"all": [{"fact": "category", "op": "equals", "value": "trauma"}]},
         "then": {"urgency": "urgent", "roles": ["orthodontist", "assistant"], "sla_minutes": 30,
                  "instruction_slot": "urgent_contact", "notify": ["sms", "in_app"]}},
        {"id": "R-SEVERE", "when": {"all": [{"fact": "urgency_hint", "op": "equals", "value": "severe"}]},
         "then": {"urgency": "urgent", "roles": ["orthodontist"], "sla_minutes": 60,
                  "instruction_slot": "urgent_contact", "notify": ["in_app"]}},
        {"id": "R-BROKEN", "when": {"all": [{"fact": "category", "op": "in",
                                            "value": ["broken_appliance", "pain"]}]},
         "then": {"urgency": "soon", "roles": ["orthodontist", "assistant"], "sla_minutes": 240,
                  "instruction_slot": "soon_contact", "notify": ["in_app"]}},
        {"id": "R-ROUTINE", "when": {"all": [{"fact": "category", "op": "exists", "value": True}]},
         "then": {"urgency": "routine", "roles": ["assistant"], "sla_minutes": 1440,
                  "instruction_slot": "routine_reassurance", "notify": ["in_app"]}},
    ],
    "default": {"urgency": "routine", "roles": ["assistant"], "sla_minutes": 1440,
                "instruction_slot": "routine_reassurance", "notify": ["in_app"]},
}


def main() -> int:
    existing = db.fetch_one("SELECT id FROM practices WHERE slug = %s", (SLUG,))
    if existing:
        print("[seed] practice already seeded:", existing["id"])
        return 0

    practice = db.insert(
        """
        INSERT INTO practices
            (name, slug, timezone, phone, address, emergency_text, booking_horizon_days, settings)
        VALUES (%s,%s,'America/Chicago','(512) 555-0134','4100 Mesa Ridge Blvd, Suite 210, Austin, TX',
                %s, 56, %s) RETURNING *
        """,
        (
            "Sachdeva Orthodontics — Austin",
            SLUG,
            "For a knocked-out tooth, uncontrolled bleeding or facial swelling call 911 or go to the "
            "nearest emergency department. For anything else, call the practice on (512) 555-0134.",
            json.dumps({"sms_provider": "generic-sms", "cohort": "phase-1 alpha"}),
        ),
    )
    pid = str(practice["id"])
    print("[seed] practice", pid)

    from app.services.provisioning import ensure_practice_defaults

    provisioned = ensure_practice_defaults(pid)
    print(f"[seed] phase 2 extension provisioned: {provisioned}")

    # ---------------------------------------------------------------- staff
    staff_ids: dict[str, str] = {}
    for email, name, role, title, mfa in STAFF:
        user = db.insert(
            """
            INSERT INTO users (email, full_name, kind, status, password_hash, mfa_enabled, last_login_at)
            VALUES (%s,%s,'staff','active',%s,false, now() - interval '3 hours') RETURNING *
            """,
            (email, name, hash_password(PASSWORD)),
        )
        membership = db.insert(
            """
            INSERT INTO practice_memberships (practice_id, user_id, status, title, on_call, training_complete)
            VALUES (%s,%s,'active',%s,%s,true) RETURNING *
            """,
            (pid, user["id"], title, role in {"orthodontist", "assistant"}),
        )
        db.execute(
            "INSERT INTO membership_roles (membership_id, practice_id, role) VALUES (%s,%s,%s)",
            (membership["id"], pid, role),
        )
        staff_ids[role] = str(user["id"])
        print("  staff", email, role)

    doctor_id = staff_ids["orthodontist"]

    # -------------------------------------------------------------- patients
    patient_ids: dict[str, str] = {}
    for ref, first, last, dob, appliance, start, finish, risk in PATIENTS:
        row = db.insert(
            """
            INSERT INTO patients
                (practice_id, external_ref, first_name, last_name, date_of_birth, email, phone,
                 status, treatment_start, expected_finish, appliance, risk_note, next_visit_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now() + interval '10 days') RETURNING *
            """,
            (pid, ref, first, last, dob, f"{first.lower()}.{last.lower()}@example.com",
             f"512555{ref[-4:]}", "active", start, finish, appliance, risk),
        )
        patient_ids[ref] = str(row["id"])

    # ---------------------------------------------------------------- family
    family = [
        ("jordan.rowan@example.com", "Jordan Rowan", "PMS-1041", "parent"),
        ("maya.chen@example.com", "Maya Chen", "PMS-1085", "self"),
        ("alicia.whitaker@example.com", "Alicia Whitaker", "PMS-1052", "parent"),
    ]
    for email, name, ref, rel in family:
        user = db.insert(
            """
            INSERT INTO users (email, full_name, kind, status, password_hash)
            VALUES (%s,%s,'family','active',%s) RETURNING *
            """,
            (email, name, hash_password(PASSWORD)),
        )
        membership = db.insert(
            """
            INSERT INTO practice_memberships (practice_id, user_id, status, title)
            VALUES (%s,%s,'active','Guardian') RETURNING *
            """,
            (pid, user["id"]),
        )
        db.execute(
            "INSERT INTO membership_roles (membership_id, practice_id, role) VALUES (%s,%s,%s)",
            (membership["id"], pid, "patient" if rel == "self" else "guardian"),
        )
        db.execute(
            """
            INSERT INTO guardian_links (practice_id, patient_id, user_id, relationship, scope, status, verified_at)
            VALUES (%s,%s,%s,%s,'full','verified', now() - interval '20 days')
            """,
            (pid, patient_ids[ref], user["id"], rel),
        )
        db.execute(
            """
            INSERT INTO consents (practice_id, patient_id, user_id, purpose, version, decision, channel, recorded_by)
            VALUES (%s,%s,%s,'care_updates','v1','granted','in_app',%s)
            """,
            (pid, patient_ids[ref], user["id"], doctor_id),
        )

    # unverified guardian so the admin queue has real work
    pending_user = db.insert(
        """
        INSERT INTO users (email, full_name, kind, status, password_hash)
        VALUES ('sam.osei@example.com','Sam Osei','family','active',%s) RETURNING *
        """,
        (hash_password(PASSWORD),),
    )
    db.execute(
        """
        INSERT INTO guardian_links (practice_id, patient_id, user_id, relationship, scope, status)
        VALUES (%s,%s,%s,'parent','full','pending')
        """,
        (pid, patient_ids["PMS-1096"], pending_user["id"]),
    )

    # ------------------------------------------------------------ appointments
    tz = "America/Chicago"
    today = db.now()
    rows = db.fetch_all("SELECT (now() AT TIME ZONE %s)::date AS d", (tz,))
    local_today = rows[0]["d"]
    provider = doctor_id
    for hhmm, minutes, chair, kind, ref in TODAY_PLAN:
        hour, minute = map(int, hhmm.split(":"))
        start_local = datetime.combine(local_today, datetime.min.time()).replace(hour=hour, minute=minute)
        start = start_local.replace(tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)
        db.execute(
            """
            INSERT INTO appointments (practice_id, patient_id, starts_at, ends_at, chair, kind, status, provider_id)
            VALUES (%s,%s,%s,%s,%s,%s,'scheduled',%s)
            """,
            (pid, patient_ids[ref], start, start + timedelta(minutes=minutes), chair, kind, provider),
        )

    # historical completed visits for the brief projection
    for ref, days in (("PMS-1041", 56), ("PMS-1074", 42), ("PMS-1085", 35)):
        start = today - timedelta(days=days, hours=2)
        db.execute(
            """
            INSERT INTO appointments (practice_id, patient_id, starts_at, ends_at, chair, kind, status, provider_id)
            VALUES (%s,%s,%s,%s,'Chair 1','adjustment','complete',%s)
            """,
            (pid, patient_ids[ref], start, start + timedelta(minutes=40), provider),
        )

    # ----------------------------------------------------------------- content
    for slug, title, kind, body in CONTENT:
        item = db.insert(
            "INSERT INTO content_items (practice_id, slug, kind, title) VALUES (%s,%s,%s,%s) RETURNING *",
            (pid, slug, kind, title),
        )
        db.execute(
            """
            INSERT INTO content_versions
                (item_id, practice_id, version, body, checksum, state, author_user_id, approver_user_id,
                 approved_at, activated_at)
            VALUES (%s,%s,1,%s,%s,'active',%s,%s, now() - interval '30 days', now() - interval '29 days')
            """,
            (item["id"], pid, body, __import__("hashlib").sha256(body.encode()).hexdigest(),
             staff_ids["practice_manager"], doctor_id),
        )

    # ------------------------------------------------------------------- rules
    rule_set = db.insert(
        "INSERT INTO rule_sets (practice_id, name) VALUES (%s,'Baseline response profile') RETURNING *",
        (pid,),
    )
    db.execute(
        """
        INSERT INTO rule_versions
            (rule_set_id, practice_id, version, definition, checksum, state, tests_passed,
             author_user_id, approver_user_id, approved_at, activated_at)
        VALUES (%s,%s,1,%s,%s,'active',true,%s,%s, now() - interval '28 days', now() - interval '28 days')
        """,
        (rule_set["id"], pid, json.dumps(RULES_DEFINITION),
         __import__("hashlib").sha256(json.dumps(RULES_DEFINITION, sort_keys=True).encode()).hexdigest(),
         staff_ids["practice_manager"], doctor_id),
    )

    # ------------------------------------------------------- care event history
    history = [
        ("PMS-1041", "visit", "Adjustment visit — upper arch wire 0.016 NiTi, elastics reinforced", 54, "both"),
        ("PMS-1041", "note", "Hygiene coaching repeated; disclosing showed missed posterior surfaces", 40, "both"),
        ("PMS-1041", "note", "Photographs taken; upper arch aligning to plan", 3, "both"),
        ("PMS-1041", "report_submitted", "Problem reported: bracket rubbing on cheek", 9, "both"),
        ("PMS-1041", "triage_decision", "Clinician reviewed your report — soon priority", 9, "both"),
        ("PMS-1074", "visit", "Wire change and lower bracket re-bond", 41, "both"),
        ("PMS-1074", "note", "Composite build-up on 36; occlusion settling", 41, "staff"),
        ("PMS-1085", "visit", "Aligner stage 14 delivered, tracking well", 34, "both"),
        ("PMS-1085", "check_in", "Check-in: pain 2/10, hygiene 4/5", 1, "both"),
    ]
    for ref, etype, summary, days_ago, vis in history:
        emit_event(
            practice_id=pid, patient_id=patient_ids[ref], event_type=etype, summary=summary,
            payload={"seeded": True}, visibility=vis, actor_user_id=doctor_id,
            recorded_at=today - timedelta(days=days_ago),
        )

    # ------------------------------------------------------------------- cards
    def card(ref, ctype, title, context, state, role, priority, hours_due, source_type=None, source_id=None):
        membership = db.fetch_value(
            """
            SELECT pm.id FROM practice_memberships pm JOIN membership_roles mr ON mr.membership_id = pm.id
             WHERE pm.practice_id = %s AND mr.role = %s AND pm.status='active' LIMIT 1
            """,
            (pid, role),
        )
        return db.insert(
            """
            INSERT INTO cards (practice_id, patient_id, card_type, title, context, state, owner_role,
                               owner_membership_id, priority, due_at, source_type, source_id, evidence)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s, now() + (%s || ' hours')::interval, %s,%s,%s)
            RETURNING *
            """,
            (pid, patient_ids.get(ref), ctype, title, context, state, role, membership, priority,
             str(hours_due), source_type, source_id,
             json.dumps({"allowed_results": ["assessed_no_change", "plan_changed", "visit_added", "escalated_to_doctor"]})),
        )

    card("PMS-1041", "clinical_review", "Review: bracket rubbing on cheek", "pain · reported moderate · rule R-BROKEN",
         "available", "orthodontist", "soon", 3)
    card("PMS-1074", "chair_prep", "Prepare chair 1 for bracket repair", "Broken lower bracket reported yesterday",
         "acknowledged", "assistant", "routine", 5)
    card("PMS-1096", "patient_outreach", "Call family about missed retainer check", "Two reminders unopened",
         "in_progress", "front_desk", "routine", -6)
    card(None, "patient_outreach", "Confirm tomorrow's bonding appointment", "Consent form outstanding",
         "available", "front_desk", "routine", 18)
    card("PMS-1085", "brief_signoff", "Sign visit brief — Maya Chen", "Brief generated for chairside review",
         "awaiting_signoff", "orthodontist", "routine", 8)
    closed = card("PMS-1052", "clinical_review", "Review: aligner not tracking", "broken_appliance · rule R-BROKEN",
                  "closed", "orthodontist", "soon", -30)
    db.execute(
        "UPDATE cards SET result_code = 'visit_added', result_note = 'Added 20-minute tracking check', closed_at = now() - interval '2 days' WHERE id = %s",
        (closed["id"],),
    )

    # ----------------------------------------------------------------- reports
    report = db.insert(
        """
        INSERT INTO problem_reports
            (practice_id, patient_id, created_by, title, description, category, severity_hint, status)
        VALUES (%s,%s,%s,'Bracket rubbing on the inside of my cheek',
                'The lower right bracket has started catching my cheek when I eat. It has been sore since yesterday evening.',
                'broken_appliance','moderate','new') RETURNING *
        """,
        (pid, patient_ids["PMS-1041"], staff_ids["front_desk"]),
    )
    emit_event(
        practice_id=pid, patient_id=patient_ids["PMS-1041"], event_type="report_submitted",
        summary="Problem reported: Bracket rubbing on the inside of my cheek",
        payload={"report_id": str(report["id"]), "category": "broken_appliance", "severity": "moderate"},
        visibility="both", actor_user_id=staff_ids["front_desk"], source_type="problem_report",
        source_id=str(report["id"]), recorded_at=today - timedelta(hours=6),
    )
    db.execute("UPDATE cards SET source_type='problem_report', source_id=%s WHERE title LIKE 'Review: bracket%%'",
               (str(report["id"]),))

    closed_report = db.insert(
        """
        INSERT INTO problem_reports
            (practice_id, patient_id, created_by, title, description, category, severity_hint, status,
             urgency, triage_note, approved_instruction, triaged_by, triaged_at, created_at)
        VALUES (%s,%s,%s,'Aligner feels tight on the left side',
                'Stage 12 tray is much tighter than usual on the upper left.','pain','mild','closed',
                'routine','Reviewed with photos; expected tracking tightness.',
                'This sounds manageable at home. Continue your normal cleaning routine, keep aligners or trays in as instructed, and mention it at your next visit.',
                %s, now() - interval '3 days', now() - interval '3 days 2 hours') RETURNING *
        """,
        (pid, patient_ids["PMS-1085"], doctor_id, doctor_id),
    )
    emit_event(
        practice_id=pid, patient_id=patient_ids["PMS-1085"], event_type="triage_decision",
        summary="Clinician reviewed your report — routine priority",
        payload={"report_id": str(closed_report["id"]), "urgency": "routine"},
        visibility="both", actor_user_id=doctor_id, source_type="problem_report",
        source_id=str(closed_report["id"]), recorded_at=today - timedelta(days=3),
    )

    # ------------------------------------------------------- promises + bookings
    for ref, text, hours, state in (
        ("PMS-1041", "Call Jordan back about the repair slot", -4, "open"),
        ("PMS-1085", "Send aligner stage 15 instructions", 26, "open"),
        ("PMS-1118", "Confirm retention records transfer", -26, "missed"),
    ):
        db.execute(
            """
            INSERT INTO promises (practice_id, patient_id, text, owner_membership_id, due_at, state)
            VALUES (%s,%s,%s,%s, now() + (%s || ' hours')::interval, %s)
            """,
            (pid, patient_ids[ref], text, db.fetch_value(
                "SELECT pm.id FROM practice_memberships pm JOIN membership_roles mr ON mr.membership_id=pm.id WHERE pm.practice_id=%s AND mr.role='front_desk' LIMIT 1", (pid,)),
             str(hours), state),
        )
    db.execute(
        """
        INSERT INTO bookings (practice_id, patient_id, reason, requested_for, priority, state)
        VALUES (%s,%s,'Bracket repair — cheek irritation', (now() + interval '2 days')::date, 'soon', 'queued')
        """,
        (pid, patient_ids["PMS-1041"]),
    )

    # ---------------------------------------------------------------- tasks
    for ref, title, detail, hours in (
        ("PMS-1041", "Wear elastics 20 hours a day", "Change them after lunch and before bed.", 20),
        ("PMS-1085", "Move to aligner stage 15 on Thursday", "Wear the new tray at night for two nights first.", 48),
        ("PMS-1074", "Salt-water rinse twice a day", "After brushing, for five days.", 12),
    ):
        db.execute(
            """
            INSERT INTO patient_tasks (practice_id, patient_id, title, detail, due_at, created_by)
            VALUES (%s,%s,%s,%s, now() + (%s || ' hours')::interval, %s)
            """,
            (pid, patient_ids[ref], title, detail, str(hours), doctor_id),
        )

    # ------------------------------------------------------------- messaging
    db.execute(
        """
        INSERT INTO messages (practice_id, patient_id, author_user_id, audience, body, published_at)
        VALUES (%s,%s,%s,'family',%s, now() - interval '5 days')
        """,
        (pid, patient_ids["PMS-1041"], doctor_id,
         "Great progress at the last visit — the upper arch is aligning well. Keep the elastics going and we will see you next month."),
    )
    db.execute(
        """
        INSERT INTO messages (practice_id, patient_id, author_user_id, audience, body, published_at)
        VALUES (%s,%s,%s,'staff',%s, now() - interval '1 day')
        """,
        (pid, patient_ids["PMS-1096"], staff_ids["front_desk"],
         "Family asked for a quieter chair time. Please seat in chair 3 rather than the open bay."),
    )

    # ------------------------------------------------------------- notifications
    for channel, template, rendered, hours in (
        ("sms", "appointment_confirmed", "Your visit is confirmed for tomorrow at 15:00.", -20),
        ("sms", "triage_reply", "Your orthodontic team replied to your report.", -6),
        ("email", "weekly_digest", "Your weekly care summary is ready.", -48),
    ):
        db.execute(
            """
            INSERT INTO notification_commands
                (practice_id, patient_id, channel, template_id, rendered, state, not_before,
                 dedupe_key, provider, created_at)
            VALUES (%s,%s,%s,%s,%s,'sent', now() + (%s || ' hours')::interval,%s,'generic-sms', now() + (%s || ' hours')::interval)
            ON CONFLICT DO NOTHING
            """,
            (pid, patient_ids["PMS-1041"], channel, template, rendered, str(hours),
             f"seed-{template}-{channel}", str(hours)),
        )
    db.execute(
        """
        INSERT INTO notification_commands
            (practice_id, patient_id, channel, template_id, rendered, state, not_before,
             dedupe_key, provider, blocked_reason)
        VALUES (%s,%s,'sms','appointment_reminder','Reminder: visit tomorrow at 15:00.',
                'queued', now() + interval '9 hours','seed-quiet-1','generic-sms','quiet_hours')
        """,
        (pid, patient_ids["PMS-1074"]),
    )

    # --------------------------------------------------------------- import
    batch = db.insert(
        """
        INSERT INTO imports (practice_id, filename, sha256, state, mapping, row_count, ok_count,
                            error_count, created_by, committed_at, committed_by)
        VALUES (%s,'pms_export_2026-11-28.csv',%s,'committed',%s,18,17,1,%s, now() - interval '4 days', %s)
        RETURNING *
        """,
        (pid, "9f2c" + "a" * 60, json.dumps({"columns": ["external_ref", "first_name", "last_name", "dob"]}),
         staff_ids["front_desk"], staff_ids["front_desk"]),
    )
    db.execute(
        """
        INSERT INTO import_rows (import_id, row_number, raw, normalized, status, issues)
        VALUES (%s, 7, %s, %s, 'error', %s)
        """,
        (batch["id"], json.dumps({"external_ref": "PMS-1130", "first_name": "Ava", "last_name": ""}),
         json.dumps({"external_ref": "PMS-1130", "first_name": "Ava"}), json.dumps(["last_name is required"])),
    )

    # ------------------------------------------------------------ audit/grants
    db.execute(
        """
        INSERT INTO support_grants (practice_id, subject_email, granted_by, scope, ticket_ref, reason, expires_at)
        VALUES (%s,'support@wzdm.health',%s,'Read-only access to import reconciliation screens','WZDM-241',
                'Investigate a duplicate mapping reported by the front desk', now() + interval '36 hours')
        """,
        (pid, staff_ids["practice_manager"]),
    )
    db.execute(
        """
        INSERT INTO audit_entries (practice_id, actor_user_id, actor_email, action, resource_type,
                                   resource_id, outcome, metadata)
        VALUES (%s,%s,'priya@wzdm.health','auth.login','session',NULL,'allow',%s)
        """,
        (pid, staff_ids["practice_manager"], json.dumps({"device": "practice workstation"})),
    )
    db.execute(
        """
        INSERT INTO audit_entries (practice_id, actor_user_id, actor_email, action, resource_type,
                                   resource_id, outcome, metadata)
        VALUES (%s,%s,'dana@wzdm.health','admin.workforce','membership',NULL,'deny',%s)
        """,
        (pid, staff_ids["front_desk"], json.dumps({"reason": "role does not include admin.workforce"})),
    )

    db.close_pool()
    print("[seed] done. Sign in with any account below, password:", PASSWORD)
    for email, name, role, _title, _mfa in STAFF:
        print(f"   staff   {email:32s} {role}")
    print("   family  jordan.rowan@example.com      guardian (Amelia Rowan)")
    print("   family  maya.chen@example.com         patient  (Maya Chen)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
