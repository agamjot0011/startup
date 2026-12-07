import { useState } from "react";
import { Clock3, Gauge, Play, Sun, Sunrise } from "lucide-react";
import { get, post, put } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { relative, titleCase } from "../../lib/format";
import {
  Badge,
  Bar,
  Button,
  Empty,
  ErrorNote,
  InfoNote,
  Kpi,
  Loading,
  PageHead,
  Panel,
  StateBadge,
  useToast,
} from "../../components/ui";

type Rule = {
  id: string;
  visit_type: string;
  label: string;
  duration_minutes: number;
  preferred_window: "morning" | "afternoon" | "either";
  priority: number;
  active: boolean;
  trigger_facts: Record<string, unknown>;
};

type Recommendation = {
  id: string;
  patient: { display_name: string; external_ref: string; next_visit_at: string | null };
  visit_type: string;
  rule_label: string;
  duration_minutes: number;
  preferred_window: string;
  state: string;
  created_at: string;
};

type Utilisation = {
  window_days: number;
  afternoon_minutes: number;
  afternoon_short_minutes: number;
  afternoon_short_share: number;
  all_minutes: number;
  short_share: number;
  window_hours: string;
};

export default function Scheduling() {
  const toast = useToast();
  const rules = useAsync<{ rules: Rule[] }>(() => get("/v1/scheduling/visit-rules"), []);
  const recs = useAsync<Recommendation[]>(() => get("/v1/scheduling/recommendations"), []);
  const util = useAsync<Utilisation>(() => get("/v1/scheduling/utilisation"), []);
  const patients = useAsync<{ id: string; first_name?: string; last_name?: string; display_name?: string; external_ref: string }[]>(
    () => get("/v1/patients"),
    [],
  );
  const [busyId, setBusyId] = useState<string | null>(null);

  const derive = async (patientId: string) => {
    setBusyId(patientId);
    try {
      const rec = await post<{ visit_type: string; duration_minutes: number }>(
        `/v1/scheduling/patients/${patientId}/recommendation`,
      );
      toast.ok(`Suggested: ${titleCase(rec.visit_type)} · ${rec.duration_minutes} min`);
      void recs.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not derive a visit.");
    } finally {
      setBusyId(null);
    }
  };

  const accept = async (id: string) => {
    try {
      await post(`/v1/scheduling/recommendations/${id}/accept`);
      toast.ok("Recommendation accepted for the front desk.");
      void recs.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not accept.");
    }
  };

  const u = util.data;

  return (
    <>
      <PageHead
        eyebrow="Visit-light scheduling"
        title="Short checks in the crush, long work in the morning"
        lede="The last check-in decides whether the next visit is a fifteen-minute verification or a full adjustment. The rule table is deterministic — same facts, same visit — and it recommends, never books."
        actions={
          <Button
            variant="ghost"
            icon={<Play size={14} />}
            loading={busyId === "all"}
            onClick={async () => {
              const list = patients.data ?? [];
              setBusyId("all");
              let n = 0;
              for (const p of list.slice(0, 12)) {
                try {
                  await post(`/v1/scheduling/patients/${p.id}/recommendation`);
                  n += 1;
                } catch {
                  /* patients without a check-in simply do not qualify */
                }
              }
              setBusyId(null);
              toast.ok(`${n} recommendation${n === 1 ? "" : "s"} derived.`);
              void recs.reload();
            }}
          >
            Derive for all
          </Button>
        }
      />

      {util.error && <ErrorNote message={util.error} />}

      {u && (
        <div className="grid grid-3" style={{ marginBottom: 16 }}>
          <Kpi
            label={`After-school window (${u.window_hours})`}
            value={`${u.afternoon_short_share}%`}
            tone={u.afternoon_short_share >= 40 ? "accent" : undefined}
            foot={`${u.afternoon_short_minutes} of ${u.afternoon_minutes} minutes are short visits`}
          />
          <Kpi label="Short visits, whole practice" value={`${u.short_share}%`} foot={`${u.all_minutes} chair minutes in ${u.window_days} days`} />
          <Kpi label="Target" value="≥ 40%" foot="after-school minutes used by visits of 30 minutes or less" />
        </div>
      )}

      <div className="grid grid-2" style={{ marginBottom: 16 }}>
        <Panel title="Visit-type rules" right={<Badge tone="teal">{rules.data?.rules.length ?? 0}</Badge>} flush>
          {rules.loading && !rules.data && <Loading lines={3} />}
          {rules.data && (
            <table className="table">
              <thead>
                <tr><th>Visit</th><th className="num">Minutes</th><th>Window</th><th className="num">Priority</th></tr>
              </thead>
              <tbody>
                {rules.data.rules.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <strong style={{ textTransform: "capitalize" }}>{r.visit_type.replace(/_/g, " ")}</strong>
                      <div className="tiny muted">
                        {Object.keys(r.trigger_facts).length === 0
                          ? "catch-all"
                          : Object.entries(r.trigger_facts).map(([k, v]) => `${k.replace(/require_|_/g, " ").trim()} ${v}`).join(" · ")}
                      </div>
                    </td>
                    <td className="num">{r.duration_minutes}</td>
                    <td>
                      <span className="row" style={{ gap: 5 }}>
                        {r.preferred_window === "morning" ? <Sunrise size={13} /> : r.preferred_window === "afternoon" ? <Sun size={13} /> : <Clock3 size={13} />}
                        <span className="small" style={{ textTransform: "capitalize" }}>{r.preferred_window}</span>
                      </span>
                    </td>
                    <td className="num">{r.priority}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <Panel title="Where the after-school minutes go">
          {u ? (
            <div className="stack" style={{ gap: 14 }}>
              <div>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                  <span className="small">Short visits in the window</span>
                  <strong>{u.afternoon_short_share}%</strong>
                </div>
                <Bar value={u.afternoon_short_share} tone="clay" />
              </div>
              <div>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                  <span className="small">Short visits everywhere</span>
                  <strong>{u.short_share}%</strong>
                </div>
                <Bar value={u.short_share} />
              </div>
              <InfoNote>
                Read from real appointments, not from the recommendations the system produced. If this number does not
                move, the feature is not working and should be retired.
              </InfoNote>
            </div>
          ) : (
            <Loading lines={3} />
          )}
        </Panel>
      </div>

      <Panel title="Recommendations" right={<Badge tone="gold">{recs.data?.length ?? 0}</Badge>} flush>
        {recs.data && recs.data.length === 0 && (
          <Empty title="No recommendations yet">
            When a family submits a check-in, derive the next visit type here. Nothing is booked automatically — the
            front desk confirms.
          </Empty>
        )}
        {recs.data && recs.data.length > 0 && (
          <table className="table">
            <thead>
              <tr><th>Patient</th><th>Suggested visit</th><th className="num">Minutes</th><th>Window</th><th>State</th><th>Raised</th><th></th></tr>
            </thead>
            <tbody>
              {recs.data.map((r) => (
                <tr key={r.id}>
                  <td>
                    <strong>{r.patient.display_name || r.patient.external_ref}</strong>
                    <div className="tiny muted mono">{r.patient.external_ref}</div>
                  </td>
                  <td>
                    <strong style={{ textTransform: "capitalize" }}>{r.visit_type.replace(/_/g, " ")}</strong>
                    <div className="tiny muted">rule: {r.rule_label}</div>
                  </td>
                  <td className="num">{r.duration_minutes}</td>
                  <td style={{ textTransform: "capitalize" }}>{r.preferred_window}</td>
                  <td><StateBadge value={r.state} /></td>
                  <td className="muted small">{relative(r.created_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    {r.state === "proposed" && (
                      <Button size="sm" onClick={() => accept(r.id)}>Accept</Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <div style={{ height: 16 }} />
      <Panel title="Derive for one patient">
        <div className="row wrap" style={{ gap: 8 }}>
          {(patients.data ?? []).slice(0, 12).map((p) => (
            <Button key={p.id} size="sm" variant="ghost" loading={busyId === p.id} onClick={() => derive(p.id)}>
              {p.display_name ?? `${p.first_name ?? ""} ${p.last_name ?? ""}`.trim()}
            </Button>
          ))}
        </div>
      </Panel>
    </>
  );
}
