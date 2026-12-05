import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CalendarPlus, Plus, Search, Send, ShieldCheck, UserRoundPlus } from "lucide-react";
import { get, patch, post } from "../../lib/api";
import { useAsync, useDebounced } from "../../lib/useAsync";
import { age, fmtDate, fmtDateTime, relative, titleCase } from "../../lib/format";
import {
  Badge,
  Button,
  Empty,
  ErrorNote,
  Field,
  InfoNote,
  Loading,
  Modal,
  PageHead,
  Panel,
  StateBadge,
  Tabs,
  useToast,
} from "../../components/ui";
import type { CareEvent, Card, PatientBrief } from "../../lib/types";

export function Patients() {
  const [q, setQ] = useState("");
  const search = useDebounced(q, 250);
  const { data, loading, error } = useAsync<PatientBrief[]>(
    () => get(`/v1/patients${search ? `?q=${encodeURIComponent(search)}` : ""}`),
    [search],
  );

  return (
    <>
      <PageHead
        eyebrow="Care circle"
        title="Patients"
        lede="Every patient in this practice. Front desk sees the operational fields; clinical detail stays with the clinical roles."
        actions={
          <div className="search" style={{ width: 260 }}>
            <Search size={15} />
            <input className="input" placeholder="Search name or PMS reference" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        }
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}
      {data && (
        <Panel flush>
          <table className="table">
            <thead>
              <tr><th>Patient</th><th>PMS ref</th><th>Appliance</th><th>Status</th><th>Next visit</th><th /></tr>
            </thead>
            <tbody>
              {data.map((p) => (
                <tr key={p.id}>
                  <td>
                    <div className="strong">{p.display_name}</div>
                    <div className="tiny">
                      {p.date_of_birth ? `${age(p.date_of_birth)} · born ${fmtDate(p.date_of_birth)}` : "age withheld for this role"}
                    </div>
                  </td>
                  <td className="mono small">{p.external_ref}</td>
                  <td className="small">{p.appliance ?? "—"}</td>
                  <td><StateBadge value={p.status} /></td>
                  <td className="small">{p.next_visit_at ? fmtDate(p.next_visit_at) : "—"}</td>
                  <td style={{ textAlign: "right" }}>
                    <Link className="btn btn-sm" to={`/staff/patients/${p.id}/timeline`}>Open record</Link>
                  </td>
                </tr>
              ))}
              {data.length === 0 && <tr><td colSpan={6}><span className="small muted">No matching patients.</span></td></tr>}
            </tbody>
          </table>
        </Panel>
      )}
    </>
  );
}

type PatientDetail = PatientBrief & {
  guardians: { id: string; name: string; email: string; relationship: string; scope: string; status: string }[];
  open_cards: number;
  last_event_at: string | null;
};

type TimelineResp = { events: CareEvent[]; projection: string; note: string | null };

export function PatientRecord() {
  const { patientId = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const patient = useAsync<PatientDetail>(() => get(`/v1/patients/${patientId}`), [patientId]);
  const timeline = useAsync<TimelineResp>(() => get(`/v1/patients/${patientId}/timeline`), [patientId]);
  const cards = useAsync<{ cards: Card[] }>(() => get(`/v1/cards?scope=all&patient_id=${patientId}`), [patientId]);
  const [tab, setTab] = useState<"timeline" | "loops" | "tasks" | "access">("timeline");

  const [taskOpen, setTaskOpen] = useState(false);
  const [task, setTask] = useState({ title: "", detail: "" });
  const [correct, setCorrect] = useState<CareEvent | null>(null);
  const [reason, setReason] = useState("");
  const [summary, setSummary] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [invite, setInvite] = useState({ email: "", relationship: "parent" });
  const [inviteLink, setInviteLink] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const p = patient.data;

  const addTask = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await post(`/v1/patients/${patientId}/tasks`, task);
      toast.ok("Task added.");
      setTaskOpen(false);
      setTask({ title: "", detail: "" });
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not add the task.");
    } finally {
      setBusy(false);
    }
  };

  const submitCorrection = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!correct) return;
    setBusy(true);
    try {
      await post(`/v1/patients/${patientId}/events/correct`, {
        event_id: correct.id,
        reason,
        summary,
      });
      toast.ok("Correction appended. The original entry is preserved.");
      setCorrect(null);
      setReason("");
      setSummary("");
      void timeline.reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Correction failed.");
    } finally {
      setBusy(false);
    }
  };

  const sendInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await post<{ activation_path: string }>("/v1/admin/family-invitations", {
        patient_id: patientId,
        email: invite.email,
        relationship: invite.relationship,
      });
      setInviteLink(res.activation_path);
      toast.ok("Guardian invitation created.");
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Invitation failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow={p ? `${p.external_ref ?? "no PMS ref"} · ${p.status}` : "Patient record"}
        title={p?.display_name ?? "Patient"}
        lede={p ? `${p.appliance ?? "treatment"}${p.treatment_start ? ` · started ${fmtDate(p.treatment_start)}` : ""}${p.expected_finish ? ` · expected finish ${fmtDate(p.expected_finish)}` : ""}` : ""}
        actions={
          <>
            <Button icon={<CalendarPlus size={15} />} onClick={() => navigate("/staff/booking")}>Book visit</Button>
            <Button variant="primary" icon={<Plus size={15} />} onClick={() => setTaskOpen(true)}>Add task</Button>
          </>
        }
      />

      {(patient.error || timeline.error) && <ErrorNote message={patient.error ?? timeline.error ?? ""} />}
      {patient.loading && <Loading lines={3} />}

      {p && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel flush>
              <div style={{ padding: "4px 10px" }}>
                <Tabs
                  tabs={[
                    { id: "timeline", label: "Timeline", count: timeline.data?.events.length },
                    { id: "loops", label: "Loops", count: cards.data?.cards.length },
                    { id: "tasks", label: "Care plan" },
                    { id: "access", label: "Access" },
                  ]}
                  value={tab}
                  onChange={setTab}
                />
              </div>

              {tab === "timeline" && (
                <div style={{ padding: "16px 18px" }}>
                  {timeline.data?.note && <InfoNote tone="warn">{timeline.data.note}</InfoNote>}
                  <div className="timeline" style={{ marginTop: timeline.data?.note ? 12 : 0 }}>
                    {timeline.data?.events.map((e) => (
                      <div className="timeline-item" key={e.id}>
                        <div className="timeline-when">{fmtDate(e.recorded_at)}<br />{new Date(e.recorded_at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}</div>
                        <div className="timeline-rail">
                          <span className={`timeline-dot ${e.type === "triage_decision" ? "clay" : e.type === "correction" ? "gold" : ""}`} />
                        </div>
                        <div className="timeline-body">
                          <div className="t">{e.summary}</div>
                          <div className="m">
                            {titleCase(e.type)} · {e.actor ?? "system"} · seq {e.sequence}
                            {e.visibility !== "both" && ` · ${e.visibility} only`}
                            {e.superseded && " · superseded"}
                            {e.correction_of && " · correction"}
                          </div>
                          <button
                            className="btn btn-ghost btn-sm"
                            style={{ marginTop: 4, paddingLeft: 0 }}
                            onClick={() => {
                              setCorrect(e);
                              setSummary(`Correction: ${e.summary}`);
                            }}
                          >
                            Add correction
                          </button>
                        </div>
                      </div>
                    ))}
                    {timeline.data?.events.length === 0 && <Empty title="No entries yet" />}
                  </div>
                </div>
              )}

              {tab === "loops" && (
                <div>
                  {cards.data?.cards.length === 0 && <div style={{ padding: 18 }}><Empty title="No loops for this patient" /></div>}
                  {cards.data?.cards.map((c) => (
                    <div key={c.id} style={{ padding: "12px 18px", borderBottom: "1px solid var(--line)" }}>
                      <div className="row">
                        <span className="strong small">{c.title}</span>
                        <span className="spacer" />
                        <StateBadge value={c.state} />
                      </div>
                      <div className="tiny" style={{ marginTop: 3 }}>
                        {titleCase(c.card_type)} · {c.owner_role?.replace(/_/g, " ")} · {c.due_at ? `due ${relative(c.due_at)}` : "no deadline"}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {tab === "tasks" && <CarePlan patientId={patientId} />}

              {tab === "access" && (
                <div style={{ padding: 18 }} className="stack">
                  <div className="row">
                    <span className="small muted">Guardians with a verified relationship</span>
                    <Button size="sm" variant="ghost" style={{ marginLeft: "auto" }} icon={<UserRoundPlus size={14} />} onClick={() => setInviteOpen(true)}>
                      Invite guardian
                    </Button>
                  </div>
                  {p.guardians.length === 0 && <span className="small muted">No guardian account linked yet.</span>}
                  {p.guardians.map((g) => (
                    <div key={g.id} className="row" style={{ justifyContent: "space-between" }}>
                      <div>
                        <div className="strong small">{g.name}</div>
                        <div className="tiny">{g.email} · {g.relationship}</div>
                      </div>
                      <StateBadge value={g.status} />
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Snapshot">
              <dl className="kv">
                <dt>Date of birth</dt><dd>{p.date_of_birth ? fmtDate(p.date_of_birth) : "—"}</dd>
                <dt>Phone</dt><dd>{p.phone ?? "—"}</dd>
                <dt>Email</dt><dd className="small">{p.email ?? "—"}</dd>
                <dt>Next visit</dt><dd>{p.next_visit_at ? fmtDateTime(p.next_visit_at) : "not booked"}</dd>
                <dt>Open loops</dt><dd className="mono">{p.open_cards}</dd>
                <dt>Last entry</dt><dd>{p.last_event_at ? relative(p.last_event_at) : "—"}</dd>
              </dl>
              {p.risk_note && <div className="note warn" style={{ marginTop: 12 }}>{p.risk_note}</div>}
            </Panel>

            <Panel title="Ledger integrity">
              <div className="stack small">
                <div className="row"><ShieldCheck size={14} /> Append-only with hash chaining</div>
                <p className="muted">Corrections are appended as linked entries; nothing is silently rewritten. Exports carry a checksum of the full sequence.</p>
              </div>
            </Panel>
          </div>
        </div>
      )}

      <Modal
        title="Add a care task"
        open={taskOpen}
        onClose={() => setTaskOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setTaskOpen(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={(e) => void addTask(e as unknown as React.FormEvent)}>Add task</Button>
          </>
        }
      >
        <form onSubmit={addTask} className="stack">
          <Field label="Task">
            <input className="input" value={task.title} onChange={(e) => setTask({ ...task, title: e.target.value })} placeholder="Wear elastics 20 hours a day" required />
          </Field>
          <Field label="Detail">
            <textarea className="textarea" value={task.detail} onChange={(e) => setTask({ ...task, detail: e.target.value })} placeholder="Instructions for the family" />
          </Field>
        </form>
      </Modal>

      <Modal
        title="Append a correction"
        open={Boolean(correct)}
        onClose={() => setCorrect(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setCorrect(null)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={(e) => void submitCorrection(e as unknown as React.FormEvent)}>Append correction</Button>
          </>
        }
      >
        <div className="stack">
          <InfoNote tone="warn">The original entry stays in the record and is marked as superseded. This cannot be undone.</InfoNote>
          <Field label="Why is this being corrected?">
            <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Charting error — wrong tooth recorded" required minLength={4} />
          </Field>
          <Field label="Corrected statement">
            <textarea className="textarea" value={summary} onChange={(e) => setSummary(e.target.value)} required minLength={4} />
          </Field>
        </div>
      </Modal>

      <Modal
        title="Invite a guardian"
        open={inviteOpen}
        onClose={() => {
          setInviteOpen(false);
          setInviteLink(null);
        }}
        footer={
          <>
            <Button variant="ghost" onClick={() => { setInviteOpen(false); setInviteLink(null); }}>Close</Button>
            {!inviteLink && <Button variant="primary" loading={busy} onClick={(e) => void sendInvite(e as unknown as React.FormEvent)}>Create invitation</Button>}
          </>
        }
      >
        {inviteLink ? (
          <div className="stack">
            <InfoNote>Share this single-use activation link with the guardian. It expires in 14 days.</InfoNote>
            <input className="input mono" readOnly value={`${window.location.origin}${inviteLink}`} onFocus={(e) => e.currentTarget.select()} />
          </div>
        ) : (
          <form onSubmit={sendInvite} className="stack">
            <Field label="Guardian email">
              <input className="input" type="email" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} required />
            </Field>
            <Field label="Relationship">
              <select className="select" value={invite.relationship} onChange={(e) => setInvite({ ...invite, relationship: e.target.value })}>
                <option value="parent">Parent</option>
                <option value="guardian">Legal guardian</option>
                <option value="self">Patient (adult)</option>
              </select>
            </Field>
          </form>
        )}
      </Modal>
    </>
  );
}

function CarePlan({ patientId }: { patientId: string }) {
  const today = useAsync<{ tasks: { id: string; title: string; detail: string; due_at: string | null; state: string }[] }>(
    () => get(`/v1/patients/${patientId}/today`),
    [patientId],
  );
  return (
    <div style={{ padding: 18 }} className="stack">
      {today.data?.tasks.length === 0 && <Empty title="No open tasks">Add a task to give the family something concrete to do.</Empty>}
      {today.data?.tasks.map((t) => (
        <div key={t.id} className="row" style={{ justifyContent: "space-between", borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
          <div>
            <div className="strong small">{t.title}</div>
            <div className="tiny">{t.detail || "—"}{t.due_at ? ` · due ${relative(t.due_at)}` : ""}</div>
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={async () => {
              await patch(`/v1/patients/${patientId}/tasks/${t.id}`, { state: "done" });
              void today.reload();
            }}
          >
            Mark done
          </Button>
        </div>
      ))}
    </div>
  );
}
