-- =====================================================================
--  WZDM LiveRecord — Phase 1 schema
--  For the Supabase SQL Editor (or psql). Safe to run more than once.
--
--  HOW TO USE
--    1. Supabase dashboard -> SQL Editor -> New query
--    2. Paste this entire file
--    3. Click Run
--    4. The verification block at the end reports 38 tables
--
--  NOTES
--    * Everything lives in a dedicated schema called "liverecord", so it
--      cannot collide with anything else in your project. The application
--      sets search_path per connection; you do not need to change yours.
--    * gen_random_uuid() is built into PostgreSQL 13+, so no extension is
--      required.
--    * No patient data is inserted here. Demo data is loaded separately by
--      the seeder, which you can skip if you want to start empty.
-- =====================================================================

CREATE SCHEMA IF NOT EXISTS liverecord;
SET search_path TO liverecord, public;

-- ---------------------------------------------------------------- practices
CREATE TABLE IF NOT EXISTS practices (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name              text NOT NULL,
    slug              text NOT NULL UNIQUE,
    timezone          text NOT NULL DEFAULT 'America/Chicago',
    phone             text,
    emergency_text    text,
    timezone_label    text,
    address           text,
    status            text NOT NULL DEFAULT 'active',
    quiet_start       time NOT NULL DEFAULT '20:00',
    quiet_end         time NOT NULL DEFAULT '07:00',
    booking_horizon_days int NOT NULL DEFAULT 56,
    settings          jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);

-- -------------------------------------------------------------------- users
CREATE TABLE IF NOT EXISTS users (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email          text NOT NULL UNIQUE,
    full_name      text NOT NULL,
    kind           text NOT NULL DEFAULT 'staff' CHECK (kind IN ('staff','family')),
    status         text NOT NULL DEFAULT 'invited' CHECK (status IN ('invited','active','suspended','deactivated')),
    password_hash  text,
    totp_secret    text,
    mfa_enabled    boolean NOT NULL DEFAULT false,
    failed_logins  int NOT NULL DEFAULT 0,
    locked_until   timestamptz,
    last_login_at  timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS practice_memberships (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status       text NOT NULL DEFAULT 'active' CHECK (status IN ('invited','active','suspended','terminated')),
    title        text,
    on_call      boolean NOT NULL DEFAULT false,
    training_complete boolean NOT NULL DEFAULT false,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, user_id)
);

CREATE TABLE IF NOT EXISTS membership_roles (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    membership_id  uuid NOT NULL REFERENCES practice_memberships(id) ON DELETE CASCADE,
    practice_id    uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    role           text NOT NULL CHECK (role IN ('orthodontist','assistant','front_desk','practice_manager','patient','guardian','admin')),
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (membership_id, role)
);

-- -------------------------------------------------------------- invitations
CREATE TABLE IF NOT EXISTS invitations (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    email        text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('staff','family')),
    role         text NOT NULL,
    patient_id   uuid,
    relationship text,
    token_hash   text NOT NULL UNIQUE,
    invited_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    expires_at   timestamptz NOT NULL,
    used_at      timestamptz,
    revoked_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS invitations_practice_idx ON invitations (practice_id, created_at DESC);

-- ----------------------------------------------------------------- sessions
CREATE TABLE IF NOT EXISTS sessions (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash         text NOT NULL UNIQUE,
    csrf_token         text NOT NULL,
    active_practice_id uuid REFERENCES practices(id) ON DELETE SET NULL,
    active_membership_id uuid REFERENCES practice_memberships(id) ON DELETE SET NULL,
    roles              text[] NOT NULL DEFAULT '{}',
    assurance          text NOT NULL DEFAULT 'single_factor',
    mfa_pending        boolean NOT NULL DEFAULT false,
    issued_at          timestamptz NOT NULL DEFAULT now(),
    last_seen_at       timestamptz NOT NULL DEFAULT now(),
    idle_expires_at    timestamptz NOT NULL,
    absolute_expires_at timestamptz NOT NULL,
    revoked_at         timestamptz,
    revoke_reason      text,
    ip                 text,
    user_agent         text
);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);

CREATE TABLE IF NOT EXISTS password_resets (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    used_at     timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- patients
CREATE TABLE IF NOT EXISTS patients (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id      uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    external_ref     text,
    first_name       text NOT NULL,
    last_name        text NOT NULL,
    date_of_birth    date,
    email            text,
    phone            text,
    status           text NOT NULL DEFAULT 'active' CHECK (status IN ('active','retention','completed','inactive')),
    treatment_start  date,
    expected_finish  date,
    appliance        text,
    next_visit_at    timestamptz,
    risk_note        text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, external_ref)
);
CREATE INDEX IF NOT EXISTS patients_practice_idx ON patients (practice_id, last_name);

CREATE TABLE IF NOT EXISTS guardian_links (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id    uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    relationship  text NOT NULL DEFAULT 'parent',
    scope         text NOT NULL DEFAULT 'full' CHECK (scope IN ('full','treatment_only','billing_only')),
    status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','verified','revoked')),
    verified_at   timestamptz,
    verified_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (patient_id, user_id)
);

CREATE TABLE IF NOT EXISTS consents (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid REFERENCES patients(id) ON DELETE CASCADE,
    user_id      uuid REFERENCES users(id) ON DELETE SET NULL,
    purpose      text NOT NULL,
    version      text NOT NULL,
    decision     text NOT NULL CHECK (decision IN ('granted','declined','withdrawn')),
    channel      text NOT NULL DEFAULT 'in_app',
    evidence     jsonb NOT NULL DEFAULT '{}'::jsonb,
    granted_at   timestamptz NOT NULL DEFAULT now(),
    withdrawn_at timestamptz,
    recorded_by  uuid REFERENCES users(id) ON DELETE SET NULL
);

-- ------------------------------------------------------------ appointments
CREATE TABLE IF NOT EXISTS appointments (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    starts_at    timestamptz NOT NULL,
    ends_at      timestamptz NOT NULL,
    chair        text,
    kind         text NOT NULL DEFAULT 'adjustment',
    status       text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','checked_in','in_chair','complete','cancelled','no_show')),
    provider_id  uuid REFERENCES users(id) ON DELETE SET NULL,
    notes        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS appointments_day_idx ON appointments (practice_id, starts_at);

-- ------------------------------------------------------------- care events
CREATE TABLE IF NOT EXISTS care_events (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id      uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id       uuid REFERENCES patients(id) ON DELETE CASCADE,
    event_type       text NOT NULL,
    source_type      text NOT NULL DEFAULT 'manual',
    source_id        text,
    payload          jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary          text NOT NULL DEFAULT '',
    visibility       text NOT NULL DEFAULT 'staff' CHECK (visibility IN ('staff','family','both')),
    actor_user_id    uuid REFERENCES users(id) ON DELETE SET NULL,
    recorded_at      timestamptz NOT NULL DEFAULT now(),
    sequence_no      bigint NOT NULL DEFAULT 0,
    prev_hash        text,
    event_hash       text,
    correction_of    uuid REFERENCES care_events(id) ON DELETE SET NULL,
    correction_reason text,
    superseded_by    uuid REFERENCES care_events(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS care_events_patient_idx ON care_events (practice_id, patient_id, recorded_at DESC);

CREATE TABLE IF NOT EXISTS audit_entries (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id    uuid REFERENCES practices(id) ON DELETE CASCADE,
    actor_user_id  uuid REFERENCES users(id) ON DELETE SET NULL,
    actor_email    text,
    action         text NOT NULL,
    resource_type  text NOT NULL,
    resource_id    text,
    outcome        text NOT NULL DEFAULT 'allow',
    correlation_id text,
    metadata       jsonb NOT NULL DEFAULT '{}'::jsonb,
    ip             text,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_practice_idx ON audit_entries (practice_id, created_at DESC);

-- --------------------------------------------------------- problem reports
CREATE TABLE IF NOT EXISTS problem_reports (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    title        text NOT NULL,
    description  text NOT NULL,
    category     text NOT NULL DEFAULT 'other',
    photo_ref    text,
    severity_hint text,
    status       text NOT NULL DEFAULT 'new' CHECK (status IN ('new','triaged','actioned','closed')),
    urgency      text CHECK (urgency IN ('routine','soon','urgent')),
    triage_note  text,
    approved_instruction text,
    instruction_version_id uuid,
    triaged_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    triaged_at   timestamptz,
    card_id      uuid,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS reports_practice_idx ON problem_reports (practice_id, created_at DESC);

-- ------------------------------------------------------------------- cards
CREATE TABLE IF NOT EXISTS cards (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id        uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id         uuid REFERENCES patients(id) ON DELETE CASCADE,
    card_type          text NOT NULL,
    title              text NOT NULL,
    context            text NOT NULL DEFAULT '',
    state              text NOT NULL DEFAULT 'available'
                        CHECK (state IN ('available','acknowledged','in_progress','blocked','awaiting_signoff','closed','cancelled')),
    owner_role         text,
    owner_membership_id uuid REFERENCES practice_memberships(id) ON DELETE SET NULL,
    priority           text NOT NULL DEFAULT 'routine' CHECK (priority IN ('routine','soon','urgent')),
    due_at             timestamptz,
    source_type        text,
    source_id          text,
    evidence           jsonb NOT NULL DEFAULT '{}'::jsonb,
    result_code        text,
    result_note        text,
    cancellation_reason text,
    row_version        int NOT NULL DEFAULT 1,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    closed_at          timestamptz
);
CREATE INDEX IF NOT EXISTS cards_inbox_idx ON cards (practice_id, owner_role, state);

CREATE TABLE IF NOT EXISTS card_events (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    card_id      uuid NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    action       text NOT NULL,
    from_state   text,
    to_state     text,
    actor_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    note         text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------- clinical visits
CREATE TABLE IF NOT EXISTS visit_briefs (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id      uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    appointment_id   uuid NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    patient_id       uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    events_since     timestamptz NOT NULL,
    event_count      int NOT NULL DEFAULT 0,
    source_watermark text,
    snapshot         jsonb NOT NULL DEFAULT '[]'::jsonb,
    snapshot_hash    text NOT NULL,
    generated_at     timestamptz NOT NULL DEFAULT now(),
    generated_by     uuid REFERENCES users(id) ON DELETE SET NULL,
    row_version      int NOT NULL DEFAULT 1,
    superseded_by    uuid
);

CREATE TABLE IF NOT EXISTS brief_signatures (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brief_id      uuid NOT NULL REFERENCES visit_briefs(id) ON DELETE CASCADE,
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    signer_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    signed_at     timestamptz NOT NULL DEFAULT now(),
    snapshot_hash text NOT NULL,
    attestation   text NOT NULL,
    assurance     text NOT NULL DEFAULT 'single_factor'
);

CREATE TABLE IF NOT EXISTS chairside_captures (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id       uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    appointment_id    uuid NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    patient_id        uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    capture_type      text NOT NULL,
    content           jsonb NOT NULL DEFAULT '{}'::jsonb,
    checklist_version text NOT NULL DEFAULT 'v1',
    captured_by       uuid REFERENCES users(id) ON DELETE SET NULL,
    captured_at       timestamptz NOT NULL DEFAULT now()
);

-- --------------------------------------------------------------- front desk
CREATE TABLE IF NOT EXISTS bookings (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id    uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    reason        text NOT NULL,
    requested_for date,
    priority      text NOT NULL DEFAULT 'routine',
    state         text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','scheduled','declined')),
    appointment_id uuid REFERENCES appointments(id) ON DELETE SET NULL,
    assigned_to   uuid REFERENCES practice_memberships(id) ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS promises (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id    uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    text          text NOT NULL,
    owner_membership_id uuid REFERENCES practice_memberships(id) ON DELETE SET NULL,
    due_at        timestamptz NOT NULL,
    state         text NOT NULL DEFAULT 'open' CHECK (state IN ('open','kept','missed','escalated')),
    result        text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------ content
CREATE TABLE IF NOT EXISTS content_items (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    slug         text NOT NULL,
    kind         text NOT NULL DEFAULT 'instruction',
    title        text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, slug)
);

CREATE TABLE IF NOT EXISTS content_versions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id         uuid NOT NULL REFERENCES content_items(id) ON DELETE CASCADE,
    practice_id     uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    version         int NOT NULL,
    body            text NOT NULL,
    locale          text NOT NULL DEFAULT 'en',
    checksum        text NOT NULL,
    state           text NOT NULL DEFAULT 'draft' CHECK (state IN ('draft','in_review','approved','active','retired','withdrawn')),
    author_user_id  uuid REFERENCES users(id) ON DELETE SET NULL,
    approver_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    approved_at     timestamptz,
    activated_at    timestamptz,
    retired_at      timestamptz,
    withdrawn_at    timestamptz,
    withdrawal_reason text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (item_id, version)
);

-- -------------------------------------------------------------------- rules
CREATE TABLE IF NOT EXISTS rule_sets (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    name         text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, name)
);

CREATE TABLE IF NOT EXISTS rule_versions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_set_id  uuid NOT NULL REFERENCES rule_sets(id) ON DELETE CASCADE,
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    version      int NOT NULL,
    definition   jsonb NOT NULL,
    checksum     text NOT NULL,
    state        text NOT NULL DEFAULT 'draft' CHECK (state IN ('draft','in_review','approved','active','retired')),
    tests_passed boolean NOT NULL DEFAULT false,
    author_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    approver_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    approved_at  timestamptz,
    activated_at timestamptz,
    retired_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (rule_set_id, version)
);

-- ----------------------------------------------------------------- messaging
CREATE TABLE IF NOT EXISTS messages (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    author_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    audience     text NOT NULL DEFAULT 'family' CHECK (audience IN ('family','staff')),
    body         text NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS message_views (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id       uuid NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    viewer_user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    viewed_at        timestamptz NOT NULL DEFAULT now(),
    is_acknowledgement boolean NOT NULL DEFAULT false,
    UNIQUE (message_id, viewer_user_id)
);

CREATE TABLE IF NOT EXISTS notification_commands (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id    uuid REFERENCES patients(id) ON DELETE CASCADE,
    channel       text NOT NULL CHECK (channel IN ('sms','email','in_app')),
    template_id   text NOT NULL,
    rendered      text NOT NULL,
    state         text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','sent','suppressed','failed')),
    not_before    timestamptz,
    dedupe_key    text NOT NULL,
    attempts      int NOT NULL DEFAULT 0,
    provider      text,
    blocked_reason text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, dedupe_key)
);

CREATE TABLE IF NOT EXISTS patient_tasks (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    title        text NOT NULL,
    detail       text NOT NULL DEFAULT '',
    due_at       timestamptz,
    state        text NOT NULL DEFAULT 'open' CHECK (state IN ('open','done','skipped')),
    created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    completed_at timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS check_ins (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    submitted_by uuid REFERENCES users(id) ON DELETE SET NULL,
    payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
    submitted_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS digests (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    body         jsonb NOT NULL DEFAULT '{}'::jsonb,
    published_at timestamptz NOT NULL DEFAULT now(),
    read_at      timestamptz
);

-- -------------------------------------------------------------- imports/toms
CREATE TABLE IF NOT EXISTS imports (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    filename     text NOT NULL,
    sha256       text NOT NULL,
    state        text NOT NULL DEFAULT 'dry_run' CHECK (state IN ('dry_run','committed','failed','reverted')),
    mapping      jsonb NOT NULL DEFAULT '{}'::jsonb,
    row_count    int NOT NULL DEFAULT 0,
    ok_count     int NOT NULL DEFAULT 0,
    error_count  int NOT NULL DEFAULT 0,
    created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    committed_at timestamptz,
    committed_by uuid REFERENCES users(id) ON DELETE SET NULL,
    correction_of uuid
);

CREATE TABLE IF NOT EXISTS import_rows (
    id          bigserial PRIMARY KEY,
    import_id   uuid NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    row_number  int NOT NULL,
    raw         jsonb NOT NULL,
    normalized  jsonb,
    status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','ok','error','committed','skipped')),
    issues      jsonb NOT NULL DEFAULT '[]'::jsonb,
    UNIQUE (import_id, row_number)
);

CREATE TABLE IF NOT EXISTS metric_facts (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id        uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    metric_id          text NOT NULL,
    definition_version text NOT NULL DEFAULT 'v1',
    numerator          int NOT NULL DEFAULT 0,
    denominator        int NOT NULL DEFAULT 0,
    value              numeric(10,4),
    computed_at        timestamptz NOT NULL DEFAULT now()
);

-- --------------------------------------------------------------- governance
CREATE TABLE IF NOT EXISTS support_grants (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    subject_email text NOT NULL,
    granted_by    uuid REFERENCES users(id) ON DELETE SET NULL,
    scope         text NOT NULL,
    ticket_ref    text NOT NULL,
    reason        text,
    starts_at     timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL,
    revoked_at    timestamptz
);

CREATE TABLE IF NOT EXISTS record_exports (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id   uuid REFERENCES patients(id) ON DELETE CASCADE,
    requested_by uuid REFERENCES users(id) ON DELETE SET NULL,
    scope        text NOT NULL,
    state        text NOT NULL DEFAULT 'ready' CHECK (state IN ('ready','expired','revoked')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    checksum     text
);

CREATE TABLE IF NOT EXISTS idempotency_records (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    idem_key      text NOT NULL,
    request_hash  text NOT NULL,
    response_body jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at    timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL,
    UNIQUE (practice_id, idem_key)
);

CREATE TABLE IF NOT EXISTS job_runs (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id uuid REFERENCES practices(id) ON DELETE CASCADE,
    job_type    text NOT NULL,
    state       text NOT NULL DEFAULT 'ok',
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    ran_at      timestamptz NOT NULL DEFAULT now()
);


-- =====================================================================
--  VERIFICATION — expect 38 in the "tables" column
-- =====================================================================
SELECT count(*) AS tables
  FROM information_schema.tables
 WHERE table_schema = 'liverecord';

SELECT table_name
  FROM information_schema.tables
 WHERE table_schema = 'liverecord'
 ORDER BY table_name;
