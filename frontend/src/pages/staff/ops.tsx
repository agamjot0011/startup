import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, BellRing, Clock, RefreshCw } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDate, fmtTime, pct, relative, titleCase } from "../../lib/format";
import { Badge, Bar, Button, Empty, ErrorNote, InfoNote, Kpi, Loading, PageHead, Panel, StateBadge, useToast } from "../../components/ui";

type Overview = {
  patients: number;
  appointments_today: number;
  open_cards: number;
  overdue_cards: number;
  new_reports: number;
  pending_promises: number;
  recent_activity: { summary: string; at: string; type: string }[];
};

type Metrics = {
  open: number;
  overdue: number;
  urgent: number;
  closed_7d: number;
  by_state: Record<string, number>;
  by_role: Record<string, number>;
  median_ack_minutes: number | null;
  median_close_hours: number | null;
  median_triage_seconds: number | null;
  within_60s_pct: number | null;
  report_volume: { day: string; count: number }[];
  cards: { id: string; title: string; state: string; priority: string; owner_role: string; due_at: string | null; patient: string | null; age_hours: number; is_overdue: boolean }[];
};

export function Dashboard() {
  const overview = useAsync<Overview>(() => get("/v1/admin/overview"), []);
  const metrics = useAsync<Metrics>(() => get("/v1/operations/metrics"), []);
  const d = overview.data;
  const m = metrics.data;

  return (
    <>
      <PageHead
        eyebrow="Practice pulse"
        title="What the practice is carrying today"
        lede="Operational truth, not a dashboard of vanity metrics: open loops, overdue work, unreviewed reports and how long people wait."
        actions={<Link className="btn" to="/staff/loop-report">Loop report <ArrowRight size={14} /></Link>}
      />
      {(overview.loading || metrics.loading) && <Loading lines={5} />}
      {overview.error && <ErrorNote message={overview.error} />}

      {d && (
        <>
          <div className="grid grid-4" style={{ marginBottom: 16 }}>
            <Kpi label="Open loops" value={d.open_cards} foot={`${d.overdue_cards} past deadline`} tone={d.overdue_cards ? "alert" : undefined} />
            <Kpi label="Reports awaiting review" value={d.new_reports} foot="human triage required" tone={d.new_reports ? "alert" : undefined} />
            <Kpi label="Visits today" value={d.appointments_today} foot="scheduled in the chair list" />
            <Kpi label="Active patients" value={d.patients} foot={`${d.pending_promises} open promises`} />
          </div>

          <div className="split">
            <div className="stack" style={{ gap: 16 }}>
              <Panel title="Loop health" right={<span className="tiny">last 7 days</span>}>
                {m && (
                  <div className="stack">
                    <div className="grid grid-2" style={{ gap: 12 }}>
                      <Stat label="Median acknowledgement" value={m.median_ack_minutes !== null ? `${m.median_ack_minutes} min` : "—"} />
                      <Stat label="Median closure" value={m.median_close_hours !== null ? `${m.median_close_hours} h` : "—"} />
                      <Stat label="Closed this week" value={m.closed_7d} />
                      <Stat label="Triage within 60s" value={pct(m.within_60s_pct, 0)} />
                    </div>
                    <div>
                      <div className="section-label">Open by role</div>
                      <div className="stack" style={{ gap: 8 }}>
                        {Object.entries(m.by_role).length === 0 && <span className="small muted">No open cards.</span>}
                        {Object.entries(m.by_role).map(([role, count]) => (
                          <div key={role} className="row small">
                            <span style={{ width: 130 }}>{titleCase(role)}</span>
                            <div style={{ flex: 1 }}><Bar value={count} max={Math.max(...Object.values(m.by_role), 1)} /></div>
                            <span className="mono" style={{ width: 28, textAlign: "right" }}>{count}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </Panel>

              <Panel title="Report volume" right={<span className="tiny">14 days</span>}>
                {m && (
                  <div className="row" style={{ alignItems: "flex-end", gap: 6, height: 110 }}>
                    {m.report_volume.length === 0 && <span className="small muted">No reports in this window.</span>}
                    {m.report_volume.map((v) => {
                      const max = Math.max(...m.report_volume.map((x) => x.count), 1);
                      return (
                        <div key={v.day} style={{ flex: 1, display: "grid", gap: 4, justifyItems: "center" }}>
                          <div style={{ width: "100%", height: 78, display: "flex", alignItems: "flex-end" }}>
                            <div
                              title={`${v.count} on ${v.day}`}
                              style={{
                                width: "100%",
                                height: `${(v.count / max) * 100}%`,
                                minHeight: 3,
                                background: "var(--teal)",
                                borderRadius: "4px 4px 0 0",
                                opacity: 0.85,
                              }}
                            />
                          </div>
                          <span className="tiny" style={{ fontSize: 10 }}>{v.day.slice(5)}</span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </Panel>
            </div>

            <Panel title="Recent activity" flush>
              {d.recent_activity.length === 0 && <div style={{ padding: 18 }}><Empty title="No activity yet" /></div>}
              {d.recent_activity.map((a, i) => (
                <div key={i} style={{ padding: "12px 16px", borderBottom: "1px solid var(--line)" }}>
                  <div className="small">{a.summary}</div>
                  <div className="tiny" style={{ marginTop: 3 }}>{titleCase(a.type)} · {relative(a.at)}</div>
                </div>
              ))}
            </Panel>
          </div>
        </>
      )}
    </>
  );
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="tiny">{label}</div>
      <div className="mono" style={{ fontSize: 20 }}>{value}</div>
    </div>
  );
}

/* ----------------------------------------------------------------- huddle */
type HuddleData = {
  date: string;
  timezone: string;
  appointments: { id: string; starts_at: string; chair: string | null; kind: string; status: string; patient: string; patient_id: string; appliance: string | null; external_ref: string | null }[];
  reports: { id: string; title: string; category: string; status: string; created_at: string; patient: string }[];
  promises: { id: string; text: string; state: string; due_at: string; patient: string }[];
  cards: { open: number; overdue: number; urgent: number; by_role: Record<string, number> };
};

export function Huddle() {
  const { data, loading, error } = useAsync<HuddleData>(() => get("/v1/operations/huddle"), []);
  return (
    <>
      <PageHead
        eyebrow="Daily huddle"
        title={data ? `Practice local · ${fmtDate(data.date)}` : "Daily huddle"}
        lede="The ten-minute stand-up view: who is in which chair, what came in overnight, and what we promised."
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={5} />}
      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Chair schedule" right={<span className="tiny">{data.appointments.length} visits</span>} flush>
              <table className="table">
                <thead><tr><th>Time</th><th>Patient</th><th>Chair</th><th>Visit</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {data.appointments.map((a) => (
                    <tr key={a.id}>
                      <td className="mono">{fmtTime(a.starts_at, data.timezone)}</td>
                      <td>
                        <div className="strong">{a.patient}</div>
                        <div className="tiny">{a.external_ref} · {a.appliance ?? "—"}</div>
                      </td>
                      <td className="small">{a.chair}</td>
                      <td className="small">{titleCase(a.kind)}</td>
                      <td><StateBadge value={a.status} /></td>
                      <td>
                        <div className="row" style={{ gap: 4 }}>
                          <Link className="btn btn-sm btn-ghost" to={`/staff/appointments/${a.id}/chair`}>Chair</Link>
                          <Link className="btn btn-sm btn-ghost" to={`/staff/appointments/${a.id}/brief`}>Brief</Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                  {data.appointments.length === 0 && (
                    <tr><td colSpan={6}><span className="small muted">No visits scheduled today.</span></td></tr>
                  )}
                </tbody>
              </table>
            </Panel>

            <Panel title="Overnight reports" flush>
              {data.reports.length === 0 ? (
                <div style={{ padding: 18 }}><span className="small muted">No open reports.</span></div>
              ) : (
                data.reports.map((r) => (
                  <Link key={r.id} to={`/staff/triage/${r.id}`} style={{ textDecoration: "none", color: "inherit" }}>
                    <div style={{ padding: "12px 18px", borderBottom: "1px solid var(--line)" }}>
                      <div className="row">
                        <span className="strong small">{r.title}</span>
                        <span className="spacer" />
                        <StateBadge value={r.status} />
                      </div>
                      <div className="tiny">{r.patient} · {titleCase(r.category)} · {relative(r.created_at)}</div>
                    </div>
                  </Link>
                ))
              )}
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Loop load">
              <div className="grid grid-2" style={{ gap: 12 }}>
                <Stat label="Open" value={data.cards.open} />
                <Stat label="Overdue" value={data.cards.overdue} />
                <Stat label="Urgent" value={data.cards.urgent} />
                <Stat label="Promises" value={data.promises.length} />
              </div>
            </Panel>
            <Panel title="Promises due" flush>
              {data.promises.length === 0 && <div style={{ padding: 18 }}><span className="small muted">Nothing outstanding.</span></div>}
              {data.promises.map((p) => (
                <div key={p.id} style={{ padding: "11px 16px", borderBottom: "1px solid var(--line)" }}>
                  <div className="small">{p.text}</div>
                  <div className="tiny">{p.patient} · <StateBadge value={p.state} /> · due {relative(p.due_at)}</div>
                </div>
              ))}
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}

/* ------------------------------------------------------------- loop report */
export function LoopReport() {
  const { data, loading, error, reload } = useAsync<Metrics>(() => get("/v1/operations/metrics"), []);
  const toast = useToast();
  const [busy, setBusy] = useState(false);

  const escalate = async () => {
    setBusy(true);
    try {
      const res = await post<{ raised: number }>("/v1/operations/escalations/run");
      toast.ok(res.raised > 0 ? `${res.raised} overdue cards escalated.` : "No cards needed escalation.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Escalation failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Loops"
        title="Loop report"
        lede="Every loop must end in a named, typed outcome. This is the report the practice reviews each Thursday."
        actions={<Button loading={busy} onClick={escalate} icon={<RefreshCw size={14} />}>Run escalation sweep</Button>}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}
      {data && (
        <>
          <div className="grid grid-4" style={{ marginBottom: 16 }}>
            <Kpi label="Open" value={data.open} foot="all roles" />
            <Kpi label="Overdue" value={data.overdue} foot="past the agreed deadline" tone={data.overdue ? "alert" : undefined} />
            <Kpi label="Urgent" value={data.urgent} foot="escalated priority" />
            <Kpi label="Closed 7d" value={data.closed_7d} foot="with a recorded outcome" />
          </div>
          <Panel title="Open loops" flush>
            <table className="table">
              <thead><tr><th>Loop</th><th>Patient</th><th>Owner</th><th>State</th><th>Age</th><th>Deadline</th></tr></thead>
              <tbody>
                {data.cards.map((c) => (
                  <tr key={c.id} className={c.is_overdue ? "overdue" : ""}>
                    <td>
                      <div className="strong">{c.title}</div>
                      <div className="tiny">{titleCase(c.priority)}</div>
                    </td>
                    <td className="small">{c.patient ?? "—"}</td>
                    <td className="small">{titleCase(c.owner_role)}</td>
                    <td><StateBadge value={c.state} /></td>
                    <td className="mono small">{c.age_hours}h</td>
                    <td className="small">{c.due_at ? relative(c.due_at) : "—"}</td>
                  </tr>
                ))}
                {data.cards.length === 0 && <tr><td colSpan={6}><span className="small muted">No open loops.</span></td></tr>}
              </tbody>
            </table>
          </Panel>
        </>
      )}
    </>
  );
}

/* ------------------------------------------------------------- alert budget */
type Budget = {
  window_days: number;
  total: number;
  last_24h: number;
  budget_24h: number;
  budget_used_pct: number;
  suppressed_quiet_hours: number;
  by_channel: Record<string, number>;
  by_template: Record<string, number>;
  quiet_hours: { start: string | null; end: string | null; timezone: string | null };
  queued: { template_id: string; channel: string; not_before: string; blocked_reason: string | null }[];
};

export function AlertBudget() {
  const { data, loading, error } = useAsync<Budget>(() => get("/v1/operations/alert-budget"), []);
  return (
    <>
      <PageHead
        eyebrow="Notification discipline"
        title="Alert budget"
        lede="Families should never dread a message from their orthodontist. Quiet hours, deduplication and a daily ceiling are enforced before anything is sent."
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}
      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Today's budget">
              <div className="stack">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="small muted">{data.last_24h} of {data.budget_24h} prompts in the last 24 hours</span>
                  <span className="mono small">{data.budget_used_pct}%</span>
                </div>
                <Bar value={data.budget_used_pct} tone={data.budget_used_pct > 80 ? "clay" : undefined} />
                <div className="grid grid-2" style={{ marginTop: 6, gap: 12 }}>
                  <Stat label="Suppressed (quiet hours)" value={data.suppressed_quiet_hours} />
                  <Stat label="Total this week" value={data.total} />
                </div>
              </div>
            </Panel>
            <Panel title="By channel" flush>
              {Object.entries(data.by_channel).map(([channel, count]) => (
                <div key={channel} style={{ padding: "12px 18px", borderBottom: "1px solid var(--line)" }} className="row">
                  <Badge tone="neutral">{channel}</Badge>
                  <div style={{ flex: 1, margin: "0 12px" }}>
                    <Bar value={count} max={Math.max(...Object.values(data.by_channel), 1)} />
                  </div>
                  <span className="mono small">{count}</span>
                </div>
              ))}
              {Object.keys(data.by_channel).length === 0 && (
                <div style={{ padding: 18 }}><span className="small muted">No prompts sent in this window.</span></div>
              )}
            </Panel>
          </div>
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Quiet hours">
              <div className="stack small">
                <div className="row"><Clock size={14} /> <span>{data.quiet_hours.start} – {data.quiet_hours.end} ({data.quiet_hours.timezone})</span></div>
                <InfoNote tone="warn">
                  Urgent clinical replies bypass quiet hours and are counted separately. Everything else waits until the practice opens.
                </InfoNote>
              </div>
            </Panel>
            <Panel title="Queued for release" flush>
              {data.queued.length === 0 && <div style={{ padding: 18 }}><span className="small muted">Queue is empty.</span></div>}
              {data.queued.map((q, i) => (
                <div key={i} style={{ padding: "11px 16px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row small">
                    <BellRing size={13} className="muted" />
                    <span className="mono">{q.template_id}</span>
                    <span className="spacer" />
                    <span className="tiny">{q.channel}</span>
                  </div>
                  <div className="tiny" style={{ marginTop: 3 }}>
                    releases {relative(q.not_before)}{q.blocked_reason ? ` · ${q.blocked_reason.replace(/_/g, " ")}` : ""}
                  </div>
                </div>
              ))}
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}
