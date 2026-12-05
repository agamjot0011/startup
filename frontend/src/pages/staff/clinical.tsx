import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Check, CheckCircle2, ClipboardList, Plus, ShieldCheck } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDate, fmtDateTime, fmtTime, relative, titleCase } from "../../lib/format";
import {
  Badge,
  Button,
  Empty,
  ErrorNote,
  Field,
  InfoNote,
  Kpi,
  Loading,
  PageHead,
  Panel,
  StateBadge,
  useToast,
} from "../../components/ui";
import type { Appointment } from "../../lib/types";

export function ChairList() {
  const [day, setDay] = useState(() => new Date().toISOString().slice(0, 10));
  const { data, loading, error } = useAsync<Appointment[]>(() => get(`/v1/appointments?day=${day}`), [day]);

  const grouped = useMemo(() => {
    const map: Record<string, Appointment[]> = {};
    (data ?? []).forEach((a) => {
      const chair = a.chair ?? "Unassigned";
      map[chair] = [...(map[chair] ?? []), a];
    });
    return map;
  }, [data]);

  return (
    <>
      <PageHead
        eyebrow="Chairside"
        title="Chair list"
        lede="The exact patient, in the exact chair, with the capture checklist and the visit brief one click away."
        actions={
          <input className="input" type="date" value={day} onChange={(e) => setDay(e.target.value)} style={{ width: 170 }} />
        }
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={5} />}
      {data && data.length === 0 && <Empty title="No visits on this day">Pick another date or check the booking queue.</Empty>}
      {data && data.length > 0 && (
        <div className="grid grid-2">
          {Object.entries(grouped).map(([chair, appts]) => (
            <Panel key={chair} title={chair} right={<span className="tiny">{appts.length} visits</span>} flush>
              {appts.map((a) => (
                <div key={a.id} style={{ padding: "13px 18px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row" style={{ gap: 10 }}>
                    <span className="mono strong">{fmtTime(a.starts_at)}</span>
                    <div>
                      <div className="strong">{a.patient}</div>
                      <div className="tiny">
                        {a.external_ref} · {titleCase(a.kind)} · {a.captures} captures
                        {a.brief_signed ? " · brief signed" : ""}
                      </div>
                    </div>
                    <span className="spacer" />
                    <StateBadge value={a.status} />
                  </div>
                  <div className="row" style={{ gap: 6, marginTop: 8 }}>
                    <Link className="btn btn-sm btn-primary" to={`/staff/appointments/${a.id}/chair`}>Chair card</Link>
                    <Link className="btn btn-sm" to={`/staff/appointments/${a.id}/brief`}>Visit brief</Link>
                    <Link className="btn btn-sm btn-ghost" to={`/staff/patients/${a.patient_id}/timeline`}>Record</Link>
                  </div>
                </div>
              ))}
            </Panel>
          ))}
        </div>
      )}
    </>
  );
}

type ChairData = {
  id: string;
  patient_id: string;
  patient: string;
  external_ref: string | null;
  date_of_birth: string | null;
  appliance: string | null;
  risk_note: string | null;
  starts_at: string;
  chair: string | null;
  kind: string;
  status: string;
  checklist_version: string;
  capture_types: { id: string; label: string; fields: string[] }[];
  captures: { id: string; type: string; content: Record<string, string>; by: string | null; at: string }[];
  recent_reports: { id: string; title: string; urgency: string | null; status: string; at: string }[];
  open_cards: number;
};

export function Chair() {
  const { appointmentId = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<ChairData>(() => get(`/v1/appointments/${appointmentId}/chair`), [appointmentId]);
  const [type, setType] = useState("appliance_check");
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const spec = data?.capture_types.find((t) => t.id === type);

  const save = async () => {
    setBusy(true);
    try {
      await post(`/v1/appointments/${appointmentId}/captures`, {
        capture_type: type,
        content: Object.fromEntries(Object.entries(values).filter(([, v]) => v !== "")),
      });
      toast.ok("Capture saved to the record.");
      setValues({});
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Capture failed.");
    } finally {
      setBusy(false);
    }
  };

  const setStatus = async (status: string) => {
    try {
      await post(`/v1/appointments/${appointmentId}/status`, { status });
      toast.ok(`Appointment marked ${status.replace("_", " ")}.`);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not update the appointment.");
    }
  };

  return (
    <>
      <PageHead
        eyebrow={data ? `${data.chair ?? "Chair"} · ${fmtTime(data.starts_at)}` : "Chair card"}
        title={data?.patient ?? "Patient"}
        lede={data ? `${titleCase(data.kind)} · ${data.appliance ?? "appliance"} · checklist ${data.checklist_version}` : ""}
        actions={
          <>
            <Button variant="ghost" icon={<ArrowLeft size={14} />} onClick={() => navigate("/staff/chair")}>Chair list</Button>
            <Button icon={<ClipboardList size={15} />} onClick={() => navigate(`/staff/appointments/${appointmentId}/brief`)}>Visit brief</Button>
          </>
        }
      />
      {(loading || error) && (error ? <ErrorNote message={error} /> : <Loading lines={3} />)}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Capture checklist" right={<StateBadge value={data.status} />}>
              <div className="stack" style={{ gap: 14 }}>
                <div className="pill-row">
                  {data.capture_types.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      className={`pill ${type === t.id ? "on" : ""}`}
                      style={{ cursor: "pointer", padding: "6px 12px" }}
                      onClick={() => {
                        setType(t.id);
                        setValues({});
                      }}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                {spec && (
                  <div className="stack">
                    {spec.fields.map((f) => (
                      <Field key={f} label={titleCase(f)}>
                        {f === "notes" || f === "text" ? (
                          <textarea className="textarea" style={{ minHeight: 70 }} value={values[f] ?? ""} onChange={(e) => setValues({ ...values, [f]: e.target.value })} />
                        ) : (
                          <input className="input" value={values[f] ?? ""} onChange={(e) => setValues({ ...values, [f]: e.target.value })} />
                        )}
                      </Field>
                    ))}
                    <div>
                      <Button variant="primary" loading={busy} onClick={save} icon={<Plus size={15} />}>
                        Save capture
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </Panel>

            <Panel title="Captured this visit" flush>
              {data.captures.length === 0 && <div style={{ padding: 18 }}><span className="small muted">Nothing captured yet.</span></div>}
              {data.captures.map((c) => (
                <div key={c.id} style={{ padding: "12px 18px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row">
                    <span className="strong small">{titleCase(c.type)}</span>
                    <span className="spacer" />
                    <span className="tiny">{c.by ?? "staff"} · {relative(c.at)}</span>
                  </div>
                  <div className="small muted" style={{ marginTop: 2 }}>
                    {Object.entries(c.content).map(([k, v]) => `${titleCase(k)}: ${v}`).join(" · ")}
                  </div>
                </div>
              ))}
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Patient context">
              <dl className="kv">
                <dt>Reference</dt><dd className="mono">{data.external_ref}</dd>
                <dt>Appliance</dt><dd>{data.appliance ?? "—"}</dd>
                <dt>Open loops</dt><dd className="mono">{data.open_cards}</dd>
                <dt>Visit</dt><dd>{fmtDateTime(data.starts_at)}</dd>
              </dl>
              {data.risk_note && <div className="note warn" style={{ marginTop: 10 }}>{data.risk_note}</div>}
              <div className="row wrap" style={{ gap: 6, marginTop: 12 }}>
                <Button size="sm" onClick={() => void setStatus("checked_in")}>Checked in</Button>
                <Button size="sm" onClick={() => void setStatus("in_chair")}>In chair</Button>
                <Button size="sm" onClick={() => void setStatus("complete")}>Complete</Button>
              </div>
            </Panel>

            <Panel title="Recent reports" flush>
              {data.recent_reports.length === 0 && <div style={{ padding: 16 }}><span className="small muted">No recent reports.</span></div>}
              {data.recent_reports.map((r) => (
                <Link key={r.id} to={`/staff/triage/${r.id}`} style={{ textDecoration: "none", color: "inherit" }}>
                  <div style={{ padding: "10px 16px", borderBottom: "1px solid var(--line)" }}>
                    <div className="row">
                      <span className="small">{r.title}</span>
                      <span className="spacer" />
                      {r.urgency && <StateBadge value={r.urgency} />}
                    </div>
                    <div className="tiny">{relative(r.at)}</div>
                  </div>
                </Link>
              ))}
            </Panel>

            <InfoNote>
              Captures are append-only and attributed. Nothing you type here is interpreted by a model.
            </InfoNote>
          </div>
        </div>
      )}
    </>
  );
}

const ATTESTATION =
  "I have reviewed this brief, the captures and the open loops, and I confirm the clinical plan for this visit.";

type BriefData = {
  brief_id: string;
  appointment_id: string;
  patient: string;
  patient_id: string;
  events_since: string;
  event_count: number;
  events: { type: string; summary: string; at: string }[];
  open_cards: { id: string; title: string; state: string; priority: string; card_type: string; due_at: string | null }[];
  snapshot_hash: string;
  generated_at: string;
  signed: boolean;
  stale_signature: boolean;
  events_since_signature: number;
  signature: {
    signer: string;
    signed_at: string;
    attestation: string;
    snapshot_hash: string;
    valid: boolean;
  } | null;
  timezone: string;
};

export function Brief() {
  const { appointmentId = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<BriefData>(() => get(`/v1/appointments/${appointmentId}/brief`), [appointmentId]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const sign = async () => {
    if (!data) return;
    setBusy(true);
    try {
      await post(`/v1/appointments/${appointmentId}/brief/sign`, {
        attestation: ATTESTATION,
        snapshot_hash: data.snapshot_hash,
        note,
      });
      toast.ok("Brief signed and locked to this snapshot.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Signature failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow={data ? `Snapshot ${data.snapshot_hash.slice(0, 10)}` : "Visit brief"}
        title={data ? `Brief · ${data.patient}` : "Visit brief"}
        lede={data ? `Everything since ${fmtDateTime(data.events_since)} · ${data.event_count} events · generated ${relative(data.generated_at)}` : ""}
        actions={
          <Button variant="ghost" icon={<ArrowLeft size={14} />} onClick={() => navigate(`/staff/appointments/${appointmentId}/chair`)}>
            Back to chair
          </Button>
        }
      />
      {(loading || error) && (error ? <ErrorNote message={error} /> : <Loading lines={4} />)}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Since the last visit" flush>
              {data.events.length === 0 && <div style={{ padding: 18 }}><span className="small muted">No entries since the last completed visit.</span></div>}
              {data.events.map((e, i) => (
                <div key={i} style={{ padding: "11px 18px", borderBottom: "1px solid var(--line)" }}>
                  <div className="small">{e.summary}</div>
                  <div className="tiny">{titleCase(e.type)} · {relative(e.at)}</div>
                </div>
              ))}
            </Panel>

            <Panel title="Open loops" flush>
              {data.open_cards.length === 0 && <div style={{ padding: 18 }}><span className="small muted">No open loops.</span></div>}
              {data.open_cards.map((c) => (
                <div key={c.id} style={{ padding: "11px 18px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row">
                    <span className="small strong">{c.title}</span>
                    <span className="spacer" />
                    <StateBadge value={c.priority} />
                    <StateBadge value={c.state} />
                  </div>
                  <div className="tiny">{titleCase(c.card_type)}{c.due_at ? ` · due ${relative(c.due_at)}` : ""}</div>
                </div>
              ))}
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            {data.signed && data.signature ? (
              <Panel title="Signed">
                <div className="stack small">
                  <div className="row"><ShieldCheck size={16} style={{ color: "var(--teal)" }} /> <b>{data.signature.signer}</b></div>
                  <div className="muted">Signed {relative(data.signature.signed_at)} against snapshot <span className="mono">{data.signature.snapshot_hash.slice(0, 12)}</span></div>
                  <div className="note">{data.signature.attestation}</div>
                </div>
              </Panel>
            ) : (
              <Panel title="Doctor sign-off">
                <div className="stack">
                  {data.stale_signature && data.signature ? (
                    <InfoNote tone="warn">
                      This brief was signed by {data.signature.signer} {relative(data.signature.signed_at)}, but{" "}
                      {data.events_since_signature} new {data.events_since_signature === 1 ? "entry has" : "entries have"} arrived
                      since. That signature no longer covers the record — review and sign again.
                    </InfoNote>
                  ) : (
                    <InfoNote>
                      Signing locks this brief to its exact snapshot. If anything changes afterwards the signature no longer
                      applies and the brief must be reviewed again.
                    </InfoNote>
                  )}
                  <Field label="Attestation">
                    <p
                      className="small"
                      style={{ background: "var(--surface-2)", border: "1px solid var(--line)", borderRadius: 8, padding: "10px 12px", margin: 0 }}
                    >
                      {ATTESTATION}
                    </p>
                  </Field>
                  <Field label="Note (optional)">
                    <textarea className="textarea" style={{ minHeight: 60 }} value={note} onChange={(e) => setNote(e.target.value)} />
                  </Field>
                  <Button variant="primary" loading={busy} onClick={sign} icon={<CheckCircle2 size={15} />}>
                    Sign brief
                  </Button>
                </div>
              </Panel>
            )}

            <div className="grid grid-2" style={{ gap: 12 }}>
              <Kpi label="Events" value={data.event_count} small />
              <Kpi label="Open loops" value={data.open_cards.length} small />
            </div>

            <Panel title="Snapshot">
              <div className="mono small" style={{ wordBreak: "break-all" }}>{data.snapshot_hash}</div>
              <div className="tiny" style={{ marginTop: 6 }}>SHA-256 over the ordered event projection</div>
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}
