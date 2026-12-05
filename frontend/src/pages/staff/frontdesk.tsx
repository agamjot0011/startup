import { useState } from "react";
import { CalendarCheck, PhoneCall, Plus } from "lucide-react";
import { get, patch, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDateTime, relative, titleCase } from "../../lib/format";
import {
  Badge,
  Button,
  Empty,
  ErrorNote,
  Field,
  Loading,
  Modal,
  PageHead,
  Panel,
  StateBadge,
  useToast,
} from "../../components/ui";
import type { PatientBrief } from "../../lib/types";

type Booking = {
  id: string;
  patient_id: string;
  patient: string;
  external_ref: string | null;
  phone: string | null;
  reason: string;
  requested_for: string | null;
  priority: string;
  state: string;
  appointment_id: string | null;
  assigned_to: string | null;
  created_at: string;
  waiting_hours: number;
};

export function Booking() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<Booking[]>(() => get("/v1/bookings"), []);
  const patients = useAsync<PatientBrief[]>(() => get("/v1/patients"), []);
  const [target, setTarget] = useState<Booking | null>(null);
  const [slot, setSlot] = useState({ starts_at: "", chair: "Chair 1", kind: "adjustment", minutes: 30 });
  const [busy, setBusy] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [draft, setDraft] = useState({ patient_id: "", reason: "", priority: "routine" });

  const schedule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target) return;
    setBusy(true);
    try {
      await post(`/v1/bookings/${target.id}/schedule`, {
        starts_at: new Date(slot.starts_at).toISOString(),
        chair: slot.chair,
        kind: slot.kind,
        minutes: Number(slot.minutes),
      });
      toast.ok("Visit booked.");
      setTarget(null);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not book that slot.");
    } finally {
      setBusy(false);
    }
  };

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await post("/v1/bookings", draft);
      toast.ok("Added to the booking queue.");
      setCreateOpen(false);
      setDraft({ patient_id: "", reason: "", priority: "routine" });
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not add the booking request.");
    } finally {
      setBusy(false);
    }
  };

  const queued = (data ?? []).filter((b) => b.state === "queued");
  const scheduled = (data ?? []).filter((b) => b.state !== "queued");

  return (
    <>
      <PageHead
        eyebrow="Front desk"
        title="Booking queue"
        lede="Requests wait in one queue with an explicit priority and an owner. Scheduling checks the chair for conflicts before it commits."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreateOpen(true)}>Add request</Button>}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="stack" style={{ gap: 16 }}>
          <Panel title={`Waiting (${queued.length})`} flush>
            {queued.length === 0 && <div style={{ padding: 18 }}><Empty title="Queue clear">Every request has a slot.</Empty></div>}
            {queued.map((b) => (
              <div key={b.id} style={{ padding: "13px 18px", borderBottom: "1px solid var(--line)" }}>
                <div className="row" style={{ gap: 10 }}>
                  <div>
                    <div className="strong">{b.patient}</div>
                    <div className="tiny">{b.external_ref} · {b.phone ?? "no phone"} · requested {relative(b.created_at)}</div>
                  </div>
                  <span className="spacer" />
                  <StateBadge value={b.priority} />
                  <span className="tiny mono">{b.waiting_hours}h</span>
                  <Button size="sm" variant="primary" icon={<CalendarCheck size={14} />} onClick={() => setTarget(b)}>
                    Schedule
                  </Button>
                </div>
                <div className="small muted" style={{ marginTop: 5 }}>{b.reason}</div>
              </div>
            ))}
          </Panel>

          <Panel title="Recently scheduled" flush>
            {scheduled.length === 0 && <div style={{ padding: 18 }}><span className="small muted">Nothing scheduled yet.</span></div>}
            {scheduled.slice(0, 12).map((b) => (
              <div key={b.id} style={{ padding: "11px 18px", borderBottom: "1px solid var(--line)" }} className="row">
                <div>
                  <div className="small strong">{b.patient}</div>
                  <div className="tiny">{b.reason}</div>
                </div>
                <span className="spacer" />
                <StateBadge value={b.state} />
              </div>
            ))}
          </Panel>
        </div>
      )}

      <Modal
        title={target ? `Schedule · ${target.patient}` : "Schedule"}
        open={Boolean(target)}
        onClose={() => setTarget(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setTarget(null)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={(e) => void schedule(e as unknown as React.FormEvent)}>Book visit</Button>
          </>
        }
      >
        <form onSubmit={schedule} className="stack">
          <Field label="Start time">
            <input className="input" type="datetime-local" value={slot.starts_at} onChange={(e) => setSlot({ ...slot, starts_at: e.target.value })} required />
          </Field>
          <div className="grid grid-2" style={{ gap: 12 }}>
            <Field label="Chair">
              <select className="select" value={slot.chair} onChange={(e) => setSlot({ ...slot, chair: e.target.value })}>
                {["Chair 1", "Chair 2", "Chair 3", "Chair 4", "Chair 5", "Chair 6"].map((c) => <option key={c}>{c}</option>)}
              </select>
            </Field>
            <Field label="Minutes">
              <input className="input" type="number" min={10} max={120} value={slot.minutes} onChange={(e) => setSlot({ ...slot, minutes: Number(e.target.value) })} />
            </Field>
          </div>
          <Field label="Visit type">
            <select className="select" value={slot.kind} onChange={(e) => setSlot({ ...slot, kind: e.target.value })}>
              {["adjustment", "wire_change", "bonding", "records", "retainer_check", "repair"].map((k) => (
                <option key={k} value={k}>{titleCase(k)}</option>
              ))}
            </select>
          </Field>
        </form>
      </Modal>

      <Modal
        title="Add a booking request"
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={(e) => void create(e as unknown as React.FormEvent)}>Add to queue</Button>
          </>
        }
      >
        <form onSubmit={create} className="stack">
          <Field label="Patient">
            <select className="select" value={draft.patient_id} onChange={(e) => setDraft({ ...draft, patient_id: e.target.value })} required>
              <option value="">Choose a patient…</option>
              {patients.data?.map((p) => (
                <option key={p.id} value={p.id}>{p.display_name} · {p.external_ref}</option>
              ))}
            </select>
          </Field>
          <Field label="Reason">
            <input className="input" value={draft.reason} onChange={(e) => setDraft({ ...draft, reason: e.target.value })} required minLength={4} />
          </Field>
          <Field label="Priority">
            <select className="select" value={draft.priority} onChange={(e) => setDraft({ ...draft, priority: e.target.value })}>
              <option value="routine">Routine</option>
              <option value="soon">Soon</option>
              <option value="urgent">Urgent</option>
            </select>
          </Field>
        </form>
      </Modal>
    </>
  );
}

type Promise = {
  id: string;
  patient_id: string;
  patient: string;
  text: string;
  owner: string | null;
  due_at: string;
  state: string;
  result: string | null;
  is_overdue: boolean;
};

export function Promises() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<Promise[]>(() => get("/v1/promises"), []);
  const patients = useAsync<PatientBrief[]>(() => get("/v1/patients"), []);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState({ patient_id: "", text: "", due_hours: 24 });
  const [busy, setBusy] = useState(false);

  const update = async (p: Promise, state: string) => {
    try {
      await patch(`/v1/promises/${p.id}`, { state, result: state === "kept" ? "Kept as promised" : `Marked ${state}` });
      toast.ok(`Promise marked ${state}.`);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not update the promise.");
    }
  };

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await post("/v1/promises", {
        patient_id: draft.patient_id,
        text: draft.text,
        due_at: new Date(Date.now() + draft.due_hours * 3600 * 1000).toISOString(),
      });
      toast.ok("Promise recorded.");
      setOpen(false);
      setDraft({ patient_id: "", text: "", due_hours: 24 });
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not record the promise.");
    } finally {
      setBusy(false);
    }
  };

  const overdue = (data ?? []).filter((p) => p.is_overdue && p.state !== "kept");

  return (
    <>
      <PageHead
        eyebrow="Front desk"
        title="Promises"
        lede="What we said we would do, for whom, by when. A missed promise becomes a loop rather than quietly disappearing."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setOpen(true)}>Record promise</Button>}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <>
          {overdue.length > 0 && (
            <div className="note danger" style={{ marginBottom: 14 }}>
              {overdue.length} promise{overdue.length > 1 ? "s" : ""} past the agreed deadline — the family is still waiting.
            </div>
          )}
          <Panel flush>
            <table className="table">
              <thead><tr><th>Promise</th><th>Patient</th><th>Owner</th><th>Due</th><th>State</th><th /></tr></thead>
              <tbody>
                {data.map((p) => (
                  <tr key={p.id} className={p.is_overdue && p.state !== "kept" ? "overdue" : ""}>
                    <td>
                      <div className="strong">{p.text}</div>
                      {p.result && <div className="tiny">{p.result}</div>}
                    </td>
                    <td className="small">{p.patient}</td>
                    <td className="small">{p.owner ?? "—"}</td>
                    <td className="small">{fmtDateTime(p.due_at)}<div className="tiny">{relative(p.due_at)}</div></td>
                    <td><StateBadge value={p.state} /></td>
                    <td>
                      <div className="row" style={{ gap: 4, justifyContent: "flex-end" }}>
                        {p.state !== "kept" && (
                          <>
                            <Button size="sm" variant="ghost" onClick={() => void update(p, "kept")}>Kept</Button>
                            <Button size="sm" variant="ghost" onClick={() => void update(p, "missed")}>Missed</Button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {data.length === 0 && <tr><td colSpan={6}><span className="small muted">No promises recorded.</span></td></tr>}
              </tbody>
            </table>
          </Panel>
        </>
      )}

      <Modal
        title="Record a promise"
        open={open}
        onClose={() => setOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={(e) => void create(e as unknown as React.FormEvent)}>Record</Button>
          </>
        }
      >
        <form onSubmit={create} className="stack">
          <Field label="Patient">
            <select className="select" value={draft.patient_id} onChange={(e) => setDraft({ ...draft, patient_id: e.target.value })} required>
              <option value="">Choose a patient…</option>
              {patients.data?.map((p) => <option key={p.id} value={p.id}>{p.display_name}</option>)}
            </select>
          </Field>
          <Field label="What did we promise?">
            <input className="input" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} required minLength={4} />
          </Field>
          <Field label="Due in (hours)">
            <input className="input" type="number" min={1} max={720} value={draft.due_hours} onChange={(e) => setDraft({ ...draft, due_hours: Number(e.target.value) })} />
          </Field>
        </form>
      </Modal>
    </>
  );
}
