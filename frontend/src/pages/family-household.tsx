import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Camera, CheckCircle2, CircleDollarSign, Sparkles } from "lucide-react";
import { api, get, post } from "../lib/api";
import { useAsync } from "../lib/useAsync";
import { fmtDate } from "../lib/format";
import {
  Badge,
  Button,
  Empty,
  ErrorNote,
  InfoNote,
  Loading,
  PageHead,
  Panel,
  useToast,
} from "../components/ui";

type Priority = {
  kind: string;
  reason: string;
  headline: string;
  detail: string;
  patient_id?: string;
  at?: string | null;
  action: { label: string; to: string } | null;
};

type Child = {
  id: string;
  display_name: string;
  external_ref: string;
  status: string;
  appliance: string | null;
  next_visit_at: string | null;
  open_reports: number;
  open_cards: number;
  retention: { id: string; status: string } | null;
};

type Household = { patient_count: number; children: Child[]; priority: Priority };

export default function FamilyHousehold() {
  const household = useAsync<Household>(() => get("/v1/family/household"), []);
  const data = household.data;

  return (
    <>
      <PageHead
        eyebrow="Care circle"
        title="Everything, on one screen"
        lede="Every child in your care, and exactly one thing that needs you this month. No feeds to scroll, no numbers to interpret."
        actions={
          <Link to="/safe-route" className="btn btn-ghost btn-sm">Emergency route</Link>
        }
      />

      {household.error && <ErrorNote message={household.error} />}
      {household.loading && !data && <Loading lines={4} />}

      {data && (
        <>
          <PriorityCard priority={data.priority} />

          <div className="grid grid-2" style={{ marginTop: 16 }}>
            {data.children.map((child) => (
              <Panel
                key={child.id}
                title={
                  <div className="row" style={{ gap: 10 }}>
                    <span className="avatar" style={{ width: 30, height: 30, fontSize: 12 }}>
                      {child.display_name.split(" ").map((s) => s[0]).slice(0, 2).join("")}
                    </span>
                    <div>
                      <div style={{ fontWeight: 600 }}>{child.display_name}</div>
                      <div className="tiny muted mono">{child.external_ref}</div>
                    </div>
                  </div>
                }
                right={<Badge tone={child.status === "retention" ? "clay" : "teal"}>{child.status}</Badge>}
              >
                <div className="stack" style={{ gap: 10 }}>
                  <Row label="Appliance" value={child.appliance ?? "—"} />
                  <Row
                    label="Next visit"
                    value={child.next_visit_at ? fmtDate(child.next_visit_at) : "not scheduled"}
                  />
                  <Row label="Open reports" value={String(child.open_reports)} />
                  <div className="row wrap" style={{ gap: 8, marginTop: 4 }}>
                    <Link className="btn btn-sm" to={`/family/patients/${child.id}/today`}>Today</Link>
                    <Link className="btn btn-sm btn-ghost" to={`/family/patients/${child.id}/timeline`}>Care record</Link>
                    <Link className="btn btn-sm btn-ghost" to={`/family/patients/${child.id}/report-problem`}>Report a problem</Link>
                  </div>
                  {child.retention && (
                    <div className="note" style={{ marginTop: 6 }}>
                      <strong>Retainer-for-Life</strong>
                      <div className="small muted" style={{ marginTop: 4 }}>
                        Retainer monitoring is active after debond. Photographs are due at six and twelve months.
                      </div>
                    </div>
                  )}
                </div>
              </Panel>
            ))}
          </div>

          <div style={{ height: 16 }} />
          <RetentionPanel />
        </>
      )}
    </>
  );
}

function PriorityCard({ priority }: { priority: Priority }) {
  const tone =
    priority.kind === "none"
      ? { bg: "#eef6f3", border: "#cfe6df" }
      : priority.kind === "report"
        ? { bg: "#fdf3e7", border: "#f0dcc0" }
        : { bg: "#eef2f8", border: "#d3ddec" };

  return (
    <div
      className="card"
      style={{
        padding: 22,
        background: tone.bg,
        border: `1px solid ${tone.border}`,
        borderRadius: 14,
      }}
    >
      <div className="tiny" style={{ marginBottom: 8 }}>
        {priority.kind === "none" ? "MOST IMPORTANT THIS MONTH" : "NEEDS YOU"}
      </div>
      <div className="row" style={{ gap: 14, alignItems: "flex-start" }}>
        <div style={{ marginTop: 2 }}>
          {priority.kind === "none" ? (
            <CheckCircle2 size={24} />
          ) : priority.kind === "retention_fee" ? (
            <CircleDollarSign size={24} />
          ) : priority.kind === "retention_photos" ? (
            <Camera size={24} />
          ) : (
            <Sparkles size={24} />
          )}
        </div>
        <div style={{ flex: 1 }}>
          <h2 style={{ margin: 0, fontSize: 21, lineHeight: 1.3 }}>{priority.headline}</h2>
          <p className="muted" style={{ margin: "8px 0 0" }}>{priority.detail}</p>
          {priority.action && (
            <Link
              to={priority.action.to}
              className="btn btn-dark btn-sm"
              style={{ marginTop: 14, display: "inline-flex", gap: 6, alignItems: "center" }}
            >
              {priority.action.label} <ArrowRight size={14} />
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="row" style={{ justifyContent: "space-between" }}>
      <span className="muted small">{label}</span>
      <strong className="small" style={{ textAlign: "right" }}>{value}</strong>
    </div>
  );
}

type PlanEvent = { id: string; kind: string; due_at: string | null; state: string; photo_refs: string[] };
type Plan = {
  id: string;
  patient_id: string;
  status: string;
  fee_amount: number;
  debond_date: string;
  events: PlanEvent[];
};

function RetentionPanel() {
  const toast = useToast();
  const plans = useAsync<{ plans: Plan[] }>(() => get("/v1/family/retention"), []);
  const [busy, setBusy] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<PlanEvent | null>(null);

  const pick = (event: PlanEvent) => {
    setTarget(event);
    fileRef.current?.click();
  };

  const upload = async (file: File) => {
    if (!target) return;
    setBusy(target.id);
    try {
      const form = new FormData();
      form.append("file", file);
      const up = await api<{ ref: string }>(`/v1/family/retention/events/${target.id}/upload`, {
        method: "POST",
        form,
      });
      const existing = target.photo_refs ?? [];
      await post(`/v1/family/retention/events/${target.id}/photos`, {
        photos: [...existing, up.ref],
      });
      toast.ok("Photograph received — your clinical team will review it.");
      void plans.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setBusy(null);
      setTarget(null);
    }
  };

  const all = plans.data?.plans ?? [];
  if (all.length === 0) return null;

  return (
    <Panel title="Retainer plan" flush>
      <input
        ref={fileRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        style={{ display: "none" }}
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void upload(f);
          e.target.value = "";
        }}
      />
      {all.map((plan) => (
        <div key={plan.id} style={{ padding: 16, borderBottom: "1px solid var(--line)" }}>
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
            <div>
              <strong>Plan since {fmtDate(plan.debond_date)}</strong>
              <div className="tiny muted">Annual fee ${plan.fee_amount.toFixed(0)}</div>
            </div>
            <Badge tone={plan.status === "active" ? "teal" : "gold"}>{plan.status}</Badge>
          </div>
          <div className="stack" style={{ gap: 8 }}>
            {plan.events.filter((e) => e.kind === "photo_checkin").map((e) => (
              <div key={e.id} className="row" style={{ justifyContent: "space-between", gap: 12 }}>
                <div>
                  <span className="small">
                    {e.due_at ? fmtDate(e.due_at) : "—"} · photographs
                  </span>
                  <div className="tiny muted">
                    {e.photo_refs.length > 0
                      ? `${e.photo_refs.length} photo${e.photo_refs.length === 1 ? "" : "s"} received`
                      : e.state === "missed" ? "overdue" : "waiting for you"}
                  </div>
                </div>
                {e.state !== "reviewed" ? (
                  <Button
                    size="sm"
                    icon={<Camera size={13} />}
                    loading={busy === e.id}
                    onClick={() => pick(e)}
                  >
                    Upload
                  </Button>
                ) : (
                  <Badge tone="teal">reviewed</Badge>
                )}
              </div>
            ))}
            {plan.events.filter((e) => e.kind !== "photo_checkin").length > 0 && (
              <InfoNote>
                Replacement retainers can be requested any time from the practice — no visit needed.
              </InfoNote>
            )}
          </div>
        </div>
      ))}
    </Panel>
  );
}
