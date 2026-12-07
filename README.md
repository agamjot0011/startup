# WZDM LiveRecord — Phase 1 + Care Circle Extension

The Phase 1 alpha of WZDM LiveRecord: an active orthodontic record that keeps the chair, the
front desk and the family on one timeline, with human triage, governed content and a loop
console that proves nothing is quietly dropped — now extended with seven revenue and retention
features built on that same ledger.

Built from the Phase 1 handbook and the Phase 2 development plan: one patient record, one care
circle, one queue per role, and no autonomous clinical decisions anywhere in the product.

```
agamjot singh/
├── backend/     FastAPI + PostgreSQL (Supabase) — API, domain rules, ledger, jobs
├── frontend/    React 19 + Vite + TypeScript — staff application and family PWA
├── database/    canonical schema for the Supabase SQL editor
└── docs/        screenshots and review plans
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
| **Dollar Dashboard** | Loops converted to chair minutes and money from owner-supplied, versioned assumptions; each figure expands to the event ids behind it; finalised periods are immutable snapshots |
| **Retainer-for-Life** | Enrolment at debond, six- and twelve-month photographic check-ins, clinician review with typed outcome, one-tap replacement, annual fee schedule, overdue sweep into ordinary front-desk cards |
| **Visit-light scheduling** | Deterministic visit-type rules derive duration and preferred window from the last check-in; recommends, never books; after-school utilisation measured from real appointments |
| **Verified Response badge** | Public claim computed from the hash-chained ledger, published with its denominator, refuses thin samples, lapses automatically |
| **New-Assistant mode** | Approved protocol attached per card type, competence derived from card history (no reassignment, no block, no escalation), time-to-independent as a number |
| **Referring-dentist report** | Draft → sign → send, body hashed at draft, database-enforced signature gate, consent check before any email |
| **Family view** | One household screen for siblings with exactly one "needs you" card chosen by fixed precedence |

Phase 2 tables live in `backend/migrations/002_phase2.sql` (13 new tables, no Phase 1 table
altered). Feature entitlements are per practice in `practice_features`; an unentitled practice
gets a 404 rather than a disabled screen.

Still not built (deliberately, and stated in the plans): autonomous urgency, clinical image
analysis, real SMS/email vendor delivery (queued behind the generic provider interface), object
storage for photographs (local disk today), payment provider integration, automatic appointment
rescheduling, AWS infrastructure, G4 independent assurance.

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

To load the demo data for the seven extension features as well:

```bash
cd backend
./.venv/Scripts/python -m scripts.seed_phase2
```

That is idempotent — it adds retention plans, check-ins, visit recommendations, protocols,
a response commitment and a signed referral draft, and skips anything already present.

Prefer to keep the password separate? Put it alone in `backend/.secrets/db_password.txt` and set
`SUPABASE_DB_POOLER` in `.env` — the app substitutes it for the `***` placeholder. Delete
`db_url.txt` to fall back to the offline demo.

If you would rather not run Python at all, paste `database/liverecord_schema.sql` into the
Supabase SQL Editor. It is idempotent and builds all 51 tables (38 from Phase 1, 13 from the
extension) in one pass.

Step-by-step, with screenshots of where to click: `backend/.secrets/HOW_TO_CONNECT_SUPABASE.txt`.

**Currently connected to:** project `ofbrrmhgkcjvmoheqogn`, region **ap-southeast-2 (Sydney)**,
via the session pooler. The schema `liverecord` holds 51 tables and the seeded demo practice,
including the extension data.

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
and conflict detection, rule approval separation, content withdrawal, readiness and audit —
plus the seven extension features: entitlement gating, value-report derivation and immutability,
retention enrolment/review/replacement, deterministic visit rules, badge sample and chain
gates, derived competency, the referral signature gate and household scoping.

56 tests. Run them against a local database for speed; against a remote Supabase project the
same suite passes but takes minutes rather than seconds because every query is a round trip.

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
7. Still as `priya` → **Dollar dashboard** → the owner's one sentence and the four figures;
   click any "N events" button to see the records behind the number; **Finalise period** to lock
   the snapshot.
8. As `rohit` → **Retainer-for-Life** → open a plan → **Review** the 6-month check-in as a fit
   issue; a front-desk card appears in the role inbox.
9. **Visit-light scheduling** → *Derive* a recommendation for a patient with a check-in → the
   visit type and duration are fixed by the rule table; **Accept** hands it to the front desk.
10. **Response badge** → the claim is computed from the ledger with its denominator; publish it,
    then open `/v1/public/badge/sachdeva-orthodontics` without signing in.
11. **Referring dentists** → draft a report, try to send it (refused), sign as the orthodontist,
    then send.
12. Sign in as `marcus@wzdm.health` (assistant) → **Retainer-for-Life** has no enrol button —
    only review. Sign in as `jordan.rowan@example.com` → the household screen with one card.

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
- **Money never touches clinical judgement.** The value report reads the ledger; it cannot
  re-rank a clinical priority, and a clinician never sees that a financial report exists.
- **A published claim must be recomputable.** The badge stores numerator, denominator and a
  definition version; a broken hash chain or a thin sample blocks publication outright.
- **Signatures are enforced by the database.** `referral_reports` carries a check constraint, so
  a clinical summary about a minor cannot be sent unsigned even if the UI is bypassed.
- **Entitlement is absence, not disabled state.** An unentitled practice gets 404 and no
  navigation entry — it cannot enumerate what it is missing.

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
    services/          routing, cards, imports, metrics,
                       value, retention, scheduling, badge,
                       competency, referrals, household, provisioning
    routers/           auth, patients, reports, cards, clinical, frontdesk,
                       operations, imports, messaging, admin,
                       owner, retention, scheduling, badge, protocols,
                       referrals, household
  migrations/001_schema.sql
  migrations/002_phase2.sql
  scripts/{migrate,seed,seed_phase2}.py
  tests/
frontend/src/
  lib/                 api client, auth context, formatting, async hook
  components/          shell + UI kit
  pages/               auth, public, family, staff, admin
```

Confidentiality: this repository contains no patient data. The seed data is synthetic.
