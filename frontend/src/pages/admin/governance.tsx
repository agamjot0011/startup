import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Check, CheckCircle2, Download, LifeBuoy, ShieldCheck, X } from "lucide-react";
import { del, get, patch, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDateTime, relative, titleCase } from "../../lib/format";
import {
  Badge,
  Bar,
  Button,
  Empty,
  ErrorNote,
  Field,
  InfoNote,
  Kpi,
  Loading,
  Modal,
  PageHead,
  Panel,
  StateBadge,
  useToast,
} from "../../components/ui";
import type { PatientBrief } from "../../lib/types";

/* --------------------------------------------------------------- readiness */
type ReadinessData = {
  practice: { name: string | null; timezone: string | null; phone: string | null; emergency_text: string | null; quiet_hours: string | null };
  checks: { key: string; label: string; ok: boolean; detail: string; owner: string; fix_to: string | null }[];
  checks_passed: number;
  checks_total: number;
  gates: { gate: string; label: string; met: boolean }[];
};

type PracticeSettings = {
  id: string;
  name: string;
  timezone: string;
  phone: string | null;
  address: string | null;
  emergency_text: string | null;
  quiet_start: string;
  quiet_end: string;
  booking_horizon_days: number;
};

export function Readiness() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<ReadinessData>(() => get("/v1/admin/practice-readiness"), []);
  const settings = useAsync<PracticeSettings>(() => get("/v1/admin/practice"), []);
  const [form, setForm] = useState<Partial<PracticeSettings>>({});
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      await patch("/v1/admin/practice", form);
      toast.ok("Practice settings saved.");
      setForm({});
      void settings.reload();
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  };

  const s = settings.data;

  return (
    <>
      <PageHead
        eyebrow="Gate readiness"
        title="Practice readiness"
        lede="The checklist a practice has to pass before a single family is invited. It computes from live data, not a spreadsheet."
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel
              title="Readiness checks"
              right={
                <Badge tone={data.checks_passed === data.checks_total ? "teal" : "gold"} dot>
                  {data.checks_passed} of {data.checks_total} passed
                </Badge>
              }
              flush
            >
              {data.checks.map((c) => (
                <div key={c.key} style={{ padding: "11px 18px", borderBottom: "1px solid var(--line)", background: c.ok ? undefined : "#fffbf3" }}>
                  <div className="row" style={{ gap: 9 }}>
                    {c.ok ? (
                      <CheckCircle2 size={15} style={{ color: "var(--teal)", flex: "none" }} />
                    ) : (
                      <AlertTriangle size={15} style={{ color: "var(--gold)", flex: "none" }} />
                    )}
                    <span className="strong small">{c.label}</span>
                    <span className="spacer" />
                    <Badge tone={c.ok ? "teal" : "gold"}>{c.ok ? "passed" : "outstanding"}</Badge>
                  </div>
                  <div className="small muted" style={{ marginLeft: 24, marginTop: 2 }}>{c.detail}</div>
                  {!c.ok && (
                    <div className="tiny" style={{ marginLeft: 24, marginTop: 3 }}>
                      Owner: {c.owner.replace(/_/g, " ")}
                      {c.fix_to && (
                        <>
                          {" · "}
                          <Link to={c.fix_to} style={{ color: "var(--teal)" }}>
                            resolve in {c.fix_to.split("/").pop()?.replace(/-/g, " ")}
                          </Link>
                        </>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </Panel>

            <Panel title="Programme gates">
              <div className="stack" style={{ gap: 10 }}>
                {data.gates.map((g) => (
                  <div key={g.gate} className="row" style={{ gap: 10 }}>
                    <Badge tone={g.met ? "teal" : "neutral"}>{g.gate}</Badge>
                    <span className="small">{g.label}</span>
                    <span className="spacer" />
                    {g.met ? <Check size={15} style={{ color: "var(--teal)" }} /> : <X size={15} className="muted" />}
                  </div>
                ))}
                <InfoNote tone="warn">G4–G5 require independent assurance and a signed site activation — outside this build.</InfoNote>
              </div>
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Practice settings">
              {s && (
                <div className="stack">
                  <Field label="Practice name">
                    <input className="input" defaultValue={s.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
                  </Field>
                  <Field label="Phone">
                    <input className="input" defaultValue={s.phone ?? ""} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
                  </Field>
                  <Field label="Emergency text" hint="Shown on the public safe route — visible without signing in.">
                    <textarea className="textarea" style={{ minHeight: 150 }} defaultValue={s.emergency_text ?? ""} onChange={(e) => setForm({ ...form, emergency_text: e.target.value })} />
                  </Field>
                  <div className="grid grid-2" style={{ gap: 10 }}>
                    <Field label="Quiet hours start">
                      <input className="input" type="time" defaultValue={s.quiet_start} onChange={(e) => setForm({ ...form, quiet_start: e.target.value })} />
                    </Field>
                    <Field label="Quiet hours end">
                      <input className="input" type="time" defaultValue={s.quiet_end} onChange={(e) => setForm({ ...form, quiet_end: e.target.value })} />
                    </Field>
                  </div>
                  <div className="tiny">Timezone {s.timezone} · booking horizon {s.booking_horizon_days} days</div>
                  <div className="row" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
                    <span className="tiny">{Object.keys(form).length === 0 ? "No unsaved changes" : `${Object.keys(form).length} unsaved change${Object.keys(form).length === 1 ? "" : "s"}`}</span>
                    <div className="row" style={{ gap: 6, marginLeft: "auto" }}>
                      <Button size="sm" variant="ghost" onClick={() => setForm({})} disabled={Object.keys(form).length === 0}>Discard</Button>
                      <Button size="sm" variant="primary" loading={busy} onClick={save} disabled={Object.keys(form).length === 0}>Save settings</Button>
                    </div>
                  </div>
                </div>
              )}
            </Panel>
            <Panel title="Configuration detail">
              <dl className="kv">
                <dt>Phone</dt><dd>{data.practice.phone ?? "not set"}</dd>
                <dt>Quiet hours</dt><dd>{data.practice.quiet_hours ?? "—"}</dd>
                <dt>Timezone</dt><dd>{data.practice.timezone ?? "—"}</dd>
              </dl>
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}

/* ------------------------------------------------------------------- audit */
type AuditRow = {
  id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  actor: string | null;
  outcome: string;
  metadata: Record<string, unknown>;
  at: string;
  ip: string | null;
};

export function AuditAccess() {
  const [filter, setFilter] = useState("");
  const [actor, setActor] = useState("");
  const { data, loading, error } = useAsync<AuditRow[]>(
    () => get(`/v1/admin/audit?limit=200${filter ? `&action=${encodeURIComponent(filter)}` : ""}${actor ? `&actor=${encodeURIComponent(actor)}` : ""}`),
    [filter, actor],
  );
  const summary = useAsync<{ actions: { action: string; count: number }[]; denied_30d: number }>(
    () => get("/v1/admin/audit/summary"),
    [],
  );

  return (
    <>
      <PageHead
        eyebrow="Disclosure register"
        title="Audit and access"
        lede="Who did what, to which resource, with what outcome. Denials are recorded too — an attempted over-reach is evidence."
      />
      {error && <ErrorNote message={error} />}
      <div className="split">
        <div className="stack" style={{ gap: 16 }}>
          <div className="row" style={{ gap: 8 }}>
            <input className="input" placeholder="Filter by action (e.g. triage)" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ maxWidth: 240 }} />
            <input className="input" placeholder="Filter by actor email" value={actor} onChange={(e) => setActor(e.target.value)} style={{ maxWidth: 240 }} />
          </div>
          {loading && <Loading lines={5} />}
          {data && (
            <Panel flush>
              <table className="table">
                <thead><tr><th>When</th><th>Action</th><th>Resource</th><th>Actor</th><th>Outcome</th></tr></thead>
                <tbody>
                  {data.map((r) => (
                    <tr key={r.id}>
                      <td className="small">{relative(r.at)}</td>
                      <td className="small mono">{r.action}</td>
                      <td className="small">{titleCase(r.resource_type)}{r.resource_id ? <span className="tiny"> · {r.resource_id.slice(0, 8)}</span> : null}</td>
                      <td className="small">{r.actor ?? "system"}</td>
                      <td>{r.outcome === "allow" ? <Badge tone="teal">allow</Badge> : <Badge tone="danger">deny</Badge>}</td>
                    </tr>
                  ))}
                  {data.length === 0 && <tr><td colSpan={5}><span className="small muted">No audit entries match.</span></td></tr>}
                </tbody>
              </table>
            </Panel>
          )}
        </div>
        <div className="stack" style={{ gap: 16 }}>
          <Panel title="Last 30 days">
            {summary.data && (
              <div className="stack">
                <Kpi label="Denied attempts" value={summary.data.denied_30d} small tone={summary.data.denied_30d ? "alert" : undefined} />
                <div className="stack" style={{ gap: 6 }}>
                  {summary.data.actions.slice(0, 8).map((a) => (
                    <div key={a.action} className="row small">
                      <span className="mono" style={{ width: 170, overflow: "hidden", textOverflow: "ellipsis" }}>{a.action}</span>
                      <div style={{ flex: 1 }}><Bar value={a.count} max={Math.max(...summary.data!.actions.map((x) => x.count), 1)} /></div>
                      <span className="mono">{a.count}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Panel>
          <Panel title="What is recorded">
            <div className="stack small muted">
              <p>Every mutation writes an entry: logins, triage decisions, card transitions, imports, signature events and role changes.</p>
              <p>Audit rows are append-only and never shown to families.</p>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

/* ---------------------------------------------------------- support grants */
type Grant = {
  id: string;
  subject_email: string;
  scope: string;
  ticket_ref: string;
  reason: string | null;
  starts_at: string;
  expires_at: string;
  active: boolean;
  granted_by: string | null;
};

export function SupportGrants() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<Grant[]>(() => get("/v1/admin/support-grants"), []);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState({ subject_email: "", scope: "", ticket_ref: "", reason: "", hours: 24 });
  const [busy, setBusy] = useState(false);

  const create = async () => {
    setBusy(true);
    try {
      await post("/v1/admin/support-grants", draft);
      toast.ok("Scoped grant issued.");
      setOpen(false);
      setDraft({ subject_email: "", scope: "", ticket_ref: "", reason: "", hours: 24 });
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not issue the grant.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Support access"
        title="Support grants"
        lede="Vendor access is ticketed, scoped and expiring. There is no standing back door into a practice."
        actions={<Button variant="primary" icon={<LifeBuoy size={15} />} onClick={() => setOpen(true)}>Issue grant</Button>}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={3} />}
      {data && (
        <Panel flush>
          <table className="table">
            <thead><tr><th>Subject</th><th>Scope</th><th>Ticket</th><th>Window</th><th>State</th><th /></tr></thead>
            <tbody>
              {data.map((g) => (
                <tr key={g.id}>
                  <td className="small">{g.subject_email}</td>
                  <td className="small">{g.scope}</td>
                  <td className="mono small">{g.ticket_ref}</td>
                  <td className="small">until {fmtDateTime(g.expires_at)}<div className="tiny">{relative(g.expires_at)}</div></td>
                  <td>{g.active ? <Badge tone="teal" dot>active</Badge> : <Badge tone="neutral">expired</Badge>}</td>
                  <td style={{ textAlign: "right" }}>
                    {g.active && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={async () => {
                          await del(`/v1/admin/support-grants/${g.id}`);
                          toast.ok("Grant revoked.");
                          void reload();
                        }}
                      >
                        Revoke
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
              {data.length === 0 && <tr><td colSpan={6}><span className="small muted">No support grants issued.</span></td></tr>}
            </tbody>
          </table>
        </Panel>
      )}

      <Modal
        title="Issue a support grant"
        open={open}
        onClose={() => setOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={create} disabled={!draft.ticket_ref || !draft.scope}>Issue grant</Button>
          </>
        }
      >
        <div className="stack">
          <InfoNote tone="warn">Grants must name a ticket, a scope and an expiry. Standing access is not available.</InfoNote>
          <Field label="Support engineer email">
            <input className="input" type="email" value={draft.subject_email} onChange={(e) => setDraft({ ...draft, subject_email: e.target.value })} />
          </Field>
          <Field label="Scope">
            <input className="input" value={draft.scope} onChange={(e) => setDraft({ ...draft, scope: e.target.value })} placeholder="Read-only import reconciliation screens" />
          </Field>
          <div className="grid grid-2" style={{ gap: 10 }}>
            <Field label="Ticket reference">
              <input className="input mono" value={draft.ticket_ref} onChange={(e) => setDraft({ ...draft, ticket_ref: e.target.value })} placeholder="WZDM-241" />
            </Field>
            <Field label="Duration (hours)">
              <input className="input" type="number" min={1} max={168} value={draft.hours} onChange={(e) => setDraft({ ...draft, hours: Number(e.target.value) })} />
            </Field>
          </div>
          <Field label="Reason">
            <input className="input" value={draft.reason} onChange={(e) => setDraft({ ...draft, reason: e.target.value })} />
          </Field>
        </div>
      </Modal>
    </>
  );
}

/* ---------------------------------------------------------------- exports */
type ExportRow = {
  id: string;
  patient: string;
  scope: string;
  state: string;
  created_at: string;
  expires_at: string;
  checksum: string | null;
  requested_by: string | null;
};

export function RecordExports() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<ExportRow[]>(() => get("/v1/admin/exports"), []);
  const patients = useAsync<PatientBrief[]>(() => get("/v1/patients"), []);
  const [open, setOpen] = useState(false);
  const [patientId, setPatientId] = useState("");
  const [manifest, setManifest] = useState<{ id: string; events: number; checksum: string; manifest: { summary: string; at: string; type: string }[] } | null>(null);
  const [busy, setBusy] = useState(false);

  const create = async () => {
    setBusy(true);
    try {
      const res = await post<{ id: string; events: number; checksum: string; manifest: { summary: string; at: string; type: string }[] }>(
        "/v1/admin/exports",
        { patient_id: patientId, scope: "full_record" },
      );
      setManifest(res);
      toast.ok("Export package prepared.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not prepare the export.");
    } finally {
      setBusy(false);
    }
  };

  const download = () => {
    if (!manifest) return;
    const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `liverecord-export-${manifest.id.slice(0, 8)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <PageHead
        eyebrow="Records"
        title="Record exports"
        lede="A controlled workflow for records requests. Exports are scoped, expiring and checksummed against the event sequence."
        actions={<Button variant="primary" onClick={() => setOpen(true)} icon={<Download size={15} />}>Prepare export</Button>}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={3} />}
      {data && (
        <Panel flush>
          <table className="table">
            <thead><tr><th>Patient</th><th>Scope</th><th>Prepared</th><th>Expires</th><th>Checksum</th><th>State</th></tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.id}>
                  <td className="strong small">{r.patient}</td>
                  <td className="small">{r.scope.replace(/_/g, " ")}</td>
                  <td className="small">{relative(r.created_at)}<div className="tiny">{r.requested_by}</div></td>
                  <td className="small">{relative(r.expires_at)}</td>
                  <td className="mono tiny">{r.checksum ?? "—"}</td>
                  <td><StateBadge value={r.state} /></td>
                </tr>
              ))}
              {data.length === 0 && <tr><td colSpan={6}><span className="small muted">No exports prepared.</span></td></tr>}
            </tbody>
          </table>
        </Panel>
      )}

      <Modal
        title="Prepare a record export"
        open={open}
        onClose={() => { setOpen(false); setManifest(null); }}
        footer={
          <>
            <Button variant="ghost" onClick={() => { setOpen(false); setManifest(null); }}>Close</Button>
            {manifest ? <Button variant="primary" onClick={download} icon={<Download size={14} />}>Download JSON</Button> : <Button variant="primary" loading={busy} onClick={create} disabled={!patientId}>Prepare</Button>}
          </>
        }
      >
        {manifest ? (
          <div className="stack">
            <InfoNote>{manifest.events} events · checksum <span className="mono">{manifest.checksum.slice(0, 16)}</span></InfoNote>
            <div style={{ maxHeight: 300, overflow: "auto" }} className="stack">
              {manifest.manifest.map((m, i) => (
                <div key={i} className="small" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 6 }}>
                  {m.summary}<div className="tiny">{titleCase(m.type)} · {relative(m.at)}</div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <Field label="Patient">
            <select className="select" value={patientId} onChange={(e) => setPatientId(e.target.value)}>
              <option value="">Choose a patient…</option>
              {patients.data?.map((p) => <option key={p.id} value={p.id}>{p.display_name} · {p.external_ref}</option>)}
            </select>
          </Field>
        )}
      </Modal>
    </>
  );
}
