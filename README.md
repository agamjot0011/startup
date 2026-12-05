# WZDM LiveRecord — Phase 1

The Phase 1 alpha of WZDM LiveRecord: an active orthodontic record that keeps the chair, the
front desk and the family on one timeline, with human triage, governed content and a loop
console that proves nothing is quietly dropped.

Built from the Phase 1 handbook: one patient record, one care circle, one queue per role, and
no autonomous clinical decisions anywhere in the product.

```
agamjot singh/
├── backend/     FastAPI + PostgreSQL (Supabase) — API, domain rules, ledger, jobs
└── frontend/    React 19 + Vite + TypeScript — staff application and family PWA
```

---

## 1. What is actually in this build

| Area | Delivered |
| --- | --- |
| Identity | Invite-only activation, password login, TOTP MFA, secure server sessions with idle + absolute expiry, practice context selection, recovery, session revocation, lockout |
| Authorisation | Server-side RBAC/ABAC: six practice roles, capability matrix, patient-scope checks through verified guardian links, front-desk redaction |
| Care record | Append-only care events with hash chaining, staff/family projections, linked corrections that never rewrite history |
| Reports | Family problem report with optional photo, deterministic rule suggestion, **human** urgency decision, approved-instruction reply published to the family feed |
| Loops | Ten-part card contract, typed outcomes, state machine (available → acknowledged → in progress → awaiting sign-off → closed), reassignment, reschedule, overdue escalation |
| Chairside | Chair card with checklist captures, visit brief built from everything since the last completed visit, doctor sign-off locked to a snapshot hash |
| Front desk | Booking queue with chair-conflict detection, promise tracker that turns a missed promise into a loop |
| Operations | Daily huddle, loop report, alert budget with quiet hours and deduplication, metric snapshots |
| PMS | CSV import with quarantine, dry run, per-row validation, atomic commit, care event per applied row, reconciliation view |
| Governance | Versioned routing rules (author ≠ approver, golden-route tests before submission), content library with approval, activation and safety withdrawal, readiness checks, audit trail, scoped support grants, checksummed record exports |
| Family app | Home, today, tasks, structured check-ins, timeline, messages, weekly digest, consent and sharing controls, static emergency route |

Not built (deliberately, and stated in the handbook): autonomous urgency, clinical image
analysis, SMS/email vendor delivery (queued behind the generic provider interface), AWS
infrastructure, G4 independent assurance.

## 2. Prerequisites

- Python 3.13
- Node.js 20+ (tested on 26)
- A Supabase project (Postgres 15+) — or nothing at all, for the offline demo

## 3. Run it

### A. Offline demo (no credentials needed)

```bat
start-demo.bat
```

Starts a local PostgreSQL (PGlite, real Postgres, data stays on this machine), applies the
schema, seeds the demo practice and serves the app on <http://localhost:8000>.

### B. Supabase (the real database)

1. Supabase dashboard → **Project Settings → Database → Connection string** → choose the
   **Session pooler** tab. (The *Direct connection* host is IPv6-only and will not resolve on
   many networks.)
2. Paste that whole URI — password included — as one line into `backend/.secrets/db_url.txt`.
3. Run `start.bat`.

It first runs a preflight (`scripts/check_db.py`) that names the exact problem if the connection
fails, then migrates the schema (into a `liverecord` schema, so it never collides with anything
else in your project), seeds the demo practice, and serves the app on <http://localhost:8000>.

Prefer to keep the password separate? Put it alone in `backend/.secrets/db_password.txt` and set
`SUPABASE_DB_POOLER` in `.env` — the app substitutes it for the `***` placeholder. Delete
`db_url.txt` to fall back to the offline demo.

Step-by-step, with screenshots of where to click: `backend/.secrets/HOW_TO_CONNECT_SUPABASE.txt`.

**Currently connected to:** project `ofbrrmhgkcjvmoheqogn`, region **ap-southeast-2 (Sydney)**,
via the session pooler. The schema `liverecord` holds 38 tables and the seeded demo practice.

> **Latency warning.** This project is in Sydney and measures ~1.4 s per database round trip from
> India — a sign-in takes ~10 s and a screen load 4–15 s. Nothing is broken; it is distance.
> Creating the project in **Mumbai (ap-south-1)** instead gives roughly a tenfold improvement.
> To switch: put the new project's session-pooler URI in `backend/.secrets/db_url.txt`, run
> `python -m scripts.migrate` and `python -m scripts.seed`, then restart.

### C. Development (hot reload)

```bash
cd backend
./.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000

cd frontend
npm run dev        # http://localhost:5174, proxies /v1 to :8000
```

## 4. Configure from scratch

```bash
# backend
cd backend
py -3.13 -m venv .venv
./.venv/Scripts/python -m pip install -r requirements.txt
./.venv/Scripts/python -m scripts.migrate     # creates schema "liverecord"
./.venv/Scripts/python -m scripts.seed        # demo practice, staff, patients, content, rules
./.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev          # http://localhost:5174  (proxies /v1 to :8000)
```

Production single-process:

```bash
cd frontend && npm run build
cd ../backend && ./.venv/Scripts/python -m uvicorn app.main:app --port 8000
# open http://localhost:8000 — FastAPI serves the built SPA
```

Scripts at the project root: `start.bat` (Supabase), `start-demo.bat` (offline demo),
`start.sh` (macOS/Linux).

## 5. Sign in

Seed password for every demo account: `LiveRecord!2026`

| Account | Role | What to look at |
| --- | --- | --- |
| `rohit@wzdm.health` | Orthodontist | Triage, visit brief sign-off, rules and content approval |
| `priya@wzdm.health` | Practice manager | Workforce, readiness, audit, support grants |
| `marcus@wzdm.health` | Clinical assistant | Chair captures, inbox |
| `dana@wzdm.health` | Front desk | Booking, promises, PMS import |
| `jordan.rowan@example.com` | Guardian | Family home, report a problem, consent |
| `maya.chen@example.com` | Patient (adult) | Own record and check-ins |

MFA is available but not pre-enrolled, so demo sign-in is one step. To try it: **Workforce →
Your security → Enrol MFA**, then sign out and back in — the app now demands a six-digit code.

## 6. Verify

```bash
cd backend
./.venv/Scripts/python -m pytest -q
```

The suite exercises identity, redaction, cross-role denials, the report→triage→reply flow,
card state transitions, ledger corrections, brief signature locking, import dry-run/commit
and conflict detection, rule approval separation, content withdrawal, readiness and audit.

Tests run in their own schema (`liverecord_test`), which is dropped and rebuilt at the start of
every session — repeated runs are deterministic and the demo practice is never touched. To point
the suite somewhere else:

```bash
TEST_DB_SCHEMA=liverecord_ci ./.venv/Scripts/python -m pytest -q
```

Verified passing against PostgreSQL 17 and against the PGlite demo database.

## 7. Demo script (5 minutes)

1. Sign in as `jordan.rowan@example.com` → **Report a problem** → pick “Broken appliance”,
   describe it, send. Note that no urgency question is asked.
2. Sign in as `rohit@wzdm.health` → **Triage queue** → open the report. The rule suggestion is
   shown; set urgency to *soon*, choose an approved instruction, save.
3. Back as the guardian → the timeline now shows the clinician decision and the reply.
4. As the orthodontist → **Chair list** → **Visit brief** for a visit → sign it. Change the
   record afterwards and the signature is rejected as stale.
5. As `dana@wzdm.health` → **PMS import** → upload the CSV template with one broken row → see
   the row-level errors → commit the clean rows.
6. As `priya@wzdm.health` → **Practice readiness** → see checks computed from live data, then
   **Audit and access** for the trail of everything above.

## 8. Design decisions worth knowing

- **Deterministic, not generative.** The rule engine evaluates a whitelisted fact vocabulary
  with explicit precedence; there is no model in the clinical path.
- **Authority is never imported.** A CSV row or an invitation cannot create a guardian
  relationship; only `verified` links grant access, and revocation kills live sessions.
- **Closing needs a typed outcome.** Cards cannot be closed by delivery or by a free-text note
  alone.
- **Photos are quarantined.** JPG/PNG/WebP only, size-capped, stored privately, served through
  an authenticated route, never analysed.
- **Quiet hours are a product feature.** Non-urgent prompts wait; urgent clinical replies do not.

## 9. Layout

```
backend/
  app/
    main.py            app factory, static SPA, health
    config.py          env, schema
    db.py              psycopg pool + helpers
    security.py        scrypt, TOTP, tokens, hashes
    deps.py            sessions, capabilities, patient scope, audit
    events.py          care ledger, notifications, quiet hours
    services/          routing, cards, imports, metrics
    routers/           auth, patients, reports, cards, clinical, frontdesk,
                       operations, imports, messaging, admin
  migrations/001_schema.sql
  scripts/{migrate,seed}.py
  tests/
frontend/src/
  lib/                 api client, auth context, formatting, async hook
  components/          shell + UI kit
  pages/               auth, public, family, staff, admin
```

Confidentiality: this repository contains no patient data. The seed data is synthetic.
