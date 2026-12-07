import { useState } from "react";
import { FileSignature, PenLine, Send, Stethoscope, UserPlus } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { useAuth } from "../../lib/auth";
import { fmtDate, fmtDateTime } from "../../lib/format";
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
  useToast,
} from "../../components/ui";

type Dentist = {
  id: string;
  full_name: string;
  practice_name: string | null;
  email: string | null;
  consent_to_share: boolean;
  active: boolean;
};

type ReportRow = {
  id: string;
  patient: string;
  dentist: string;
  milestone: string;
  state: string;
  signed_at: string | null;
  sent_at: string | null;
  created_at: string;
};

type ReportDetail = ReportRow & {
  body: {
    narrative: string;
    highlights: { type: string; summary: string; at: string }[];
    patient: { display_name: string; external_ref: string; appliance: string | null };
  };
  body_hash: string | null;
  dentist: { full_name: string; email: string | null; consent_to_share: boolean } | null;
};

export default function Referrals() {
  const toast = useToast();
  const dentists = useAsync<Dentist[]>(() => get("/v1/admin/referring-dentists"), []);
  const reports = useAsync<ReportRow[]>(() => get("/v1/referral-reports"), []);
  const patients = useAsync<{ id: string; first_name?: string; last_name?: string; display_name?: string; external_ref: string }[]>(
    () => get("/v1/patients"),
    [],
  );
  const [adding, setAdding] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);

  return (
    <>
      <PageHead
        eyebrow="Referring dentists"
        title="Close the loop the dentist never hears"
        lede="At each milestone the referring dentist receives a one-page summary of what was done. Nothing leaves the practice without the orthodontist's signature, and every send is recorded."
        actions={
          <>
            <Button variant="ghost" icon={<UserPlus size={14} />} onClick={() => setAdding(true)}>
              Add dentist
            </Button>
            <Button variant="dark" icon={<FileSignature size={14} />} onClick={() => setDrafting(true)}>
              Draft a report
            </Button>
          </>
        }
      />

      {reports.error && <ErrorNote message={reports.error} />}

      <div className="grid grid-2" style={{ marginBottom: 16 }}>
        <Panel title="Referring dentists" right={<Badge tone="teal">{dentists.data?.length ?? 0}</Badge>} flush>
          {dentists.loading && !dentists.data && <Loading lines={3} />}
          {dentists.data && dentists.data.length === 0 && (
            <Empty title="No dentists on file">Add the practices that refer to you so reports have somewhere to go.</Empty>
          )}
          {dentists.data && dentists.data.length > 0 && (
            <table className="table">
              <thead>
                <tr><th>Dentist</th><th>Practice</th><th>Contact</th><th>Consent</th></tr>
              </thead>
              <tbody>
                {dentists.data.map((d) => (
                  <tr key={d.id}>
                    <td><strong>{d.full_name}</strong></td>
                    <td className="small">{d.practice_name ?? "—"}</td>
                    <td className="small mono">{d.email ?? "—"}</td>
                    <td><Badge tone={d.consent_to_share ? "teal" : "danger"}>{d.consent_to_share ? "yes" : "no"}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <Panel title="The sign-off rule">
          <div className="stack" style={{ gap: 10 }}>
            <InfoNote>
              <Stethoscope size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
              A clinical summary about a named minor cannot leave the practice unsigned. The database enforces this with
              a check constraint, so a bug in the interface cannot bypass it.
            </InfoNote>
            <ul className="small muted" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
              <li>Draft → Signed → Sent. No shortcuts.</li>
              <li>The body is hashed at draft; if it changes, signing is refused.</li>
              <li>A dentist without consent is never emailed.</li>
              <li>Every send names the signer in the audit trail.</li>
            </ul>
          </div>
        </Panel>
      </div>

      <Panel title="Reports" right={<Badge tone="gold">{reports.data?.length ?? 0}</Badge>} flush>
        {reports.data && reports.data.length === 0 && (
          <Empty title="No reports drafted">Draft one at a milestone, sign it, then send.</Empty>
        )}
        {reports.data && reports.data.length > 0 && (
          <table className="table">
            <thead>
              <tr><th>Patient</th><th>Dentist</th><th>Milestone</th><th>State</th><th>Signed</th><th>Sent</th><th></th></tr>
            </thead>
            <tbody>
              {reports.data.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.patient}</strong></td>
                  <td className="small">{r.dentist}</td>
                  <td style={{ textTransform: "capitalize" }}>{r.milestone}</td>
                  <td><StateBadge value={r.state} /></td>
                  <td className="muted small">{r.signed_at ? fmtDate(r.signed_at) : "—"}</td>
                  <td className="muted small">{r.sent_at ? fmtDateTime(r.sent_at) : "—"}</td>
                  <td style={{ textAlign: "right" }}>
                    <Button size="sm" onClick={() => setOpenId(r.id)}>Open</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <AddDentistModal
        open={adding}
        onClose={() => setAdding(false)}
        onDone={() => {
          setAdding(false);
          void dentists.reload();
        }}
      />
      <DraftModal
        open={drafting}
        dentists={dentists.data ?? []}
        patients={patients.data ?? []}
        onClose={() => setDrafting(false)}
        onDone={() => {
          setDrafting(false);
          void reports.reload();
        }}
      />
      <ReportModal
        reportId={openId}
        onClose={() => setOpenId(null)}
        onChanged={() => void reports.reload()}
      />
    </>
  );
}

function AddDentistModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({ full_name: "", practice_name: "", email: "", phone: "" });
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!form.full_name.trim()) {
      toast.err("A name is required.");
      return;
    }
    setBusy(true);
    try {
      await post("/v1/admin/referring-dentists", form);
      toast.ok("Dentist added.");
      onDone();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not add.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Add a referring dentist"
      open={open}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="dark" loading={busy} icon={<UserPlus size={14} />} onClick={submit}>Add</Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 12 }}>
        <Field label="Full name">
          <input className="input" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
        </Field>
        <Field label="Practice">
          <input className="input" value={form.practice_name} onChange={(e) => setForm({ ...form, practice_name: e.target.value })} />
        </Field>
        <div className="grid grid-2">
          <Field label="Email">
            <input className="input" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </Field>
          <Field label="Phone">
            <input className="input" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          </Field>
        </div>
      </div>
    </Modal>
  );
}

function DraftModal({
  open,
  dentists,
  patients,
  onClose,
  onDone,
}: {
  open: boolean;
  dentists: Dentist[];
  patients: { id: string; first_name?: string; last_name?: string; display_name?: string; external_ref: string }[];
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [patientId, setPatientId] = useState("");
  const [dentistId, setDentistId] = useState("");
  const [milestone, setMilestone] = useState("mid");
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!patientId || !dentistId) {
      toast.err("Choose a patient and a dentist.");
      return;
    }
    setBusy(true);
    try {
      await post(`/v1/patients/${patientId}/referral-report`, { dentist_id: dentistId, milestone });
      toast.ok("Draft created — sign it before it can be sent.");
      onDone();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not draft.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Draft a progress report"
      open={open}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="dark" loading={busy} icon={<PenLine size={14} />} onClick={submit}>Draft</Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 12 }}>
        <Field label="Patient">
          <select className="input" value={patientId} onChange={(e) => setPatientId(e.target.value)}>
            <option value="">Choose…</option>
            {patients.map((p) => (
              <option key={p.id} value={p.id}>
                {p.display_name ?? `${p.first_name ?? ""} ${p.last_name ?? ""}`.trim()} · {p.external_ref}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Referring dentist">
          <select className="input" value={dentistId} onChange={(e) => setDentistId(e.target.value)}>
            <option value="">Choose…</option>
            {dentists.map((d) => (
              <option key={d.id} value={d.id}>{d.full_name}</option>
            ))}
          </select>
        </Field>
        <Field label="Milestone">
          <select className="input" value={milestone} onChange={(e) => setMilestone(e.target.value)}>
            <option value="start">Treatment start</option>
            <option value="mid">Mid-treatment</option>
            <option value="debond">Debond</option>
            <option value="annual">Annual review</option>
          </select>
        </Field>
      </div>
    </Modal>
  );
}

function ReportModal({
  reportId,
  onClose,
  onChanged,
}: {
  reportId: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const toast = useToast();
  const { can } = useAuth();
  const canSign = can("clinical.sign");
  const detail = useAsync<ReportDetail | null>(
    () => (reportId ? get(`/v1/referral-reports/${reportId}`) : Promise.resolve(null)),
    [reportId],
  );
  const [busy, setBusy] = useState(false);

  const act = async (action: "sign" | "send") => {
    if (!reportId) return;
    setBusy(true);
    try {
      await post(`/v1/referral-reports/${reportId}/${action}`);
      toast.ok(action === "sign" ? "Report signed." : "Report sent to the dentist.");
      void detail.reload();
      onChanged();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not complete.");
    } finally {
      setBusy(false);
    }
  };

  const d = detail.data;

  return (
    <Modal
      title="Progress report"
      open={!!reportId}
      onClose={onClose}
      wide
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Close</Button>
          {d && d.state === "draft" && canSign && (
            <Button variant="primary" loading={busy} icon={<PenLine size={14} />} onClick={() => act("sign")}>
              Sign as clinician
            </Button>
          )}
          {d && d.state === "draft" && !canSign && (
            <span className="muted small" style={{ marginRight: 8 }}>
              Waiting for a clinician's signature
            </span>
          )}
          {d && d.state === "signed" && (
            <Button variant="dark" loading={busy} icon={<Send size={14} />} onClick={() => act("send")}>
              Send to dentist
            </Button>
          )}
        </>
      }
    >
      {detail.loading && !d && <Loading lines={4} />}
      {d && (
        <div className="stack" style={{ gap: 14 }}>
          <div className="row wrap" style={{ gap: 16 }}>
            <div><div className="tiny muted">Patient</div><strong>{d.body.patient.display_name}</strong></div>
            <div><div className="tiny muted">Dentist</div><strong>{d.dentist?.full_name ?? "—"}</strong></div>
            <div><div className="tiny muted">Milestone</div><strong style={{ textTransform: "capitalize" }}>{d.milestone}</strong></div>
            <div><div className="tiny muted">State</div><StateBadge value={d.state} /></div>
          </div>

          <div className="card" style={{ padding: 16, background: "#fbf9f4" }}>
            <p style={{ marginTop: 0 }}>{d.body.narrative}</p>
            <div className="stack" style={{ gap: 6 }}>
              {d.body.highlights.slice(0, 8).map((h, i) => (
                <div key={i} className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                  <span className="tiny mono muted" style={{ minWidth: 96 }}>{fmtDate(h.at)}</span>
                  <span className="small">{h.summary}</span>
                </div>
              ))}
            </div>
          </div>

          {d.body_hash && (
            <div className="tiny mono muted" style={{ wordBreak: "break-all" }}>
              body hash {d.body_hash}
            </div>
          )}

          {d.state === "draft" && (
            <InfoNote tone="warn">
              This report has no signature. It cannot be sent until a clinician signs it.
            </InfoNote>
          )}
        </div>
      )}
    </Modal>
  );
}
