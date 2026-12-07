"""Seed the Phase 2 extension with demo data.

Idempotent: re-running adds nothing twice. Loads after ``scripts.seed`` so the
practice and patients already exist. Everything it writes is synthetic.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402
from app.services import badge as badge_service  # noqa: E402
from app.services import competency as competency_service  # noqa: E402
from app.services import referrals as referral_service  # noqa: E402
from app.services import retention as retention_service  # noqa: E402
from app.services import scheduling as scheduling_service  # noqa: E402
from app.services.provisioning import ensure_practice_defaults  # noqa: E402

SLUG = "sachdeva-orthodontics"


def _safe(fn, label: str = ""):
    """Run one seeding step; a dropped remote connection must not stop the rest."""
    try:
        return fn()
    except Exception as exc:  # pragma: no cover - demo data path
        print(f"[seed2] step failed{f' ({label})' if label else ''}: "
              f"{type(exc).__name__}: {str(exc)[:120]}")
        return None


def main() -> int:
    practice = db.fetch_one("SELECT * FROM practices WHERE slug = %s", (SLUG,))
    if not practice:
        print("[seed2] base practice missing — run `python -m scripts.seed` first.")
        return 2
    pid = str(practice["id"])
    print("[seed2] practice", pid)

    print("[seed2] provisioning:", _safe(lambda: ensure_practice_defaults(pid), "provisioning"))

    doctor = db.fetch_one("SELECT id FROM users WHERE email = 'rohit@wzdm.health'")
    doctor_id = str(doctor["id"]) if doctor else None

    # ---------------------------------------------------------- referring dentists
    for name, practise, email in (
        ("Dr. Helen Marsh", "Marsh Family Dental", "helen.marsh@example.com"),
        ("Dr. Victor Rao", "Rao Dental Studio", "victor.rao@example.com"),
    ):
        exists = db.fetch_one(
            "SELECT id FROM referring_dentists WHERE practice_id = %s AND full_name = %s",
            (pid, name),
        )
        if not exists:
            referral_service.add_dentist(pid, {
                "full_name": name, "practice_name": practise,
                "email": email, "preferred_channel": "email",
            })

    # ------------------------------------------------------------- retention plans
    for ref, debond in (("PMS-1118", date(2025, 12, 1)), ("PMS-1074", date(2026, 6, 30))):
        patient = db.fetch_one(
            "SELECT id FROM patients WHERE practice_id = %s AND external_ref = %s", (pid, ref)
        )
        if patient:
            try:
                plan = retention_service.enrol(pid, str(patient["id"]), debond_date=debond,
                                              actor=doctor_id)
                print(f"[seed2] retention {ref}: {plan['status']} ({len(plan['events'])} events)")
            except Exception as exc:  # pragma: no cover - demo data
                print(f"[seed2] retention {ref} skipped: {type(exc).__name__} {exc}")

    # ----------------------------------------------------- check-ins for scheduling
    check_in_seed = [
        ("PMS-1041", {"adjustment_due": True, "broken_appliance": False, "pain": "none"}),
        ("PMS-1074", {"adjustment_due": False, "broken_appliance": True, "pain": "mild"}),
        ("PMS-1085", {"adjustment_due": False, "broken_appliance": False, "pain": "none"}),
    ]
    import json

    for ref, payload in check_in_seed:
        patient = db.fetch_one(
            "SELECT id FROM patients WHERE practice_id = %s AND external_ref = %s", (pid, ref)
        )
        if not patient:
            continue
        exists = db.fetch_one("SELECT id FROM check_ins WHERE patient_id = %s", (patient["id"],))
        if exists:
            continue
        db.execute(
            """
            INSERT INTO check_ins (practice_id, patient_id, payload)
            VALUES (%s,%s,%s)
            """,
            (pid, patient["id"], json.dumps(payload)),
        )
        try:
            rec = scheduling_service.recommend(pid, str(patient["id"]), actor=doctor_id)
            print(f"[seed2] visit for {ref}: {rec['visit_type']} {rec['duration_minutes']}m")
        except Exception as exc:  # pragma: no cover
            print(f"[seed2] visit for {ref} skipped: {exc}")

    # ------------------------------------------------------------------- protocols
    protocols = {
        "chair_prep": "retainer-care",
        "patient_outreach": "routine-reassurance",
        "clinical_review": "hygiene-coaching",
    }
    for card_type, slug in protocols.items():
        item = db.fetch_one(
            "SELECT id FROM content_items WHERE practice_id = %s AND slug = %s", (pid, slug)
        )
        if item:
            try:
                competency_service.attach(pid, card_type, str(item["id"]), ["assistant"], doctor_id)
            except Exception as exc:  # pragma: no cover
                print(f"[seed2] protocol {card_type} skipped: {exc}")
    print("[seed2] competency:", _safe(lambda: competency_service.recompute(pid)))

    # ---------------------------------------------------------------------- badge
    # A small practice still needs a defensible sample before it can publish a
    # public claim, so add a handful of already-triaged reports inside the
    # window. They are clearly synthetic and exist only in the demo dataset.
    extra = [
        ("PMS-1041", "Elastic hook rubbing", "routine", 2, 2),
        ("PMS-1085", "Retainer feels tight", "routine", 6, 3),
        ("PMS-1052", "Wire poking at the back", "soon", 10, 4),
        ("PMS-1063", "Question about headgear wear", "routine", 20, 5),
        ("PMS-1096", "Bracket came off lower left", "soon", 26, 3),
        ("PMS-1107", "Sore spot after adjustment", "routine", 34, 6),
        ("PMS-1041", "Retainer cleaning advice", "routine", 42, 8),
        ("PMS-1085", "Photo check before next visit", "routine", 50, 9),
    ]
    already_seeded = db.fetch_one(
        "SELECT id FROM problem_reports WHERE practice_id = %s AND title = 'Elastic hook rubbing'",
        (pid,),
    )
    if not already_seeded:
        for ref, title, urgency, hours_ago, answer_hours in extra:
            patient = db.fetch_one(
                "SELECT id, first_name, last_name FROM patients WHERE practice_id = %s AND external_ref = %s",
                (pid, ref),
            )
            if not patient:
                continue
            db.execute(
                """
                INSERT INTO problem_reports
                    (practice_id, patient_id, created_by, title, description, category,
                     severity_hint, status, urgency, triage_note, triaged_by, triaged_at, created_at)
                VALUES (%s,%s,%s,%s,%s,'other','mild','triaged',%s,
                        'Reviewed and answered by the clinical team.',%s,
                        now() - (%s || ' hours')::interval,
                        now() - (%s || ' hours')::interval)
                """,
                (pid, patient["id"], doctor_id, title,
                 f"{title}. Reported by the family and answered by the practice.",
                 urgency, doctor_id, str(hours_ago - answer_hours), str(hours_ago)),
            )

    try:
        evaluation = badge_service.evaluate(pid)
        print(f"[seed2] badge: {evaluation['status']} ({evaluation['numerator']}/{evaluation['denominator']})")
        if evaluation["status"] != "not_yet_eligible":
            badge_service.publish(pid, doctor_id)
    except Exception as exc:  # pragma: no cover
        print(f"[seed2] badge skipped: {exc}")

    # ---------------------------------------------------------- referral draft+sign
    dentist = db.fetch_one(
        "SELECT id FROM referring_dentists WHERE practice_id = %s ORDER BY full_name LIMIT 1", (pid,)
    )
    patient = db.fetch_one(
        "SELECT id FROM patients WHERE practice_id = %s AND external_ref = 'PMS-1041'", (pid,)
    )
    if dentist and patient:
        already = db.fetch_one(
            "SELECT id FROM referral_reports WHERE practice_id = %s AND patient_id = %s",
            (pid, patient["id"]),
        )
        if not already:
            report = referral_service.draft(
                pid, str(patient["id"]), str(dentist["id"]), "mid", doctor_id
            )
            referral_service.sign(report["id"], pid, doctor_id)
            print(f"[seed2] referral draft signed: {report['id']}")

    print("[seed2] done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
