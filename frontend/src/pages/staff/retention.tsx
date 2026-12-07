import { useState } from "react";
import { Camera, Check, Clock, RefreshCw, ShieldCheck, Sparkles } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { useAuth } from "../../lib/auth";
import { fmtDate, fmtMoney } from "../../lib/format";
import {
  Badge,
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

type PatientLite = { id: string; first_name?: string; last_name?: string; display_name?: string; external_ref: string };

function label(p: PatientLite) {
  return p.display_name ?? `${p.first_name ?? ""} ${p.last_name ?? ""}`.trim();
}

type Summary = {
  plans_active: number;
  plans_lapsed: number;
  plans_total: number;
  annual_recurring: number;
  checkins_reviewed: number;
  checkins_pending: number;
  checkins_missed: number;
  photos_received: number;
};

type PlanEvent = {
  id: string;
  kind: string;
  due_at: string | null;
  state: string;
  is_overdue: boolean;
  review_note: string | null;
  photo_ids: string[];
};

type Plan = {
  id: string;
  patient_id: string;
  status: string;
  debond_date: string;
  fee_amount: number;
  fee_currency: string;
  next_due: string | null;
  missed_count: number;
  patient: { display_name: string; external_ref: string };
};

type Detail = Plan & { events: PlanEvent[] };

export default function Retention() {
  const toast = useToast();
  const { can } = useAuth();
  const canWrite = can("retention.write");
  const summary = useAsync<Summary>(() => get("/v1/retention/summary"), []);
  const plans = useAsync<Plan[]>(() => get("/v1/retention/plans"), []);
  const patients = useAsync<{ id: string; display_name: string; external_ref: string }[]>(
    () => get("/v1/patients"),
    [],
  );
  const [openId, setOpenId] = useState<string | null>(null);
  const [enrolling, setEnrolling] = useState(false);
  const [busy, setBusy] = useState(false);

  const sweep = async () => {
    setBusy(true);
    try {
      const r = await post<{ overdue: number; raised: number }>("/v1/retention/sweep");
      toast.ok(`${r.overdue} overdue check-in${r.overdue === 1 ? "" : "s"}, ${r.raised} card(s) raised.`);
      void plans.reload();
      void summary.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Sweep failed.");
    } finally {
      setBusy(false);
    }
  };

  const s = summary.data;

  return (
    <>
      <PageHead
        eyebrow="Retainer-for-Life"
        title="The years after debond"
        lede="Every completed case carries a plan: photographs at six and twelve months, a one-tap replacement, and annual fee income. Overdue check-ins become ordinary front-desk cards — nothing new to watch."
        actions={
          <>
            {canWrite && (
              <>
                <Button variant="ghost" icon={<RefreshCw size={14} />} loading={busy} onClick={sweep}>
                  Run overdue sweep
                </Button>
                <Button variant="dark" icon={<Sparkles size={14} />} onClick={() => setEnrolling(true)}>
                  Enrol a case
                </Button>
              </>
            )}
          </>
        }
      />

      {summary.error && <ErrorNote message={summary.error} />}

      {s && (
        <div className="grid grid-4" style={{ marginBottom: 16 }}>
          <Kpi label="Active plans" value={s.plans_active} tone="accent" foot={`${s.plans_total} total enrolled`} />
          <Kpi label="Annual recurring" value={fmtMoney(s.annual_recurring)} foot="fee income from active plans" />
          <Kpi label="Photographs received" value={s.photos_received} foot={`${s.checkins_reviewed} reviewed`} />
          <Kpi
            label="Past deadline"
            value={s.checkins_missed}
            tone={s.checkins_missed > 0 ? "alert" : undefined}
            foot="families contacted via the front desk"
          />
        </div>
      )}

      <Panel title="Plans" right={<Badge tone="teal">{plans.data?.length ?? 0}</Badge>} flush>
        {plans.loading && !plans.data && <Loading lines={4} />}
        {plans.data && plans.data.length === 0 && (
          <Empty title="No plans yet">
            When a case completes, enrol it here. Enrolment also happens automatically the moment a patient record moves
            to retention.
          </Empty>
        )}
        {plans.data && plans.data.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Patient</th>
                <th>Debonded</th>
                <th>Fee</th>
                <th>Next due</th>
                <th>State</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {plans.data.map((p) => (
                <tr key={p.id}>
                  <td>
                    <strong>{p.patient.display_name}</strong>
                    <div className="tiny muted mono">{p.patient.external_ref}</div>
                  </td>
                  <td className="mono small">{p.debond_date}</td>
                  <td className="num">{fmtMoney(p.fee_amount, p.fee_currency)}</td>
                  <td className="small">
                    {p.next_due ? fmtDate(p.next_due) : <span className="muted">—</span>}
                    {p.missed_count > 0 && (
                      <div className="tiny" style={{ color: "var(--danger, #a33)" }}>{p.missed_count} missed</div>
                    )}
                  </td>
                  <td><StateBadge value={p.status} /></td>
                  <td style={{ textAlign: "right" }}>
                    <Button size="sm" onClick={() => setOpenId(p.id)}>Open</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <PlanModal
        planId={openId}
        onClose={() => setOpenId(null)}
        onChanged={() => {
          void plans.reload();
          void summary.reload();
        }}
      />

      <EnrolModal
        open={enrolling}
        patients={patients.data ?? []}
        onClose={() => setEnrolling(false)}
        onDone={() => {
          setEnrolling(false);
          void plans.reload();
          void summary.reload();
          toast.ok("Case enrolled in Retainer-for-Life.");
        }}
      />
    </>
  );
}

function PlanModal({
  planId,
  onClose,
  onChanged,
}: {
  planId: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const toast = useToast();
  const detail = useAsync<Detail | null>(
    () => (planId ? get(`/v1/retention/plans/${planId}`) : Promise.resolve(null)),
    [planId],
  );
  const [reviewing, setReviewing] = useState<PlanEvent | null>(null);
  const [busy, setBusy] = useState(false);

  const replacement = async () => {
    if (!planId) return;
    setBusy(true);
    try {
      await post(`/v1/retention/plans/${planId}/replacement`);
      toast.ok("Replacement ordered — a chair-prep card was raised.");
      void detail.reload();
      onChanged();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not order.");
    } finally {
      setBusy(false);
    }
  };

  const d = detail.data;

  return (
    <Modal
      title={d ? `${d.patient.display_name} — retention plan` : "Retention plan"}
      open={!!planId}
      onClose={onClose}
      wide
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Close</Button>
          <Button variant="dark" icon={<ShieldCheck size={14} />} loading={busy} onClick={replacement}>
            Order replacement retainer
          </Button>
        </>
      }
    >
      {detail.loading && !d && <Loading lines={4} />}
      {d && (
        <div className="stack" style={{ gap: 16 }}>
          <div className="row wrap" style={{ gap: 18 }}>
            <div><div className="tiny muted">Debonded</div><strong className="mono">{d.debond_date}</strong></div>
            <div><div className="tiny muted">Annual fee</div><strong>{fmtMoney(d.fee_amount, d.fee_currency)}</strong></div>
            <div><div className="tiny muted">State</div><StateBadge value={d.status} /></div>
            <div><div className="tiny muted">Reference</div><strong className="mono">{d.patient.external_ref}</strong></div>
          </div>

          <table className="table">
            <thead>
              <tr><th>Event</th><th>Due</th><th>State</th><th>Photos</th><th></th></tr>
            </thead>
            <tbody>
              {d.events.map((e) => (
                <tr key={e.id} className={e.is_overdue ? "overdue" : ""}>
                  <td style={{ textTransform: "capitalize" }}>{e.kind.replace(/_/g, " ")}</td>
                  <td className="mono small">{e.due_at ? fmtDate(e.due_at) : "—"}</td>
                  <td><StateBadge value={e.state} /></td>
                  <td>
                    {e.photo_ids.length > 0 ? (
                      <span className="row" style={{ gap: 4 }}><Camera size={13} /> {e.photo_ids.length}</span>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    {e.kind === "photo_checkin" && e.state !== "reviewed" && (
                      <Button size="sm" onClick={() => setReviewing(e)}>Review</Button>
                    )}
                    {e.state === "reviewed" && e.review_note && (
                      <span className="tiny muted">{e.review_note}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ReviewModal
        event={reviewing}
        onClose={() => setReviewing(null)}
        onDone={() => {
          setReviewing(null);
          void detail.reload();
          onChanged();
          toast.ok("Check-in reviewed.");
        }}
      />
    </Modal>
  );
}

function ReviewModal({
  event,
  onClose,
  onDone,
}: {
  event: PlanEvent | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [outcome, setOutcome] = useState("fit_ok");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!event) return;
    setBusy(true);
    try {
      await post(`/v1/retention/events/${event.id}/review`, { outcome, note });
      onDone();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not save review.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Review retention photographs"
      open={!!event}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="dark" loading={busy} icon={<Check size={14} />} onClick={submit}>
            Save review
          </Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 14 }}>
        <InfoNote>
          A named clinician records the outcome. A fit problem raises a front-desk card; it never sends an automatic
          clinical claim to the family.
        </InfoNote>
        <Field label="Outcome">
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {[
              ["fit_ok", "Retainer fits"],
              ["fit_issue", "Fit problem"],
              ["unreadable", "Photo unreadable"],
            ].map(([id, label]) => (
              <Button
                key={id}
                size="sm"
                variant={outcome === id ? "primary" : "ghost"}
                onClick={() => setOutcome(id)}
              >
                {label}
              </Button>
            ))}
          </div>
        </Field>
        <Field label="Note" hint="Stored in the care record">
          <textarea className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
    </Modal>
  );
}

function EnrolModal({
  open,
  patients,
  onClose,
  onDone,
}: {
  open: boolean;
  patients: PatientLite[];
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [patientId, setPatientId] = useState("");
  const [debond, setDebond] = useState(new Date().toISOString().slice(0, 10));
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!patientId) {
      toast.err("Choose a patient first.");
      return;
    }
    setBusy(true);
    try {
      await post("/v1/retention/enrol", { patient_id: patientId, debond_date: debond });
      onDone();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not enrol.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Enrol in Retainer-for-Life"
      open={open}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="dark" loading={busy} icon={<Clock size={14} />} onClick={submit}>
            Enrol case
          </Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 14 }}>
        <Field label="Patient">
          <select className="input" value={patientId} onChange={(e) => setPatientId(e.target.value)}>
            <option value="">Choose a patient…</option>
            {patients.map((p) => (
              <option key={p.id} value={p.id}>{label(p)} · {p.external_ref}</option>
            ))}
          </select>
        </Field>
        <Field label="Debond date" hint="The anniversary becomes the billing anchor">
          <input className="input" type="date" value={debond} onChange={(e) => setDebond(e.target.value)} />
        </Field>
        <InfoNote>
          Enrolling schedules photographic check-ins at six and twelve months, plus the first annual fee. The patient
          record moves to retention.
        </InfoNote>
      </div>
    </Modal>
  );
}
