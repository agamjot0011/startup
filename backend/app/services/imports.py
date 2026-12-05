"""PMS CSV import: quarantine, dry run, validation, atomic commit, reconciliation."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import date, datetime, timezone
from typing import Any

from .. import db
from ..errors import AppError, not_found

REQUIRED = ["external_ref", "first_name", "last_name"]
OPTIONAL = [
    "dob", "email", "phone", "treatment_start", "expected_finish",
    "next_visit", "appliance", "status", "provider",
]
TEMPLATE_COLUMNS = REQUIRED + OPTIONAL


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{value}' is not a recognised date")


def _normalise(raw: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    clean = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
    for field in REQUIRED:
        if not clean.get(field):
            issues.append(f"{field} is required")

    out: dict[str, Any] = {
        "external_ref": clean.get("external_ref") or None,
        "first_name": clean.get("first_name") or None,
        "last_name": clean.get("last_name") or None,
        "email": clean.get("email") or None,
        "phone": clean.get("phone") or None,
        "appliance": clean.get("appliance") or None,
        "status": (clean.get("status") or "active").lower(),
        "provider": clean.get("provider") or None,
    }
    if out["status"] not in {"active", "retention", "completed", "inactive"}:
        issues.append(f"status '{out['status']}' is not recognised")
        out["status"] = "active"

    for field in ("dob", "treatment_start", "expected_finish"):
        try:
            out[field] = _parse_date(clean.get(field))
        except ValueError as exc:
            issues.append(str(exc))
            out[field] = None
    try:
        out["next_visit"] = _parse_date(clean.get("next_visit"))
    except ValueError as exc:
        issues.append(str(exc))
        out["next_visit"] = None
    return out, issues


def register(practice_id: str, filename: str, content: bytes, user_id: str | None) -> dict[str, Any]:
    digest = hashlib.sha256(content).hexdigest()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise AppError("bad_encoding", "The file must be UTF-8 encoded CSV.", 422)

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise AppError("empty_file", "No header row found.", 422)
    headers = [h.strip().lower() for h in reader.fieldnames]
    missing = [h for h in REQUIRED if h not in headers]
    if missing:
        raise AppError(
            "missing_columns",
            f"Missing required columns: {', '.join(missing)}",
            422,
            {"found": headers, "required": REQUIRED},
        )

    batch = db.insert(
        """
        INSERT INTO imports (practice_id, filename, sha256, state, mapping, created_by)
        VALUES (%s,%s,%s,'dry_run',%s,%s) RETURNING *
        """,
        (practice_id, filename, digest, json.dumps({"columns": headers}), user_id),
    )

    seen_refs: set[str] = set()
    rows_in = list(reader)
    ok = errors = 0
    for idx, raw in enumerate(rows_in, start=2):
        normalised, issues = _normalise(raw)
        ref = normalised.get("external_ref")
        if ref and ref in seen_refs:
            issues.append("duplicate external_ref inside this file")
        if ref:
            seen_refs.add(ref)
        if ref:
            existing = db.fetch_one(
                "SELECT id FROM patients WHERE practice_id = %s AND external_ref = %s",
                (practice_id, ref),
            )
            if existing:
                normalised["matched_patient_id"] = str(existing["id"])
        status = "ok" if not issues else "error"
        ok += status == "ok"
        errors += status == "error"
        db.execute(
            """
            INSERT INTO import_rows (import_id, row_number, raw, normalized, status, issues)
            VALUES (%s,%s,%s,%s,%s,%s)
            """,
            (batch["id"], idx, json.dumps(raw, default=str),
             json.dumps(normalised, default=str), status, json.dumps(issues)),
        )

    db.execute(
        "UPDATE imports SET row_count = %s, ok_count = %s, error_count = %s WHERE id = %s",
        (len(rows_in), ok, errors, batch["id"]),
    )
    return detail(str(batch["id"]))


def detail(import_id: str) -> dict[str, Any]:
    batch = db.fetch_one("SELECT * FROM imports WHERE id = %s", (import_id,))
    if not batch:
        raise not_found("import")
    rows = db.fetch_all(
        "SELECT * FROM import_rows WHERE import_id = %s ORDER BY row_number",
        (import_id,),
    )
    batch["mapping"] = db.as_json(batch["mapping"])
    for row in rows:
        row["raw"] = db.as_json(row["raw"])
        row["normalized"] = db.as_json(row["normalized"])
        row["issues"] = db.as_json(row["issues"])
    return {"batch": batch, "rows": rows}


def commit(import_id: str, user_id: str | None) -> dict[str, Any]:
    batch = db.fetch_one("SELECT * FROM imports WHERE id = %s", (import_id,))
    if not batch:
        raise not_found("import")
    if batch["state"] == "committed":
        raise AppError("already_committed", "This package was already committed.", 409)

    rows = db.fetch_all(
        "SELECT * FROM import_rows WHERE import_id = %s AND status = 'ok' ORDER BY row_number",
        (import_id,),
    )
    created = updated = 0
    from ..events import emit_event

    for row in rows:
        data = db.as_json(row["normalized"])
        payload = {
            "practice_id": batch["practice_id"],
            "external_ref": data["external_ref"],
            "first_name": data["first_name"],
            "last_name": data["last_name"],
            "date_of_birth": data.get("dob"),
            "email": data.get("email"),
            "phone": data.get("phone"),
            "status": data.get("status") or "active",
            "treatment_start": data.get("treatment_start"),
            "expected_finish": data.get("expected_finish"),
            "next_visit_at": data.get("next_visit"),
            "appliance": data.get("appliance"),
        }
        existing = db.fetch_one(
            "SELECT id FROM patients WHERE practice_id = %s AND external_ref = %s",
            (batch["practice_id"], data["external_ref"]),
        )
        if existing:
            db.execute(
                """
                UPDATE patients SET first_name=%s, last_name=%s, date_of_birth=%s, email=%s,
                       phone=%s, status=%s, treatment_start=%s, expected_finish=%s,
                       next_visit_at=%s, appliance=%s, updated_at=now()
                 WHERE id=%s
                """,
                (payload["first_name"], payload["last_name"], payload["date_of_birth"],
                 payload["email"], payload["phone"], payload["status"],
                 payload["treatment_start"], payload["expected_finish"],
                 payload["next_visit_at"], payload["appliance"], existing["id"]),
            )
            patient_id = existing["id"]
            updated += 1
        else:
            new_row = db.insert(
                """
                INSERT INTO patients
                    (practice_id, external_ref, first_name, last_name, date_of_birth, email, phone,
                     status, treatment_start, expected_finish, next_visit_at, appliance)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                """,
                (payload["practice_id"], payload["external_ref"], payload["first_name"],
                 payload["last_name"], payload["date_of_birth"], payload["email"], payload["phone"],
                 payload["status"], payload["treatment_start"], payload["expected_finish"],
                 payload["next_visit_at"], payload["appliance"]),
            )
            patient_id = new_row["id"]
            created += 1

        db.execute("UPDATE import_rows SET status = 'committed' WHERE id = %s", (row["id"],))
        emit_event(
            practice_id=batch["practice_id"],
            patient_id=str(patient_id),
            event_type="pms_import",
            summary=f"PMS record reconciled from {batch['filename']}",
            payload={"external_ref": data["external_ref"], "import_id": str(import_id)},
            visibility="staff",
            actor_user_id=user_id,
            source_type="pms_import",
            source_id=str(import_id),
        )

    db.execute(
        "UPDATE imports SET state = 'committed', committed_at = now(), committed_by = %s WHERE id = %s",
        (user_id, import_id),
    )
    db.execute(
        """
        INSERT INTO job_runs (practice_id, job_type, state, detail)
        VALUES (%s,'pms_import_commit','ok',%s)
        """,
        (batch["practice_id"], json.dumps({"import_id": str(import_id), "created": created, "updated": updated})),
    )
    result = detail(import_id)
    result["summary"] = {"created": created, "updated": updated,
                         "skipped": int(batch["error_count"])}
    return result
