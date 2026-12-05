import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowRight, Camera, Check, Clock, FileText, MessageSquare, Phone, ShieldCheck, Siren } from "lucide-react";
import { get, patch, post } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import { fmtDate, fmtDateTime, fmtTime, relative, titleCase } from "../lib/format";
import { Badge, Button, Empty, ErrorNote, Field, InfoNote, Loading, PageHead, Panel, StateBadge } from "../components/ui";
import type { CareEvent, Consent } from "../lib/types";

type FamilyHomeData = {
  practice: { name: string; phone: string | null; emergency_text: string | null; timezone: string | null };
  patients: {
    patient: { id: string; display_name: string; first_name: string; appliance: string | null; status: string };
    relationship: string;
    next_visit: string | null;
    next_visit_kind: string | null;
    open_tasks: number;
    unread_messages: number;
  }[];
};

export function FamilyHome() {
  const { data, loading, error } = useAsync<FamilyHomeData>(() => get("/v1/family/home"), []);
  const primary = data?.patients[0]?.patient.id;
  const digest = useAsync<DigestData>(
    () => (primary ? get(`/v1/patients/${primary}/digest`) : Promise.resolve(null as unknown as DigestData)),
    [primary],
  );
  const tz = data?.practice.timezone;

  return (
    <>
      <PageHead
        eyebrow="Care circle"
        title="Your care, in one place"
        lede="Visits, tasks and clinician replies for the people in your care. Nothing here is generated — every reply comes from your orthodontic team."
      />

      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="stack" style={{ gap: 18 }}>
          <div className="hero-band">
            <div style={{ flex: 1 }}>
              <h2>{data.practice.name}</h2>
              <p>
                {data.practice.phone ? `Call the practice on ${data.practice.phone}. ` : ""}
                Messages are monitored during opening hours; this is not a live emergency channel.
              </p>
            </div>
            {data.practice.phone && (
              <a className="btn btn-lg" href={`tel:${data.practice.phone.replace(/[^\d+]/g, "")}`} style={{ background: "#fff", color: "#0d2b27", borderColor: "#fff" }}>
                <Phone size={16} /> Call practice
              </a>
            )}
          </div>

          {data.patients.length === 0 && (
            <Empty title="No linked patient yet">
              Your practice has not verified a care relationship for this account. Contact the front desk.
            </Empty>
          )}

          <div className="grid family-grid">
            {data.patients.map((row) => (
              <div className="card" key={row.patient.id}>
                <div className="card-head">
                  <div>
                    <h3>{row.patient.display_name}</h3>
                    <div className="tiny">linked as {row.relationship} · {row.patient.appliance ?? "treatment"}</div>
                  </div>
                  <div className="right">
                    <StateBadge value={row.patient.status} />
                  </div>
                </div>
                <div className="card-body stack">
                  <div className="row" style={{ gap: 22 }}>
                    <div>
                      <div className="tiny">Next visit</div>
                      <div className="strong">
                        {row.next_visit ? `${fmtDate(row.next_visit, tz)} · ${fmtTime(row.next_visit, tz)}` : "Not yet booked"}
                      </div>
                    </div>
                    <div>
                      <div className="tiny">Open tasks</div>
                      <div className="strong mono">{row.open_tasks}</div>
                    </div>
                    <div>
                      <div className="tiny">Messages</div>
                      <div className="strong mono">{row.unread_messages}</div>
                    </div>
                  </div>
                  <div className="row wrap" style={{ gap: 8 }}>
                    <Link className="btn btn-sm btn-primary" to={`/family/patients/${row.patient.id}/today`}>
                      Today's plan
                    </Link>
                    <Link className="btn btn-sm" to={`/family/patients/${row.patient.id}/timeline`}>
                      <FileText size={14} /> View record
                    </Link>
                    <Link className="btn btn-sm" to={`/family/patients/${row.patient.id}/report-problem`}>
                      <Camera size={14} /> Report a problem
                    </Link>
                    <Link className="btn btn-sm btn-ghost" to={`/family/patients/${row.patient.id}/digest`}>
                      Weekly digest
                    </Link>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {digest.data && digest.data.highlights.length > 0 && (
            <Panel title="Recent updates" right={<span className="tiny">last 7 days</span>} flush>
              {digest.data.highlights.slice(0, 5).map((h, i) => (
                <div key={i} style={{ padding: "12px 18px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row">
                    <span className="small">{h.summary}</span>
                    <span className="spacer" />
                    <span className="tiny">{relative(h.at)}</span>
                  </div>
                  <div className="tiny" style={{ marginTop: 2 }}>{titleCase(h.type)}</div>
                </div>
              ))}
            </Panel>
          )}
        </div>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ today */
type TodayData = {
  tasks: { id: string; title: string; detail: string; due_at: string | null; state: string }[];
  next_visit: { id: string; starts_at: string; kind: string; chair: string | null } | null;
  instruction: string | null;
  instruction_at: string | null;
  check_ins: { id: string; payload: Record<string, string | number | boolean>; submitted_at: string }[];
};

export function FamilyToday() {
  const { patientId = "" } = useParams();
  const { data, loading, error, reload } = useAsync<TodayData>(() => get(`/v1/patients/${patientId}/today`), [patientId]);
  const [checkin, setCheckin] = useState({ pain: 2, appliance_ok: true, hygiene: 3, note: "" });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const complete = async (taskId: string) => {
    await patch(`/v1/patients/${patientId}/tasks/${taskId}`, { state: "done" });
    void reload();
  };

  const submitCheckIn = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await post(`/v1/patients/${patientId}/check-ins`, checkin);
      setDone(true);
      void reload();
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Check-in could not be sent.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Today"
        title="What matters today"
        lede="Your instructions, tasks and a quick check-in. A clinician reviews anything you flag."
        actions={
          <>
            <Link className="btn" to={`/family/patients/${patientId}/timeline`}>Full record</Link>
            <Link className="btn btn-primary" to={`/family/patients/${patientId}/report-problem`}>Report a problem</Link>
          </>
        }
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            {data.instruction && (
              <Panel title="Clinician instruction" right={data.instruction_at ? <span className="tiny">{relative(data.instruction_at)}</span> : null}>
                <p style={{ fontSize: 14.5, lineHeight: 1.6 }}>{data.instruction}</p>
              </Panel>
            )}

            <Panel title="Tasks" flush>
              {data.tasks.length === 0 ? (
                <div style={{ padding: 18 }}>
                  <Empty title="Nothing due today">New tasks appear here as your treatment plan progresses.</Empty>
                </div>
              ) : (
                <table className="table">
                  <tbody>
                    {data.tasks.map((t) => (
                      <tr key={t.id}>
                        <td>
                          <div className="strong">{t.title}</div>
                          <div className="small muted">{t.detail}</div>
                        </td>
                        <td style={{ width: 130 }} className="small muted">
                          {t.due_at ? `due ${fmtDateTime(t.due_at)}` : "no deadline"}
                        </td>
                        <td style={{ width: 110 }}>
                          <Button size="sm" variant="ghost" icon={<Check size={14} />} onClick={() => void complete(t.id)}>
                            Done
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>

            <Panel title="Structured check-in">
              {done ? (
                <InfoNote>Check-in received. If anything you reported needs attention, a clinician will review it and reply in your record.</InfoNote>
              ) : (
                <form onSubmit={submitCheckIn} className="stack">
                  {err && <ErrorNote message={err} />}
                  <Field label={`Discomfort right now — ${checkin.pain}/10`}>
                    <input
                      type="range"
                      min={0}
                      max={10}
                      value={checkin.pain}
                      onChange={(e) => setCheckin({ ...checkin, pain: Number(e.target.value) })}
                      style={{ width: "100%" }}
                    />
                  </Field>
                  <Field label={`Confidence with cleaning — ${checkin.hygiene}/5`}>
                    <input
                      type="range"
                      min={0}
                      max={5}
                      value={checkin.hygiene}
                      onChange={(e) => setCheckin({ ...checkin, hygiene: Number(e.target.value) })}
                      style={{ width: "100%" }}
                    />
                  </Field>
                  <label className="row small" style={{ gap: 8 }}>
                    <input
                      type="checkbox"
                      checked={checkin.appliance_ok}
                      onChange={(e) => setCheckin({ ...checkin, appliance_ok: e.target.checked })}
                    />
                    My appliance feels secure and is not broken
                  </label>
                  <Field label="Anything else?">
                    <textarea
                      className="textarea"
                      value={checkin.note}
                      onChange={(e) => setCheckin({ ...checkin, note: e.target.value })}
                      placeholder="Optional note for your clinician"
                    />
                  </Field>
                  <div>
                    <Button type="submit" variant="primary" loading={busy}>Send check-in</Button>
                  </div>
                </form>
              )}
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Next visit">
              {data.next_visit ? (
                <div className="stack">
                  <div>
                    <div className="tiny">When</div>
                    <div className="strong" style={{ fontSize: 17 }}>{fmtDateTime(data.next_visit.starts_at)}</div>
                  </div>
                  <div className="row" style={{ gap: 16 }}>
                    <Badge tone="teal">{titleCase(data.next_visit.kind)}</Badge>
                    {data.next_visit.chair && <span className="small muted">{data.next_visit.chair}</span>}
                  </div>
                  <Link className="btn" to="/safe-route">Directions & contact</Link>
                </div>
              ) : (
                <Empty title="No visit booked">Call the practice to arrange your next appointment.</Empty>
              )}
            </Panel>

            <Panel title="Recent check-ins" flush>
              {data.check_ins.length === 0 ? (
                <div style={{ padding: 18 }}><span className="small muted">No check-ins yet.</span></div>
              ) : (
                <div className="stack" style={{ gap: 0 }}>
                  {data.check_ins.map((c) => (
                    <div key={c.id} style={{ padding: "12px 18px", borderBottom: "1px solid var(--line)" }}>
                      <div className="row small">
                        <span className="mono">{String(c.payload.pain)}/10 discomfort</span>
                        <span className="muted">·</span>
                        <span className="mono">{String(c.payload.hygiene)}/5 cleaning</span>
                        <span className="spacer" />
                        <span className="muted tiny">{relative(c.submitted_at)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}

/* --------------------------------------------------------------- timeline */
type TimelineData = { events: CareEvent[]; projection: string; note: string | null };
type Message = { id: string; body: string; author: string; published_at: string; audience: string; acknowledged: boolean };

export function FamilyTimeline() {
  const { patientId = "" } = useParams();
  const { data, loading, error, reload } = useAsync<TimelineData>(() => get(`/v1/patients/${patientId}/timeline`), [patientId]);
  const messages = useAsync<Message[]>(() => get(`/v1/patients/${patientId}/messages`), [patientId]);
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);

  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!body.trim()) return;
    setBusy(true);
    try {
      await post(`/v1/patients/${patientId}/messages`, { body, audience: "family" });
      setBody("");
      void messages.reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Care record"
        title="Your orthodontic record"
        lede="A single, continuous record. Entries are appended, never rewritten — corrections stay visible as linked entries."
        actions={<Link className="btn btn-primary" to={`/family/patients/${patientId}/report-problem`}>Report a problem</Link>}
      />
      {error && <ErrorNote message={error} />}
      {(loading || messages.loading) && <Loading lines={5} />}

      {data && (
        <div className="split">
          <Panel title="Care timeline" right={<span className="tiny">{data.events.length} entries</span>} flush>
            <div style={{ padding: "18px 18px 4px" }}>
              {data.events.length === 0 && <Empty title="No entries yet">Your record starts with your first visit.</Empty>}
              <div className="timeline">
                {data.events.map((e) => (
                  <div className="timeline-item" key={e.id}>
                    <div className="timeline-when">{fmtDate(e.recorded_at)}<br />{fmtTime(e.recorded_at)}</div>
                    <div className="timeline-rail">
                      <span className={`timeline-dot ${e.type.includes("triage") ? "clay" : ""}`} />
                    </div>
                    <div className="timeline-body">
                      <div className="t">{e.summary}</div>
                      <div className="m">
                        {titleCase(e.type)}
                        {e.actor ? ` · ${e.actor}` : ""}
                        {e.superseded ? " · superseded by a correction" : ""}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </Panel>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Messages with your team" flush>
              <div style={{ maxHeight: 420, overflowY: "auto" }}>
                {messages.data?.length === 0 && <div style={{ padding: 18 }}><span className="small muted">No messages yet.</span></div>}
                {messages.data?.map((m) => (
                  <div key={m.id} style={{ padding: "12px 16px", borderBottom: "1px solid var(--line)" }}>
                    <div className="row small" style={{ justifyContent: "space-between" }}>
                      <span className="strong">{m.author}</span>
                      <span className="tiny">{relative(m.published_at)}</span>
                    </div>
                    <p className="small" style={{ marginTop: 4 }}>{m.body}</p>
                  </div>
                ))}
              </div>
              <form onSubmit={send} style={{ padding: 14, borderTop: "1px solid var(--line)", display: "grid", gap: 8 }}>
                <textarea
                  className="textarea"
                  style={{ minHeight: 68 }}
                  placeholder="Write to your care team…"
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                />
                <div className="row">
                  <span className="tiny">For urgent problems use Report a problem.</span>
                  <Button size="sm" variant="primary" type="submit" loading={busy} style={{ marginLeft: "auto" }}>
                    <MessageSquare size={14} /> Send
                  </Button>
                </div>
              </form>
            </Panel>

            <Panel title="How this record works">
              <div className="stack small muted">
                <p>Entries marked “staff” are clinical notes visible to your care team. You see everything that concerns your care.</p>
                <p>If a clinician corrects an entry, both the original and the correction remain in the record.</p>
              </div>
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}

/* ----------------------------------------------------------------- report */
type Meta = { categories: { id: string; label: string }[]; severity_hints: { id: string; label: string }[]; note: string };

export function FamilyReport() {
  const { patientId = "" } = useParams();
  const meta = useAsync<Meta>(() => get("/v1/reports/meta"), []);
  const [form, setForm] = useState({ title: "", description: "", category: "pain", severity_hint: "mild" });
  const [photo, setPhoto] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<{ id: string; message: string } | null>(null);

  const onFile = (file: File | null) => {
    if (!file) return setPhoto(null);
    if (file.size > 6 * 1024 * 1024) {
      setError("Photos must be 6 MB or smaller.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setPhoto(String(reader.result));
    reader.readAsDataURL(file);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await post<{ id: string; message: string }>(`/v1/patients/${patientId}/problem-reports`, {
        ...form,
        photo_data_url: photo,
      });
      setSent(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The report could not be sent.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Report a problem"
        title="Tell us what is happening"
        lede="Describe what you can see and feel. You will not be asked to judge urgency — a clinician reviews every report and decides."
      />
      {meta.data && meta.data.note && <InfoNote>{meta.data.note}</InfoNote>}

      {sent ? (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="card-body stack">
            <div className="row" style={{ gap: 10 }}>
              <span className="badge teal" style={{ padding: "4px 10px" }}>Received</span>
              <span className="small muted">Reference {sent.id.slice(0, 8)}</span>
            </div>
            <h2 style={{ fontSize: 20 }}>Your report is with the clinical team.</h2>
            <p className="muted" style={{ maxWidth: "62ch" }}>{sent.message}</p>
            <div className="note warn">
              If your face is swelling, you cannot swallow, or a tooth has been knocked out, call the practice now or go to
              urgent care. Do not wait for a reply in the app.
            </div>
            <div className="row">
              <Link className="btn btn-primary" to={`/family/patients/${patientId}/timeline`}>View your record</Link>
              <Link className="btn btn-ghost" to="/safe-route">Emergency route</Link>
            </div>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="card" style={{ marginTop: 16 }}>
          <div className="card-body stack" style={{ gap: 16 }}>
            {error && <ErrorNote message={error} />}
            <Field label="What is wrong?">
              <input
                className="input"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                placeholder="e.g. Bracket rubbing on my cheek"
                maxLength={120}
                required
              />
            </Field>
            <Field label="Category">
              <div className="pill-row">
                {meta.data?.categories.map((c) => (
                  <button
                    type="button"
                    key={c.id}
                    className={`pill ${form.category === c.id ? "on" : ""}`}
                    onClick={() => setForm({ ...form, category: c.id })}
                    style={{ cursor: "pointer", padding: "6px 12px" }}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </Field>
            <Field label="How much is it affecting you?">
              <div className="stack" style={{ gap: 6 }}>
                {meta.data?.severity_hints.map((s) => (
                  <label key={s.id} className="row small" style={{ gap: 8 }}>
                    <input
                      type="radio"
                      name="severity"
                      checked={form.severity_hint === s.id}
                      onChange={() => setForm({ ...form, severity_hint: s.id })}
                    />
                    {s.label}
                  </label>
                ))}
              </div>
            </Field>
            <Field label="Describe it in your own words" hint="When did it start? What makes it worse?">
              <textarea
                className="textarea"
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                required
                minLength={5}
              />
            </Field>
            <Field label="Photo (optional)" hint="JPG, PNG or WebP up to 6 MB. Photos are stored privately and are never analysed automatically.">
              <div className="row">
                <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
                {photo && <img src={photo} alt="Selected" style={{ width: 54, height: 54, objectFit: "cover", borderRadius: 8, border: "1px solid var(--line)" }} />}
              </div>
            </Field>
            <div className="row">
              <span className="tiny">Human review · replies appear in your record</span>
              <Button type="submit" variant="primary" size="lg" loading={busy} style={{ marginLeft: "auto" }}>
                Send to clinical team <ArrowRight size={16} />
              </Button>
            </div>
          </div>
        </form>
      )}
    </>
  );
}

/* ----------------------------------------------------------------- digest */
type DigestData = {
  window_days: number;
  published_at: string;
  next_visit: string | null;
  tasks: { id: string; title: string; due_at: string | null }[];
  highlights: { summary: string; type: string; at: string }[];
};

export function FamilyDigest() {
  const { patientId = "" } = useParams();
  const { data, loading, error } = useAsync<DigestData>(() => get(`/v1/patients/${patientId}/digest`), [patientId]);

  return (
    <>
      <PageHead eyebrow="Weekly digest" title="The last seven days" lede="A short, approved summary your practice publishes for you." />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}
      {data && (
        <div className="split">
          <Panel title="Highlights" flush>
            <div className="stack" style={{ gap: 0 }}>
              {data.highlights.length === 0 && <div style={{ padding: 18 }}><Empty title="A quiet week">No new entries in the last seven days.</Empty></div>}
              {data.highlights.map((h, i) => (
                <div key={i} style={{ padding: "14px 18px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <span className="strong">{h.summary}</span>
                    <span className="tiny">{relative(h.at)}</span>
                  </div>
                  <div className="tiny" style={{ marginTop: 3 }}>{titleCase(h.type)}</div>
                </div>
              ))}
            </div>
          </Panel>
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Next visit">
              <div className="strong">{data.next_visit ? fmtDateTime(data.next_visit) : "Not booked"}</div>
            </Panel>
            <Panel title="Still to do" flush>
              {data.tasks.length === 0 ? (
                <div style={{ padding: 18 }}><span className="small muted">Nothing outstanding.</span></div>
              ) : (
                data.tasks.map((t) => (
                  <div key={t.id} style={{ padding: "11px 18px", borderBottom: "1px solid var(--line)" }} className="small">
                    <div className="row"><Clock size={13} className="muted" /><span>{t.title}</span></div>
                  </div>
                ))
              )}
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}

/* ---------------------------------------------------------------- sharing */
type SharingData = {
  links: { id: string; patient: string; patient_id: string; relationship: string; scope: string; status: string; verified_at: string | null }[];
  consents: Consent[];
  channels: Record<string, boolean>;
};

const PURPOSES = [
  { id: "care_updates", label: "Care updates and appointment messages" },
  { id: "photo_review", label: "Photo review by the clinical team" },
  { id: "research", label: "De-identified quality improvement" },
];

export function FamilySharing() {
  const { data, loading, error, reload } = useAsync<SharingData>(() => get("/v1/family/access-and-sharing"), []);
  const [busy, setBusy] = useState<string | null>(null);

  const decide = async (purpose: string, decision: "granted" | "withdrawn") => {
    setBusy(purpose);
    try {
      await post("/v1/family/consents", { purpose, decision, version: "v1" });
      void reload();
    } finally {
      setBusy(null);
    }
  };

  const latest = useMemo(() => {
    const map: Record<string, Consent> = {};
    data?.consents.forEach((c) => {
      if (!map[c.purpose]) map[c.purpose] = c;
    });
    return map;
  }, [data]);

  return (
    <>
      <PageHead
        eyebrow="Privacy"
        title="Access and sharing"
        lede="Who can see what, which purposes you have agreed to, and how to withdraw."
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={3} />}
      {data && (
        <div className="split">
          <Panel title="People with access" flush>
            <table className="table">
              <thead>
                <tr><th>Person</th><th>Relationship</th><th>Scope</th><th>Status</th></tr>
              </thead>
              <tbody>
                {data.links.map((l) => (
                  <tr key={l.id}>
                    <td className="strong">{l.patient}</td>
                    <td className="small">{l.relationship}</td>
                    <td className="small">{l.scope.replace(/_/g, " ")}</td>
                    <td><StateBadge value={l.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Consent by purpose" flush>
              {PURPOSES.map((p) => {
                const current = latest[p.id];
                const granted = current?.decision === "granted" && !current?.withdrawn_at;
                return (
                  <div key={p.id} style={{ padding: "13px 18px", borderBottom: "1px solid var(--line)" }}>
                    <div className="row" style={{ justifyContent: "space-between", gap: 10 }}>
                      <div>
                        <div className="small strong">{p.label}</div>
                        <div className="tiny">{granted ? `Granted ${relative(current.granted_at)} · version ${current.version}` : "Not agreed"}</div>
                      </div>
                      {granted ? (
                        <Button size="sm" variant="ghost" loading={busy === p.id} onClick={() => void decide(p.id, "withdrawn")}>
                          Withdraw
                        </Button>
                      ) : (
                        <Button size="sm" variant="primary" loading={busy === p.id} onClick={() => void decide(p.id, "granted")}>
                          Agree
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </Panel>
            <Panel title="Channels">
              <div className="stack small">
                <div className="row"><ShieldCheck size={14} /> In‑app messages are always on.</div>
                <div className="row muted"><Phone size={14} /> SMS prompts respect quiet hours (8pm–7am).</div>
              </div>
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}
