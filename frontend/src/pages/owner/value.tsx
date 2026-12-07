import { useState } from "react";
import { Banknote, CheckCircle2, Clock, Download, Info, Percent, Printer, TrendingUp } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { useAuth } from "../../lib/auth";
import { fmtMoney, fmtDateTime } from "../../lib/format";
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
  useToast,
} from "../../components/ui";

type LineItem = {
  key: string;
  label: string;
  count: number;
  minutes_each: number;
  minutes: number;
  event_ids: string[];
  exposure?: boolean;
};

type Report = {
  period_start: string;
  period_end: string;
  chair_minutes_recovered: number;
  chair_minutes_lost: number;
  value_recovered: number;
  value_at_risk: number;
  chair_cost_of_lost: number;
  line_items: LineItem[];
  currency: string;
  state: string;
  sentence: string;
  definition_version: string;
};

type Economics = {
  id: string;
  effective_from: string;
  chair_minute_cost: number;
  chair_minute_value: number;
  no_show_minutes: number;
  emergency_minutes: number;
  refinement_minutes: number;
  currency: string;
};

type Saved = Report & { generated_at: string };

function monthStart() {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10);
}
function today() {
  return new Date().toISOString().slice(0, 10);
}

export default function OwnerValue() {
  const toast = useToast();
  const { can } = useAuth();
  const canWrite = can("owner.value.write");
  const [start, setStart] = useState(monthStart());
  const [end, setEnd] = useState(today());
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [open, setOpen] = useState<LineItem | null>(null);

  const report = useAsync<Report>(
    () => get(`/v1/owner/value-report?start=${start}&end=${end}`),
    [start, end],
  );
  const economics = useAsync<Economics>(() => get("/v1/owner/economics"), []);
  const history = useAsync<Saved[]>(() => get("/v1/owner/value-report/history"), []);

  const finalise = async () => {
    setBusy(true);
    try {
      await post("/v1/owner/value-report/finalise", { start, end });
      toast.ok("Period finalised — the snapshot is now fixed.");
      void history.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not finalise.");
    } finally {
      setBusy(false);
    }
  };

  const data = report.data;
  const hours = data ? (data.chair_minutes_recovered / 60).toFixed(1) : "0.0";

  return (
    <>
      <PageHead
        eyebrow="Owner reporting"
        title="What the care system recovered"
        lede="Every closed loop, prevented no-show and on-time review, converted into chair minutes and money using the practice's own assumptions. Nothing here is modelled — each figure expands to the events behind it."
        actions={
          <>
            <div className="row" style={{ gap: 8 }}>
              <input className="input" type="date" value={start} onChange={(e) => setStart(e.target.value)} style={{ width: 150 }} aria-label="Period start" />
              <span className="muted small">to</span>
              <input className="input" type="date" value={end} onChange={(e) => setEnd(e.target.value)} style={{ width: 150 }} aria-label="Period end" />
            </div>
            <Button variant="ghost" icon={<Printer size={14} />} onClick={() => window.print()}>
              Print
            </Button>
            {canWrite && (
              <Button variant="dark" icon={<CheckCircle2 size={14} />} loading={busy} onClick={finalise}>
                Finalise period
              </Button>
            )}
          </>
        }
      />

      {!canWrite && (
        <div style={{ marginBottom: 14 }}>
          <InfoNote>
            Read-only view. Finalising a period and editing the chair assumptions belong to the practice owner role.
          </InfoNote>
        </div>
      )}

      {report.error && <ErrorNote message={report.error} />}
      {report.loading && !data && <Loading lines={4} />}

      {data && (
        <>
          <div className="grid grid-4" style={{ marginBottom: 16 }}>
            <Kpi
              label="Chair hours recovered"
              value={hours}
              tone="accent"
              foot={`${data.chair_minutes_recovered} chair minutes`}
            />
            <Kpi
              label="Value recovered"
              value={fmtMoney(data.value_recovered, data.currency)}
              foot="billable chair time returned to treatment"
            />
            <Kpi
              label="Still at risk"
              value={fmtMoney(data.value_at_risk, data.currency)}
              tone={data.value_at_risk > 0 ? "alert" : undefined}
              foot={`${data.chair_minutes_lost} minutes past deadline`}
            />
            <Kpi
              label="Cost of open loops"
              value={fmtMoney(data.chair_cost_of_lost, data.currency)}
              foot="what idle chair time costs at cost price"
            />
          </div>

          <div className="hero-band" style={{ marginBottom: 16 }}>
            <div className="row" style={{ gap: 14, alignItems: "flex-start" }}>
              <TrendingUp size={20} style={{ marginTop: 2, flexShrink: 0 }} />
              <div>
                <div className="tiny" style={{ marginBottom: 4 }}>The one sentence for the owner</div>
                <strong style={{ fontSize: 17, lineHeight: 1.45 }}>{data.sentence}</strong>
                <div className="muted small" style={{ marginTop: 8 }}>
                  {data.period_start} → {data.period_end} · definition {data.definition_version} ·{" "}
                  {data.state === "preliminary" ? "preliminary, not yet finalised" : "finalised"}
                </div>
              </div>
            </div>
          </div>

          <Panel
            title="Where the minutes came from"
            right={<Badge tone="teal">{data.line_items.length} line items</Badge>}
            flush
          >
            {data.line_items.length === 0 ? (
              <Empty title="Nothing recorded in this period">
                When a report is answered, a reminder loop closes or a review lands on time, it appears here with the
                events that justify it.
              </Empty>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>Line item</th>
                    <th className="num">Count</th>
                    <th className="num">Minutes each</th>
                    <th className="num">Chair minutes</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {data.line_items.map((item) => (
                    <tr key={item.key} className={item.exposure ? "overdue" : ""}>
                      <td>
                        <strong>{item.label}</strong>
                        {item.exposure && (
                          <div className="tiny" style={{ color: "var(--danger, #a33)" }}>exposure, not achievement</div>
                        )}
                      </td>
                      <td className="num">{item.count}</td>
                      <td className="num">{item.minutes_each}</td>
                      <td className="num">{item.minutes}</td>
                      <td style={{ textAlign: "right" }}>
                        <Button size="sm" variant="ghost" onClick={() => setOpen(item)}>
                          {item.event_ids.length} events
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          <div style={{ height: 16 }} />

          <div className="grid grid-2">
            <Panel title="Assumptions the maths uses" right={canWrite ? <Button size="sm" onClick={() => setEditing(true)}>Edit</Button> : <Badge tone="neutral">read-only</Badge>}>
              {economics.data ? (
                <div className="stack" style={{ gap: 8 }}>
                  <Row label="Value of an occupied chair minute" value={`${fmtMoney(economics.data.chair_minute_value, economics.data.currency)}`} />
                  <Row label="Cost of that minute" value={fmtMoney(economics.data.chair_minute_cost, economics.data.currency)} />
                  <Row label="No-show slot" value={`${economics.data.no_show_minutes} min`} />
                  <Row label="Emergency disruption" value={`${economics.data.emergency_minutes} min`} />
                  <Row label="Refinement review" value={`${economics.data.refinement_minutes} min`} />
                  <Row label="Effective from" value={economics.data.effective_from} />
                  <InfoNote>
                    Changing these assumptions never alters a finalised report — each snapshot keeps the assumptions it
                    was computed with.
                  </InfoNote>
                </div>
              ) : (
                <Loading lines={3} />
              )}
            </Panel>

            <Panel title="Finalised periods" flush>
              {history.data && history.data.length > 0 ? (
                <table className="table">
                  <thead>
                    <tr>
                      <th>Period</th>
                      <th className="num">Hours</th>
                      <th className="num">Value</th>
                      <th>Generated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.data.map((h) => (
                      <tr key={h.period_start + h.period_end}>
                        <td className="mono small">{h.period_start} → {h.period_end}</td>
                        <td className="num">{(h.chair_minutes_recovered / 60).toFixed(1)}</td>
                        <td className="num">{fmtMoney(h.value_recovered, h.currency)}</td>
                        <td className="muted small">{fmtDateTime(h.generated_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <Empty title="No finalised periods yet">
                  Finalise the current period to lock a snapshot the owner can rely on.
                </Empty>
              )}
            </Panel>
          </div>
        </>
      )}

      <Modal
        title={open ? open.label : "Events"}
        open={!!open}
        onClose={() => setOpen(null)}
        footer={<Button onClick={() => setOpen(null)}>Close</Button>}
      >
        <p className="muted small" style={{ marginBottom: 12 }}>
          {open?.count} records contribute to this line item, {open?.minutes_each} chair minutes each. These are the
          identifiers behind the number, so the figure can be checked record by record.
        </p>
        <div className="stack" style={{ gap: 6, maxHeight: 320, overflow: "auto" }}>
          {open?.event_ids.map((id) => (
            <div key={id} className="mono small" style={{ padding: "6px 8px", background: "#f6f3ec", borderRadius: 6 }}>
              {id}
            </div>
          ))}
        </div>
      </Modal>

      <Modal
        title="Chair economics"
        open={editing}
        onClose={() => setEditing(false)}
        footer={<Button variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>}
      >
        <EconomicsForm
          initial={economics.data ?? undefined}
          onSaved={() => {
            setEditing(false);
            void economics.reload();
            void report.reload();
            toast.ok("Assumptions saved as a new version.");
          }}
        />
      </Modal>
    </>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="row" style={{ justifyContent: "space-between", gap: 12 }}>
      <span className="muted small">{label}</span>
      <strong className="mono small">{value}</strong>
    </div>
  );
}

function EconomicsForm({ initial, onSaved }: { initial?: Economics; onSaved: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({
    chair_minute_value: initial?.chair_minute_value ?? 9,
    chair_minute_cost: initial?.chair_minute_cost ?? 3.5,
    no_show_minutes: initial?.no_show_minutes ?? 60,
    emergency_minutes: initial?.emergency_minutes ?? 45,
    refinement_minutes: initial?.refinement_minutes ?? 40,
  });
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      await fetch("/v1/owner/economics", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(form),
      }).then(async (r) => {
        if (!r.ok) throw new Error((await r.json())?.error?.message ?? "Could not save.");
      });
      onSaved();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  };

  const num = (key: keyof typeof form) => ({
    type: "number",
    value: form[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) =>
      setForm({ ...form, [key]: Number(e.target.value) }),
  });

  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className="grid grid-2">
        <Field label="Value per chair minute ($)" hint="What an occupied minute bills">
          <input className="input" {...num("chair_minute_value")} />
        </Field>
        <Field label="Cost per chair minute ($)" hint="What it costs when idle">
          <input className="input" {...num("chair_minute_cost")} />
        </Field>
      </div>
      <div className="grid grid-3">
        <Field label="No-show slot (min)">
          <input className="input" {...num("no_show_minutes")} />
        </Field>
        <Field label="Emergency (min)">
          <input className="input" {...num("emergency_minutes")} />
        </Field>
        <Field label="Refinement (min)">
          <input className="input" {...num("refinement_minutes")} />
        </Field>
      </div>
      <InfoNote>
        <Info size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
        Saved as a new effective version. Reports already finalised keep their original assumptions.
      </InfoNote>
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <Button variant="dark" loading={busy} onClick={save} icon={<Banknote size={14} />}>
          Save assumptions
        </Button>
      </div>
    </div>
  );
}
