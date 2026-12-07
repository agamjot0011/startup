-- WZDM LiveRecord — Phase 2 "Care Circle Extension" schema
-- Adds seven revenue and retention features on top of the Phase 1 ledger.
-- Idempotent: safe to re-run. Does not alter any Phase 1 table.
--
-- Apply with:  python -m scripts.migrate

CREATE SCHEMA IF NOT EXISTS liverecord;
SET search_path TO liverecord, public;

-- ============================================================ entitlements
CREATE TABLE IF NOT EXISTS practice_features (
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    feature_key  text NOT NULL,
    enabled_at   timestamptz NOT NULL DEFAULT now(),
    enabled_by   uuid REFERENCES users(id),
    expires_at   timestamptz,
    PRIMARY KEY (practice_id, feature_key)
);

-- ===================================================== 5.1 Dollar Dashboard
CREATE TABLE IF NOT EXISTS practice_economics (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id         uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    effective_from      date NOT NULL,
    chair_minute_cost   numeric(8,2) NOT NULL DEFAULT 3.50,
    chair_minute_value  numeric(8,2) NOT NULL DEFAULT 9.00,
    no_show_minutes     int NOT NULL DEFAULT 60,
    emergency_minutes   int NOT NULL DEFAULT 45,
    refinement_minutes  int NOT NULL DEFAULT 40,
    currency            text NOT NULL DEFAULT 'USD',
    created_by          uuid REFERENCES users(id),
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, effective_from)
);

CREATE TABLE IF NOT EXISTS value_reports (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id             uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    period_start            date NOT NULL,
    period_end              date NOT NULL,
    economics_id            uuid NOT NULL REFERENCES practice_economics(id),
    chair_minutes_recovered int NOT NULL DEFAULT 0,
    chair_minutes_lost      int NOT NULL DEFAULT 0,
    value_recovered         numeric(12,2) NOT NULL DEFAULT 0,
    value_at_risk           numeric(12,2) NOT NULL DEFAULT 0,
    line_items              jsonb NOT NULL DEFAULT '[]'::jsonb,
    definition_version      text NOT NULL DEFAULT 'value-report-v1',
    generated_at            timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, period_start, period_end)
);

-- ======================================================= 5.2 Retainer-for-Life
CREATE TABLE IF NOT EXISTS retention_plans (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id    uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id     uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    status         text NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active','paused','lapsed','cancelled')),
    enrolled_at    timestamptz NOT NULL DEFAULT now(),
    debond_date    date NOT NULL,
    fee_amount     numeric(10,2) NOT NULL DEFAULT 249.00,
    fee_currency   text NOT NULL DEFAULT 'USD',
    billing_anchor date NOT NULL,
    plan_version   int NOT NULL DEFAULT 1,
    UNIQUE (patient_id)
);

CREATE TABLE IF NOT EXISTS retention_events (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id      uuid NOT NULL REFERENCES retention_plans(id) ON DELETE CASCADE,
    practice_id  uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    kind         text NOT NULL
                 CHECK (kind IN ('photo_checkin','replacement_order','fee_charge','outreach','lapse_notice')),
    due_at       timestamptz,
    completed_at timestamptz,
    photo_refs   text[],
    state        text NOT NULL DEFAULT 'pending'
                 CHECK (state IN ('pending','received','reviewed','closed','missed')),
    reviewed_by  uuid REFERENCES users(id),
    review_note  text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- =================================================== 5.3 Visit-light scheduling
CREATE TABLE IF NOT EXISTS visit_type_rules (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id      uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    rule_set_id      uuid REFERENCES rule_sets(id),
    visit_type       text NOT NULL,
    label            text NOT NULL,
    duration_minutes int NOT NULL,
    preferred_window text NOT NULL CHECK (preferred_window IN ('morning','afternoon','either')),
    trigger_facts    jsonb NOT NULL DEFAULT '{}'::jsonb,
    priority         int NOT NULL DEFAULT 100,
    active           boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS visit_recommendations (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id       uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id        uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    source_check_in   uuid REFERENCES check_ins(id),
    rule_id           uuid NOT NULL REFERENCES visit_type_rules(id),
    visit_type        text NOT NULL,
    duration_minutes  int NOT NULL,
    preferred_window  text NOT NULL,
    state             text NOT NULL DEFAULT 'proposed'
                      CHECK (state IN ('proposed','accepted','booked','superseded')),
    created_at        timestamptz NOT NULL DEFAULT now()
);

-- ================================================ 5.4 Verified Response badge
CREATE TABLE IF NOT EXISTS response_commitments (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    tier          text NOT NULL DEFAULT 'by_next_morning',
    target_minutes int NOT NULL DEFAULT 960,
    min_sample    int NOT NULL DEFAULT 5,
    threshold_pct numeric(5,2) NOT NULL DEFAULT 90.00,
    window_days   int NOT NULL DEFAULT 30,
    active        boolean NOT NULL DEFAULT true,
    UNIQUE (practice_id, tier)
);

CREATE TABLE IF NOT EXISTS badge_awards (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id        uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    commitment_id      uuid NOT NULL REFERENCES response_commitments(id) ON DELETE CASCADE,
    period_start       date NOT NULL,
    period_end         date NOT NULL,
    numerator          int NOT NULL,
    denominator        int NOT NULL,
    value              numeric(5,2) NOT NULL,
    definition_version text NOT NULL DEFAULT 'response-badge-v1',
    state              text NOT NULL CHECK (state IN ('earned','lapsed')),
    public_since       timestamptz,
    revoked_at         timestamptz,
    generated_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (practice_id, commitment_id, period_start, period_end)
);

-- =================================================== 5.5 New-Assistant mode
CREATE TABLE IF NOT EXISTS card_protocols (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id        uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    card_type          text NOT NULL,
    content_id         uuid NOT NULL REFERENCES content_items(id) ON DELETE CASCADE,
    content_version_id uuid NOT NULL REFERENCES content_versions(id) ON DELETE CASCADE,
    required_for_roles text[] NOT NULL DEFAULT '{}',
    active             boolean NOT NULL DEFAULT true,
    UNIQUE (practice_id, card_type)
);

CREATE TABLE IF NOT EXISTS competency_records (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id          uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    membership_id        uuid NOT NULL REFERENCES practice_memberships(id) ON DELETE CASCADE,
    card_type            text NOT NULL,
    independent_closes   int NOT NULL DEFAULT 0,
    reassigned_away      int NOT NULL DEFAULT 0,
    first_independent_at timestamptz,
    definition_version   text NOT NULL DEFAULT 'competency-v1',
    updated_at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (membership_id, card_type)
);

-- =============================================== 5.6 Referring-dentist report
CREATE TABLE IF NOT EXISTS referring_dentists (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id      uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    full_name        text NOT NULL,
    practice_name    text,
    email            text,
    phone            text,
    preferred_channel text NOT NULL DEFAULT 'email',
    consent_to_share boolean NOT NULL DEFAULT true,
    active           boolean NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS referral_reports (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    practice_id   uuid NOT NULL REFERENCES practices(id) ON DELETE CASCADE,
    patient_id    uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    dentist_id    uuid NOT NULL REFERENCES referring_dentists(id) ON DELETE CASCADE,
    milestone     text NOT NULL,
    body          jsonb NOT NULL DEFAULT '{}'::jsonb,
    body_hash     text,
    image_ids     uuid[],
    signed_by     uuid REFERENCES users(id),
    signed_at     timestamptz,
    sent_at       timestamptz,
    state         text NOT NULL DEFAULT 'draft'
                  CHECK (state IN ('draft','signed','sent','declined')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT referral_needs_signature
        CHECK (state <> 'sent' OR (signed_by IS NOT NULL AND signed_at IS NOT NULL))
);

-- ================================================================ indexes
CREATE INDEX IF NOT EXISTS idx_value_reports_period ON value_reports (practice_id, period_end DESC);
CREATE INDEX IF NOT EXISTS idx_retention_events_due ON retention_events (plan_id, due_at);
CREATE INDEX IF NOT EXISTS idx_retention_events_state ON retention_events (practice_id, state, due_at);
CREATE INDEX IF NOT EXISTS idx_badge_awards_period ON badge_awards (practice_id, period_end DESC);
CREATE INDEX IF NOT EXISTS idx_visit_rec_created ON visit_recommendations (practice_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_competency_member ON competency_records (practice_id, membership_id);
CREATE INDEX IF NOT EXISTS idx_referral_reports_state ON referral_reports (practice_id, state, created_at DESC);

-- ======================================================== default entitlements
-- Every existing practice gets the full extension switched on, so the demo
-- shows the whole product. A new practice is entitled explicitly by its owner.
INSERT INTO practice_features (practice_id, feature_key)
SELECT p.id, f.key
  FROM practices p
  CROSS JOIN (VALUES
      ('owner.value'), ('retention.life'), ('scheduling.visit_light'),
      ('badge.response'), ('workforce.assistant_mode'),
      ('referrals.dentist_report'), ('family.household')
  ) AS f(key)
ON CONFLICT (practice_id, feature_key) DO NOTHING;

-- Default economics per practice (chair minute value from the Phase 1 handbook).
INSERT INTO practice_economics (practice_id, effective_from)
SELECT p.id, date '2026-01-01' FROM practices p
ON CONFLICT (practice_id, effective_from) DO NOTHING;

-- Default response commitment: every report answered by next morning.
INSERT INTO response_commitments (practice_id)
SELECT p.id FROM practices p
ON CONFLICT (practice_id, tier) DO NOTHING;

-- Default visit-type rules: deterministic, one row per visit class.
INSERT INTO visit_type_rules (practice_id, visit_type, label, duration_minutes,
                              preferred_window, trigger_facts, priority)
SELECT p.id, v.visit_type, v.label, v.duration_minutes, v.preferred_window,
       v.trigger_facts::jsonb, v.priority
  FROM practices p
  CROSS JOIN (VALUES
    ('repair',        'Repair visit',     30, 'either',    '{"require_broken": true}', 10),
    ('debond_review', 'Debond review',    60, 'morning',   '{"require_finish_within_days": 30}', 20),
    ('adjustment',    'Full adjustment',  45, 'morning',   '{"require_adjustment_due": true}', 30),
    ('verification',  'Quick verification', 15, 'afternoon', '{}', 90)
  ) AS v(visit_type, label, duration_minutes, preferred_window, trigger_facts, priority)
 WHERE NOT EXISTS (
    SELECT 1 FROM visit_type_rules r
     WHERE r.practice_id = p.id AND r.visit_type = v.visit_type
 );

-- Verification block: report what exists.
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n
    FROM information_schema.tables
   WHERE table_schema = 'liverecord'
     AND table_name IN ('practice_features','practice_economics','value_reports',
                        'retention_plans','retention_events','visit_type_rules',
                        'visit_recommendations','response_commitments','badge_awards',
                        'card_protocols','competency_records','referring_dentists',
                        'referral_reports');
  RAISE NOTICE '[phase2] extension tables present: %/13', n;
END $$;
