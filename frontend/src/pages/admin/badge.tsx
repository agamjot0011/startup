import { useState } from "react";
import { Award, Check, Copy, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDate, pct } from "../../lib/format";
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

type Commitment = {
  id: string;
  tier: string;
  target_minutes: number;
  threshold_pct: number;
  min_sample: number;
  window_days: number;
};

type Evaluation = {
  period_start: string;
  period_end: string;
  numerator: number;
  denominator: number;
  value: number;
  chain_valid: boolean;
  eligible: boolean;
  state: "earned" | "lapsed";
  status: string;
  headline: string;
};

type HistoryRow = {
  id: string;
  state: string;
  value: number;
  numerator: number;
  denominator: number;
  period_start: string;
  period_end: string;
  public_since: string | null;
};

export default function BadgeScreen() {
  const toast = useToast();
  const commitment = useAsync<Commitment>(() => get("/v1/admin/response-commitment"), []);
  const evaluation = useAsync<Evaluation>(() => get("/v1/admin/badge"), []);
  const history = useAsync<HistoryRow[]>(() => get("/v1/admin/badge/history"), []);
  const [busy, setBusy] = useState(false);

  const publish = async () => {
    setBusy(true);
    try {
      const r = await post<{ state: string; headline: string }>("/v1/admin/badge/publish");
      toast.ok(r.state === "earned" ? "Badge published." : "Badge lapsed and withdrawn from the public page.");
      void evaluation.reload();
      void history.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not publish.");
    } finally {
      setBusy(false);
    }
  };

  const e = evaluation.data;
  const c = commitment.data;

  return (
    <>
      <PageHead
        eyebrow="Verified response"
        title="A claim the ledger can defend"
        lede="The practice earns a public statement about how fast it answers families. It is computed from the hash-chained record, carries its own denominator, and lapses on its own the month the practice stops meeting it."
        actions={
          <Button variant="dark" icon={<Sparkles size={14} />} loading={busy} onClick={publish}>
            Publish this period
          </Button>
        }
      />

      {evaluation.error && <ErrorNote message={evaluation.error} />}

      {e && c && (
        <>
          <div
            className="hero-band"
            style={{
              marginBottom: 16,
              background: e.state === "earned" ? undefined : "#fbf0ee",
            }}
          >
            <div className="row" style={{ gap: 16, alignItems: "flex-start" }}>
              {e.state === "earned" ? <Award size={26} /> : <ShieldAlert size={26} />}
              <div style={{ flex: 1 }}>
                <div className="tiny" style={{ marginBottom: 4 }}>
                  {e.state === "earned" ? "Earned — publishable" : "Not publishable this period"}
                </div>
                <strong style={{ fontSize: 18, lineHeight: 1.4 }}>{e.headline}</strong>
                <div className="row wrap" style={{ gap: 10, marginTop: 10 }}>
                  <Badge tone={e.chain_valid ? "teal" : "danger"} dot>
                    {e.chain_valid ? "ledger verified" : "ledger failed verification"}
                  </Badge>
                  <Badge tone={e.eligible ? "teal" : "gold"} dot>
                    {e.eligible ? "sample sufficient" : `needs ${c.min_sample} reports`}
                  </Badge>
                  <span className="muted small">
                    {e.period_start} → {e.period_end}
                  </span>
                </div>
              </div>
            </div>
          </div>

          <div className="grid grid-4" style={{ marginBottom: 16 }}>
            <Kpi label="Answered in target" value={e.numerator} foot={`of ${e.denominator} reports in the window`} />
            <Kpi label="Response rate" value={pct(e.value, 1)} tone={e.state === "earned" ? "accent" : "alert"} foot={`threshold ${pct(c.threshold_pct, 0)}`} />
            <Kpi label="Target" value={`${(c.target_minutes / 60).toFixed(0)}h`} foot="time allowed per report" />
            <Kpi label="Sample floor" value={c.min_sample} foot={`over ${c.window_days} days`} />
          </div>
        </>
      )}

      <div className="grid grid-2">
        <Panel title="The commitment">
          {c ? <CommitmentForm commitment={c} onSaved={() => { void commitment.reload(); void evaluation.reload(); }} /> : <Loading lines={4} />}
        </Panel>

        <Panel title="Public page" right={<Badge tone="neutral">/v1/public/badge/{c ? "practice" : "…"}</Badge>}>
          <div className="stack" style={{ gap: 12 }}>
            <InfoNote>
              Families see this on the shared public page. It shows the claim and both counts — never a bare percentage.
              If the practice lapses, the claim disappears without anyone having to remember to remove it.
            </InfoNote>
            <PublicPreview slug="sachdeva-orthodontics" />
          </div>
        </Panel>
      </div>

      <div style={{ height: 16 }} />

      <Panel title="Award history" flush>
        {history.data && history.data.length === 0 && (
          <Empty title="Nothing published yet">Publish a period to start the record.</Empty>
        )}
        {history.data && history.data.length > 0 && (
          <table className="table">
            <thead>
              <tr><th>Period</th><th>Answer rate</th><th>Counts</th><th>State</th><th>Public since</th></tr>
            </thead>
            <tbody>
              {history.data.map((h) => (
                <tr key={h.id}>
                  <td className="mono small">{h.period_start} → {h.period_end}</td>
                  <td className="num">{pct(h.value, 1)}</td>
                  <td className="mono small">{h.numerator}/{h.denominator}</td>
                  <td><StateBadge value={h.state} /></td>
                  <td className="muted small">{h.public_since ? fmtDate(h.public_since) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}

function CommitmentForm({ commitment, onSaved }: { commitment: Commitment; onSaved: () => void }) {
  const toast = useToast();
  const [target, setTarget] = useState(commitment.target_minutes);
  const [threshold, setThreshold] = useState(commitment.threshold_pct);
  const [minSample, setMinSample] = useState(commitment.min_sample);
  const [windowDays, setWindowDays] = useState(commitment.window_days);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    try {
      await fetch("/v1/admin/response-commitment", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          target_minutes: Number(target),
          threshold_pct: Number(threshold),
          min_sample: Number(minSample),
          window_days: Number(windowDays),
        }),
      }).then(async (r) => {
        if (!r.ok) throw new Error((await r.json())?.error?.message ?? "Could not save.");
      });
      toast.ok("Commitment updated.");
      onSaved();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack" style={{ gap: 12 }}>
      <Field label="Answer within (minutes)" hint="960 is 'by next morning'">
        <input className="input" type="number" value={target} onChange={(e) => setTarget(Number(e.target.value))} />
      </Field>
      <div className="grid grid-3">
        <Field label="Threshold %">
          <input className="input" type="number" value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
        </Field>
        <Field label="Minimum sample">
          <input className="input" type="number" value={minSample} onChange={(e) => setMinSample(Number(e.target.value))} />
        </Field>
        <Field label="Window (days)">
          <input className="input" type="number" value={windowDays} onChange={(e) => setWindowDays(Number(e.target.value))} />
        </Field>
      </div>
      <Button variant="dark" loading={busy} icon={<Check size={14} />} onClick={save}>
        Save commitment
      </Button>
    </div>
  );
}

function PublicPreview({ slug }: { slug: string }) {
  const pub = useAsync<{ state: string; headline: string; numerator?: number; denominator?: number }>(
    () => get(`/v1/public/badge/${slug}`),
    [slug],
  );
  const toast = useToast();
  const data = pub.data;
  return (
    <div className="card" style={{ padding: 16, background: "#fbf9f4" }}>
      <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
        {data?.state === "earned" ? <ShieldCheck size={18} /> : <ShieldAlert size={18} />}
        <div style={{ flex: 1 }}>
          <strong style={{ display: "block", lineHeight: 1.4 }}>
            {data?.headline ?? "Loading public claim…"}
          </strong>
          {data?.state === "earned" && (
            <div className="tiny muted" style={{ marginTop: 4 }}>
              {data.numerator} of {data.denominator} reports answered in time
            </div>
          )}
        </div>
        <Button
          size="sm"
          variant="ghost"
          icon={<Copy size={13} />}
          onClick={() => {
            void navigator.clipboard?.writeText(`${window.location.origin}/v1/public/badge/${slug}`);
            toast.ok("Public link copied.");
          }}
        >
          Copy
        </Button>
      </div>
    </div>
  );
}
