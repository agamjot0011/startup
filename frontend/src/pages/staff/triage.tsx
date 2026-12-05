import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Camera, ShieldAlert, Sparkles } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDateTime, relative, titleCase } from "../../lib/format";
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
  Tabs,
  useToast,
} from "../../components/ui";
import type { ProblemReport } from "../../lib/types";

export function TriageQueue() {
  const [status, setStatus] = useState<"new" | "triaged" | "all" | "closed">("new");
  const path = status === "all" ? "/v1/problem-reports" : `/v1/problem-reports?status=${status}`;
  const { data, loading, error } = useAsync<ProblemReport[]>(() => get(path), [status]);
  const rows = data ?? [];

  return (
    <>
      <PageHead
        eyebrow="Human triage"
        title="Reports from families"
        lede="Nothing here is prioritised by a machine. The rule set suggests a route; a clinician sets the urgency and writes the reply."
        actions={<Link className="btn" to="/admin/content">Instruction library</Link>}
      />
      <div className="stack" style={{ gap: 16 }}>
        <Tabs
          tabs={[
            { id: "new", label: "Awaiting review", count: status === "new" ? rows.length : undefined },
            { id: "triaged", label: "Triaged" },
            { id: "closed", label: "Closed" },
            { id: "all", label: "All" },
          ]}
          value={status}
          onChange={(v) => setStatus(v as typeof status)}
        />
        {error && <ErrorNote message={error} />}
        {loading && <Loading lines={4} />}
        {data && (
          <Panel flush>
            <table className="table">
              <thead>
                <tr><th>Report</th><th>Patient</th><th>Received</th><th>Urgency</th><th>Status</th><th /></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <div className="strong">{r.title}</div>
                      <div className="tiny">
                        {titleCase(r.category)}
                        {r.severity_hint ? ` · reported ${r.severity_hint}` : ""}
                        {r.has_photo ? " · photo" : ""}
                      </div>
                    </td>
                    <td className="small">{r.patient}<div className="tiny">{r.external_ref}</div></td>
                    <td className="small">
                      {relative(r.created_at)}
                      <div className="tiny mono">{r.age_minutes < 60 ? `${Math.round(r.age_minutes)}m` : `${(r.age_minutes / 60).toFixed(1)}h`} waiting</div>
                    </td>
                    <td>{r.urgency ? <StateBadge value={r.urgency} /> : <span className="muted small">not set</span>}</td>
                    <td><StateBadge value={r.status} /></td>
                    <td style={{ textAlign: "right" }}>
                      <Link className="btn btn-sm" to={`/staff/triage/${r.id}`}>
                        {r.status === "new" ? "Review" : "Open"}
                      </Link>
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td colSpan={6}><span className="small muted">Nothing in this queue.</span></td></tr>
                )}
              </tbody>
            </table>
          </Panel>
        )}
      </div>
    </>
  );
}

type ReportDetail = {
  id: string;
  title: string;
  description: string;
  category: string;
  severity_hint: string | null;
  status: string;
  urgency: string | null;
  triage_note: string | null;
  approved_instruction: string | null;
  triaged_at: string | null;
  created_at: string;
  photo_url: string | null;
  card_id: string | null;
  patient: { id: string; name: string; external_ref: string | null; appliance: string | null; date_of_birth: string | null };
  rule_suggestion: { urgency: string; rule_id: string; sla_minutes: number; roles: string[]; instruction_slot: string };
  events: { summary: string; type: string; at: string }[];
  instruction_options: { id: string; title: string; slug: string; body: string; version: number }[];
};

export function TriageDetail() {
  const { reportId = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<ReportDetail>(() => get(`/v1/problem-reports/${reportId}`), [reportId]);
  const [urgency, setUrgency] = useState("routine");
  const [note, setNote] = useState("");
  const [instructionId, setInstructionId] = useState("");
  const [custom, setCustom] = useState("");
  const [roles, setRoles] = useState<string[]>(["orthodontist"]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (data?.rule_suggestion) {
      setUrgency(data.urgency ?? data.rule_suggestion.urgency);
      setRoles(data.rule_suggestion.roles ?? ["orthodontist"]);
      setNote("");
      const match = data.instruction_options.find((o) => o.slug.includes(data.rule_suggestion.instruction_slot.split("_")[0]));
      setInstructionId(match?.id ?? data.instruction_options[0]?.id ?? "");
    }
  }, [data]);

  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    try {
      await post(`/v1/problem-reports/${reportId}/triage`, {
        urgency,
        note,
        instruction_version_id: instructionId || null,
        instruction_text: instructionId ? null : custom,
        route_to: roles,
      });
      toast.ok("Triage saved, family replied, cards routed.");
      navigate("/staff/triage");
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Triage could not be saved.");
    } finally {
      setBusy(false);
    }
  };

  const preview = data ? data.instruction_options.find((o) => o.id === instructionId) : null;
  const roleOptions = ["orthodontist", "assistant", "front_desk"];

  return (
    <>
      <PageHead
        eyebrow={data ? `${titleCase(data.category)} · received ${relative(data.created_at)}` : "Triage"}
        title={data?.title ?? "Report"}
        lede={data ? `${data.patient.name} · ${data.patient.external_ref ?? "no ref"} · ${data.patient.appliance ?? "treatment"}` : ""}
        actions={
          <>
            <Button variant="ghost" icon={<ArrowLeft size={14} />} onClick={() => navigate("/staff/triage")}>Back to queue</Button>
            {data && data.status === "new" && (
              <Button variant="primary" loading={busy} onClick={() => void submit()} disabled={note.trim().length < 3} icon={<ArrowRight size={15} />}>
                Save triage
              </Button>
            )}
          </>
        }
      />
      {(loading || error) && (error ? <ErrorNote message={error} /> : <Loading lines={4} />)}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="What the family reported" right={<StateBadge value={data.status} />}>
              <p style={{ fontSize: 14.5, lineHeight: 1.6 }}>{data.description}</p>
              <div className="row wrap" style={{ gap: 8, marginTop: 12 }}>
                <Badge tone="neutral">{titleCase(data.category)}</Badge>
                {data.severity_hint && <Badge tone="gold">reported {data.severity_hint}</Badge>}
                {data.photo_url && <Badge tone="teal" dot>photo attached</Badge>}
                <span className="tiny">Family does not assign urgency — by design.</span>
              </div>
              {data.photo_url && (
                <div style={{ marginTop: 12 }}>
                  <img
                    src={data.photo_url}
                    alt="Reported photo"
                    style={{ maxWidth: "100%", maxHeight: 320, borderRadius: 10, border: "1px solid var(--line)" }}
                  />
                </div>
              )}
            </Panel>

            {data.status === "new" ? (
              <Panel title="Clinician decision">
                <form onSubmit={submit} className="stack" style={{ gap: 14 }}>
                  <InfoNote>
                    Rule <span className="mono">{data.rule_suggestion.rule_id}</span> suggests{" "}
                    <b>{data.rule_suggestion.urgency}</b> within {data.rule_suggestion.sla_minutes} minutes, routed to{" "}
                    {data.rule_suggestion.roles.join(", ")}. You decide the final urgency.
                  </InfoNote>

                  <Field label="Urgency (clinician decision)">
                    <div className="pill-row">
                      {["routine", "soon", "urgent"].map((u) => (
                        <button
                          key={u}
                          type="button"
                          className={`pill ${urgency === u ? "on" : ""}`}
                          style={{ cursor: "pointer", padding: "6px 14px" }}
                          onClick={() => setUrgency(u)}
                        >
                          {u}
                        </button>
                      ))}
                    </div>
                  </Field>

                  <Field label="Approved instruction to send" hint="Only active, approved content can be sent.">
                    <select className="select" value={instructionId} onChange={(e) => setInstructionId(e.target.value)}>
                      <option value="">Write a custom reply…</option>
                      {data.instruction_options.map((o) => (
                        <option key={o.id} value={o.id}>{o.title} · v{o.version}</option>
                      ))}
                    </select>
                  </Field>
                  {!instructionId && (
                    <Field label="Custom reply">
                      <textarea className="textarea" value={custom} onChange={(e) => setCustom(e.target.value)} minLength={10} required />
                    </Field>
                  )}
                  {preview && <div className="note">{preview.body}</div>}

                  <Field label="Internal triage note" hint="Recorded in the audit trail, not shown to the family.">
                    <textarea className="textarea" value={note} onChange={(e) => setNote(e.target.value)} placeholder="What you concluded and why" required />
                  </Field>

                  <Field label="Route work to">
                    <div className="pill-row">
                      {roleOptions.map((r) => (
                        <button
                          key={r}
                          type="button"
                          className={`pill ${roles.includes(r) ? "on" : ""}`}
                          style={{ cursor: "pointer", padding: "6px 12px" }}
                          onClick={() =>
                            setRoles((prev) => (prev.includes(r) ? prev.filter((x) => x !== r) : [...prev, r]))
                          }
                        >
                          {titleCase(r)}
                        </button>
                      ))}
                    </div>
                  </Field>

                  <div className="row">
                    <span className="tiny">Reply is published to the family feed and audited.</span>
                    <Button type="submit" variant="primary" loading={busy} style={{ marginLeft: "auto" }} icon={<ArrowRight size={15} />}>
                      Save triage
                    </Button>
                  </div>
                </form>
              </Panel>
            ) : (
              <Panel title="Decision recorded">
                <div className="stack">
                  <div className="row wrap" style={{ gap: 8 }}>
                    <StateBadge value={data.urgency} />
                    <span className="small muted">set {data.triaged_at ? relative(data.triaged_at) : ""}</span>
                  </div>
                  <div className="note">{data.approved_instruction}</div>
                  <div className="small"><b>Triage note:</b> {data.triage_note}</div>
                  {data.card_id && (
                    <Link className="btn btn-sm" to="/staff/inbox" style={{ justifySelf: "start" }}>Open linked loop</Link>
                  )}
                </div>
              </Panel>
            )}
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <div className="grid grid-2" style={{ gap: 12 }}>
              <Kpi label="Waiting" value={data.status === "new" ? relative(data.created_at).replace(" ago", "") : "—"} small />
              <Kpi label="Suggested SLA" value={`${data.rule_suggestion.sla_minutes}m`} small />
            </div>

            <Panel title="Rule suggestion" right={<Sparkles size={14} className="muted" />}>
              <div className="stack small">
                <div className="row"><span className="muted" style={{ width: 90 }}>Rule</span><span className="mono">{data.rule_suggestion.rule_id}</span></div>
                <div className="row"><span className="muted" style={{ width: 90 }}>Urgency</span><StateBadge value={data.rule_suggestion.urgency} /></div>
                <div className="row"><span className="muted" style={{ width: 90 }}>Routes to</span><span>{data.rule_suggestion.roles.join(", ")}</span></div>
                <div className="row"><span className="muted" style={{ width: 90 }}>SLA</span><span>{data.rule_suggestion.sla_minutes} minutes</span></div>
                <p className="muted" style={{ marginTop: 6 }}>
                  Deterministic: same facts, same route. It cannot assign clinical urgency — that is the clinician's decision above.
                </p>
              </div>
            </Panel>

            <Panel title="Patient">
              <dl className="kv">
                <dt>Name</dt><dd>{data.patient.name}</dd>
                <dt>Reference</dt><dd className="mono">{data.patient.external_ref}</dd>
                <dt>Appliance</dt><dd>{data.patient.appliance ?? "—"}</dd>
                <dt>Reported</dt><dd>{fmtDateTime(data.created_at)}</dd>
              </dl>
              <Link className="btn btn-sm" to={`/staff/patients/${data.patient.id}/timeline`} style={{ marginTop: 12 }}>
                <Camera size={14} /> Open full record
              </Link>
            </Panel>

            {data.urgency === "urgent" && (
              <InfoNote tone="warn">
                <span className="row" style={{ gap: 6 }}><ShieldAlert size={14} /> Urgent replies bypass quiet hours and are sent immediately.</span>
              </InfoNote>
            )}

            <Panel title="History" flush>
              {data.events.length === 0 && <div style={{ padding: 16 }}><span className="small muted">No entries.</span></div>}
              {data.events.map((e, i) => (
                <div key={i} style={{ padding: "10px 16px", borderBottom: "1px solid var(--line)" }}>
                  <div className="small">{e.summary}</div>
                  <div className="tiny">{titleCase(e.type)} · {relative(e.at)}</div>
                </div>
              ))}
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}
