export type Role = "orthodontist" | "assistant" | "front_desk" | "practice_manager" | "patient" | "guardian" | "admin";

export type User = {
  id: string;
  email: string;
  full_name: string;
  kind: "staff" | "family";
  mfa_enabled: boolean;
};

export type Practice = { id: string; name: string; timezone: string | null; slug?: string };

export type Session = {
  user: User;
  practice: Practice;
  practice_id: string | null;
  roles: Role[];
  membership_id: string | null;
  practices: { id: string; name: string; slug: string; timezone: string; roles: Role[]; membership_id: string }[];
  capabilities: string[];
  features?: string[];
  mfa_pending?: boolean;
};

export type PatientBrief = {
  id: string;
  first_name: string;
  last_name: string;
  display_name: string;
  external_ref: string | null;
  status: string;
  appliance: string | null;
  next_visit_at: string | null;
  date_of_birth?: string | null;
  treatment_start?: string | null;
  expected_finish?: string | null;
  risk_note?: string | null;
  email?: string | null;
  phone?: string | null;
};

export type CareEvent = {
  id: string;
  type: string;
  summary: string;
  payload: Record<string, unknown>;
  visibility: "staff" | "family" | "both";
  recorded_at: string;
  actor: string | null;
  sequence: number;
  superseded: boolean;
  correction_of: string | null;
};

export type Card = {
  id: string;
  patient_id: string | null;
  patient: string | null;
  external_ref: string | null;
  card_type: string;
  type_label: string | null;
  title: string;
  context: string;
  state: "available" | "acknowledged" | "in_progress" | "blocked" | "awaiting_signoff" | "closed" | "cancelled";
  owner_role: string | null;
  priority: "routine" | "soon" | "urgent";
  due_at: string | null;
  is_overdue: boolean;
  allowed_results: string[];
  result_code: string | null;
  result_note: string | null;
  source_type: string | null;
  source_id: string | null;
  row_version: number;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
};

export type ProblemReport = {
  id: string;
  title: string;
  category: string;
  severity_hint: string | null;
  status: string;
  urgency: string | null;
  patient: string;
  patient_id: string;
  external_ref: string | null;
  created_at: string;
  triaged_at: string | null;
  triaged_by: string | null;
  has_photo: boolean;
  card_id: string | null;
  age_minutes: number;
};

export type Appointment = {
  id: string;
  patient_id: string;
  patient: string;
  external_ref: string | null;
  starts_at: string;
  ends_at: string;
  chair: string | null;
  kind: string;
  status: string;
  provider: string | null;
  captures: number;
  brief_signed: boolean;
  appliance?: string;
  risk_note?: string | null;
};

export type Consent = {
  id: string;
  purpose: string;
  version: string;
  decision: string;
  channel: string;
  granted_at: string;
  withdrawn_at: string | null;
  patient: string | null;
};
