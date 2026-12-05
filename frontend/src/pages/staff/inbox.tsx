import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, CheckCircle2, Clock, Inbox as InboxIcon, RotateCcw, UserRoundCog } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { dueLabel, relative, titleCase } from "../../lib/format";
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
  Tabs,
  useToast,
} from "../../components/ui";
import type { Card } from "../../lib/types";
import { useAuth } from "../../lib/auth";

type InboxData = {
  cards: Card[];
  counts: { total: number; available: number; active: number; awaiting_signoff: number; overdue: number; urgent: number };
  role: string | null;
};

type CardDetail = Card & {
  evidence: Record<string, unknown>;
  events: { action: string; from_state: string | null; to_state: string | null; note: string | null; actor: string | null; at: string }[];
};

const ROLE_OPTIONS = ["orthodontist", "assistant", "front_desk", "practice_manager"];

export default function StaffInbox() {
  const [params, setParams] = useSearchParams();
  const scope = (params.get("scope") as "mine" | "all" | "overdue" | "closed") ?? "mine";
  const [selected, setSelected] = useState<string | null>(null);
  const { data, loading, error, reload } = useAsync<InboxData>(() => get(`/v1/cards?scope=${scope}`), [scope]);
  const { can } = useAuth();
  const toast = useToast();

  const act = async (card: Card, action: string, body: Record<string, unknown> = {}) => {
    try {
      await post(`/v1/cards/${card.id}/actions`, { action, ...body });
      toast.ok("Card updated.");
      setSelected(null);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Action failed.");
    }
  };

  const cards = data?.cards ?? [];

  return (
    <>
      <PageHead
        eyebrow={`Inbox · ${data?.role ?? "all roles"}`}
        title="Role inbox"
        lede="One queue per role. Every card carries its patient, the reason it exists, an owner, a deadline and a typed outcome — nothing closes on delivery alone."
        actions={
          <div className="row">
            <Button size="sm" variant={scope === "mine" ? "primary" : "default"} onClick={() => setParams({ scope: "mine" })}>
              My queue
            </Button>
            <Button size="sm" variant={scope === "all" ? "primary" : "default"} onClick={() => setParams({ scope: "all" })}>
              All open
            </Button>
            <Button size="sm" variant={scope === "overdue" ? "primary" : "default"} onClick={() => setParams({ scope: "overdue" })}>
              Overdue
            </Button>
            <Button size="sm" variant={scope === "closed" ? "primary" : "default"} onClick={() => setParams({ scope: "closed" })}>
              Closed
            </Button>
          </div>
        }
      />

      {error && <ErrorNote message={error} />}

      <div className="grid grid-4" style={{ marginBottom: 18 }}>
        <Kpi label="Available" value={data?.counts.available ?? "—"} foot="not yet acknowledged" />
        <Kpi label="In progress" value={data?.counts.active ?? "—"} foot="owned and being worked" />
        <Kpi label="Awaiting sign-off" value={data?.counts.awaiting_signoff ?? "—"} foot="doctor decision" />
        <Kpi label="Overdue" value={data?.counts.overdue ?? "—"} foot="deadline passed" tone={data?.counts.overdue ? "alert" : undefined} />
      </div>

      {loading && <Loading lines={5} />}

      {data && (
        <Panel
          title={
            <div className="row" style={{ gap: 10 }}>
              <InboxIcon size={16} />
              <h3>{scope === "closed" ? "Closed loops" : scope === "overdue" ? "Overdue loops" : "Open loops"}</h3>
              <span className="tiny">{cards.length} cards</span>
            </div>
          }
          flush
        >
          {cards.length === 0 ? (
            <div style={{ padding: 20 }}>
              <Empty title="Queue clear">Nothing is waiting on this role right now.</Empty>
            </div>
          ) : (
            <div>
              {cards.map((c) => {
                const due = dueLabel(c.due_at, c.is_overdue);
                return (
                  <div
                    key={c.id}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1.6fr 1fr auto",
                      gap: 16,
                      padding: "14px 18px",
                      borderBottom: "1px solid var(--line)",
                      alignItems: "center",
                      background: c.is_overdue ? "#fdf5f3" : undefined,
                    }}
                  >
                    <div>
                      <div className="row" style={{ gap: 8 }}>
                        <StateBadge value={c.priority} />
                        <span className="tiny">{c.type_label ?? titleCase(c.card_type)}</span>
                        {c.is_overdue && <Badge tone="danger" dot>overdue</Badge>}
                      </div>
                      <div className="strong" style={{ marginTop: 5 }}>{c.title}</div>
                      <div className="small muted">
                        {c.patient ? `${c.patient}${c.external_ref ? ` · ${c.external_ref}` : ""} — ` : ""}
                        {c.context}
                      </div>
                    </div>
                    <div className="small">
                      <div className="row" style={{ gap: 6 }}>
                        <StateBadge value={c.state} />
                      </div>
                      <div className="tiny" style={{ marginTop: 4 }}>
                        {due.text} · {c.owner_role?.replace(/_/g, " ")}
                      </div>
                    </div>
                    <div className="row" style={{ gap: 6 }}>
                      {c.state === "available" && (
                        <Button size="sm" onClick={() => void act(c, "acknowledge")}>Acknowledge</Button>
                      )}
                      {c.state === "acknowledged" && (
                        <Button size="sm" variant="primary" onClick={() => void act(c, "start")}>Start</Button>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => setSelected(c.id)}>Open</Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Panel>
      )}

      {selected && <CardDrawer cardId={selected} onClose={() => setSelected(null)} onChanged={() => { setSelected(null); void reload(); }} canAct={can("cards.act")} />}
    </>
  );
}

function CardDrawer({
  cardId,
  onClose,
  onChanged,
  canAct,
}: {
  cardId: string;
  onClose: () => void;
  onChanged: () => void;
  canAct: boolean;
}) {
  const { data, loading, error, reload } = useAsync<CardDetail>(() => get(`/v1/cards/${cardId}`), [cardId]);
  const toast = useToast();
  const [result, setResult] = useState("");
  const [note, setNote] = useState("");
  const [reassign, setReassign] = useState("");
  const [mode, setMode] = useState<"none" | "result" | "reassign" | "reschedule">("none");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (action: string, body: Record<string, unknown>) => {
    setBusy(true);
    try {
      await post(`/v1/cards/${cardId}/actions`, { action, ...body });
      toast.ok("Card updated.");
      onChanged();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Action failed.");
      void reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={data?.title ?? "Card"}
      open
      onClose={onClose}
      wide
      footer={
        canAct && data ? (
          <>
            {data.state === "available" && (
              <Button variant="primary" loading={busy} onClick={() => void run("acknowledge", {})}>Acknowledge</Button>
            )}
            {data.state === "acknowledged" && (
              <Button variant="primary" loading={busy} onClick={() => void run("start", {})}>Start work</Button>
            )}
            {data.state === "in_progress" && (
              <>
                <Button onClick={() => setMode("reassign")} icon={<UserRoundCog size={14} />}>Reassign</Button>
                <Button onClick={() => setMode("reschedule")} icon={<Clock size={14} />}>Reschedule</Button>
                <Button variant="primary" onClick={() => setMode("result")} icon={<CheckCircle2 size={14} />}>
                  Record outcome
                </Button>
              </>
            )}
            {data.state === "awaiting_signoff" && (
              <Button variant="primary" onClick={() => setMode("result")} icon={<CheckCircle2 size={14} />}>
                Sign off
              </Button>
            )}
            {data.state === "blocked" && (
              <Button variant="primary" loading={busy} onClick={() => void run("unblock", {})}>
                <RotateCcw size={14} /> Unblock
              </Button>
            )}
          </>
        ) : null
      }
    >
      {loading && <Loading lines={4} />}
      {error && <ErrorNote message={error} />}
      {data && (
        <>
          <div className="row wrap" style={{ gap: 8 }}>
            <StateBadge value={data.state} />
            <StateBadge value={data.priority} />
            <span className="tiny">{data.type_label ?? titleCase(data.card_type)}</span>
            {data.is_overdue && <Badge tone="danger" dot>overdue</Badge>}
          </div>

          <div className="note">{data.context || "No additional context recorded."}</div>

          <dl className="kv">
            <dt>Patient</dt>
            <dd>
              {data.patient_id ? (
                <Link to={`/staff/patients/${data.patient_id}/timeline`}>{data.patient ?? "Patient record"}</Link>
              ) : (
                "Practice-wide"
              )}
            </dd>
            <dt>Owner</dt>
            <dd>{data.owner_role?.replace(/_/g, " ") ?? "unassigned"}</dd>
            <dt>Due</dt>
            <dd>{data.due_at ? `${relative(data.due_at)} · ${new Date(data.due_at).toLocaleString()}` : "no deadline"}</dd>
            <dt>Source</dt>
            <dd>
              {data.source_type ? `${titleCase(data.source_type)}` : "manual"}
              {data.source_type === "problem_report" && data.source_id && (
                <Link to={`/staff/triage/${data.source_id}`} style={{ marginLeft: 8 }}>open report</Link>
              )}
            </dd>
            <dt>Outcome</dt>
            <dd>{data.result_code ? `${titleCase(data.result_code)} — ${data.result_note ?? ""}` : "not recorded"}</dd>
          </dl>

          {mode === "result" && (
            <div className="card" style={{ padding: 14 }}>
              <div className="stack">
                <Field label="Typed outcome" hint="Only the outcomes defined for this card type are accepted.">
                  <select className="select" value={result} onChange={(e) => setResult(e.target.value)}>
                    <option value="">Choose an outcome…</option>
                    {data.allowed_results.map((r) => (
                      <option key={r} value={r}>{titleCase(r)}</option>
                    ))}
                  </select>
                </Field>
                <Field label="Note for the record">
                  <textarea className="textarea" value={note} onChange={(e) => setNote(e.target.value)} placeholder="What was done, and what the family was told" />
                </Field>
                <div className="row">
                  <Button variant="ghost" size="sm" onClick={() => setMode("none")}>Cancel</Button>
                  <Button
                    variant="primary"
                    size="sm"
                    loading={busy}
                    style={{ marginLeft: "auto" }}
                    onClick={() => void run("submit_result", { result_code: result, note })}
                    disabled={!result || note.trim().length < 3}
                  >
                    Record outcome
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => void run("close", { note: note || "Closed after review" })}
                  >
                    Close loop
                  </Button>
                </div>
              </div>
            </div>
          )}

          {mode === "reassign" && (
            <div className="card" style={{ padding: 14 }}>
              <div className="stack">
                <Field label="Reassign to role">
                  <select className="select" value={reassign} onChange={(e) => setReassign(e.target.value)}>
                    <option value="">Choose a role…</option>
                    {ROLE_OPTIONS.map((r) => <option key={r} value={r}>{titleCase(r)}</option>)}
                  </select>
                </Field>
                <div className="row">
                  <Button variant="ghost" size="sm" onClick={() => setMode("none")}>Cancel</Button>
                  <Button
                    variant="primary"
                    size="sm"
                    style={{ marginLeft: "auto" }}
                    disabled={!reassign}
                    loading={busy}
                    onClick={() => void run("reassign", { reassign_role: reassign })}
                  >
                    Reassign
                  </Button>
                </div>
              </div>
            </div>
          )}

          {mode === "reschedule" && (
            <div className="card" style={{ padding: 14 }}>
              <div className="stack">
                <Field label="New deadline">
                  <input className="input" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} />
                </Field>
                <div className="row">
                  <Button variant="ghost" size="sm" onClick={() => setMode("none")}>Cancel</Button>
                  <Button
                    variant="primary"
                    size="sm"
                    style={{ marginLeft: "auto" }}
                    disabled={!due}
                    loading={busy}
                    onClick={() => void run("reschedule", { due_at: new Date(due).toISOString() })}
                  >
                    Set deadline
                  </Button>
                </div>
              </div>
            </div>
          )}

          <div>
            <div className="section-label">Activity</div>
            <div className="timeline">
              {data.events.map((e, i) => (
                <div className="timeline-item" key={i}>
                  <div className="timeline-when">{relative(e.at)}</div>
                  <div className="timeline-rail"><span className="timeline-dot" /></div>
                  <div className="timeline-body">
                    <div className="t">{titleCase(e.action)} {e.from_state && e.to_state ? `· ${e.from_state.replace(/_/g, " ")} → ${e.to_state.replace(/_/g, " ")}` : ""}</div>
                    <div className="m">{e.actor ?? "system"}{e.note ? ` — ${e.note}` : ""}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {!canAct && <InfoNote tone="warn">Your role can read this card but cannot change its state.</InfoNote>}
        </>
      )}
    </Modal>
  );
}
