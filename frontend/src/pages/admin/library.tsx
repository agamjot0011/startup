import { useEffect, useState } from "react";
import { CheckCircle2, FilePlus2, PlayCircle, ShieldCheck, Sparkles } from "lucide-react";
import { get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDateTime, relative, titleCase } from "../../lib/format";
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

/* -------------------------------------------------------------------- rules */
type RuleVersion = {
  id: string;
  version: number;
  state: string;
  checksum: string;
  tests_passed: boolean;
  author: string | null;
  approver: string | null;
  approved_at: string | null;
  activated_at: string | null;
  definition: { rules: { id: string; when: { all: unknown[] }; then: Record<string, unknown> }[]; default: Record<string, unknown>; version: number };
};

type RulesData = {
  rule_sets: { id: string; name: string; versions: RuleVersion[] }[];
  allowed_facts: string[];
  allowed_operators: string[];
  default_definition: RuleVersion["definition"];
};

export function Rules() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<RulesData>(() => get("/v1/admin/rules"), []);
  const [draftOpen, setDraftOpen] = useState(false);
  const [draftSet, setDraftSet] = useState<string>("");
  const [json, setJson] = useState("");
  const [busy, setBusy] = useState(false);
  const [simulation, setSimulation] = useState<{ passed: boolean; results: { facts: Record<string, unknown>; route: Record<string, unknown> }[] } | null>(null);

  useEffect(() => {
    if (data && !json) setJson(JSON.stringify(data.default_definition, null, 2));
  }, [data, json]);

  const activeSet = data?.rule_sets[0];

  const act = async (versionId: string, action: string) => {
    setBusy(true);
    try {
      await post(`/v1/admin/rules/versions/${versionId}/${action}`, {});
      toast.ok(`Rule version ${action}d.`);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Rule action failed.");
    } finally {
      setBusy(false);
    }
  };

  const simulate = async (versionId: string) => {
    setBusy(true);
    try {
      const res = await post<{ passed: boolean; results: { facts: Record<string, unknown>; route: Record<string, unknown> }[] }>(
        `/v1/admin/rules/versions/${versionId}/simulate`,
      );
      setSimulation(res);
      toast.ok(res.passed ? "Golden routes pass." : "Some routes failed validation.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Simulation failed.");
    } finally {
      setBusy(false);
    }
  };

  const createVersion = async () => {
    setBusy(true);
    try {
      const parsed = JSON.parse(json);
      await post(`/v1/admin/rules/${draftSet}/versions`, { definition: parsed });
      toast.ok("Draft version created.");
      setDraftOpen(false);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not create the version (invalid JSON?).");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Governed automation"
        title="Routing rules"
        lede="Deterministic, versioned and approved by a clinician. Same facts always produce the same route — and no rule can decide clinical urgency."
        actions={
          activeSet ? (
            <Button
              variant="primary"
              icon={<FilePlus2 size={15} />}
              onClick={() => {
                setDraftSet(activeSet.id);
                setDraftOpen(true);
              }}
            >
              New draft version
            </Button>
          ) : null
        }
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            {data.rule_sets.length === 0 && <Empty title="No rule set yet">Create the baseline response profile to route reports.</Empty>}
            {data.rule_sets.map((set) => (
              <Panel key={set.id} title={set.name} right={<span className="tiny">{set.versions.length} versions</span>} flush>
                {set.versions.map((v) => (
                  <div key={v.id} style={{ padding: "14px 18px", borderBottom: "1px solid var(--line)" }}>
                    <div className="row" style={{ gap: 8 }}>
                      <span className="strong">Version {v.version}</span>
                      <StateBadge value={v.state} />
                      {v.tests_passed ? <Badge tone="teal" dot>tests pass</Badge> : <Badge tone="gold">untested</Badge>}
                      <span className="spacer" />
                      <span className="tiny mono">{v.checksum}</span>
                    </div>
                    <div className="tiny" style={{ marginTop: 4 }}>
                      {v.author ? `author ${v.author}` : ""}
                      {v.approver ? ` · approved by ${v.approver} ${v.approved_at ? relative(v.approved_at) : ""}` : ""}
                      {v.activated_at ? ` · active ${relative(v.activated_at)}` : ""}
                    </div>
                    <div className="row wrap" style={{ gap: 6, marginTop: 9 }}>
                      <Button size="sm" variant="ghost" icon={<PlayCircle size={13} />} loading={busy} onClick={() => void simulate(v.id)}>
                        Run golden routes
                      </Button>
                      {v.state === "draft" && (
                        <Button size="sm" onClick={() => void act(v.id, "submit")} disabled={!v.tests_passed}>Submit for review</Button>
                      )}
                      {v.state === "in_review" && (
                        <Button size="sm" variant="primary" onClick={() => void act(v.id, "approve")} icon={<ShieldCheck size={13} />}>Approve</Button>
                      )}
                      {v.state === "approved" && (
                        <Button size="sm" variant="primary" onClick={() => void act(v.id, "activate")} icon={<CheckCircle2 size={13} />}>Activate</Button>
                      )}
                      {v.state === "active" && (
                        <Button size="sm" variant="ghost" onClick={() => void act(v.id, "retire")}>Retire</Button>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => { setJson(JSON.stringify(v.definition, null, 2)); setDraftSet(set.id); setDraftOpen(true); }}>
                        Edit as draft
                      </Button>
                    </div>
                  </div>
                ))}
              </Panel>
            ))}
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Why this is safe">
              <div className="stack small muted">
                <p>A version is immutable once written. Editing creates a new version, so the approved text and the running text can never drift apart.</p>
                <p>The author cannot approve their own version, and a practice orthodontist must approve before activation.</p>
                <p>Golden-route tests must pass before submission.</p>
              </div>
            </Panel>
            <Panel title="Permitted vocabulary" flush>
              <div style={{ padding: 16 }} className="stack small">
                <div>
                  <div className="tiny">Facts</div>
                  <div className="pill-row" style={{ marginTop: 5 }}>
                    {data.allowed_facts.map((f) => <span key={f} className="pill mono">{f}</span>)}
                  </div>
                </div>
                <div>
                  <div className="tiny">Operators</div>
                  <div className="pill-row" style={{ marginTop: 5 }}>
                    {data.allowed_operators.map((o) => <span key={o} className="pill mono">{o}</span>)}
                  </div>
                </div>
              </div>
            </Panel>
          </div>
        </div>
      )}

      <Modal
        title="Draft a rule version"
        open={draftOpen}
        onClose={() => setDraftOpen(false)}
        wide
        footer={
          <>
            <Button variant="ghost" onClick={() => setDraftOpen(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={createVersion}>Create draft</Button>
          </>
        }
      >
        <InfoNote>Only the permitted facts and operators are accepted. Anything else is rejected at creation.</InfoNote>
        <textarea
          className="textarea mono"
          style={{ minHeight: 380, fontSize: 12.5 }}
          value={json}
          onChange={(e) => setJson(e.target.value)}
          spellCheck={false}
        />
      </Modal>

      <Modal title="Golden route simulation" open={Boolean(simulation)} onClose={() => setSimulation(null)} wide>
        {simulation && (
          <div className="stack">
            <Badge tone={simulation.passed ? "teal" : "danger"} dot>
              {simulation.passed ? "Deterministic and valid" : "Failed"}
            </Badge>
            <table className="table">
              <thead><tr><th>Facts</th><th>Route</th></tr></thead>
              <tbody>
                {simulation.results.map((r, i) => (
                  <tr key={i}>
                    <td className="small mono">{JSON.stringify(r.facts)}</td>
                    <td className="small">
                      <Badge tone="neutral">{String(r.route.rule_id)}</Badge>{" "}
                      {String(r.route.urgency)} · {String((r.route.roles as string[])?.join(", "))} · {String(r.route.sla_minutes)}m
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------------ content */
type Version = {
  id: string;
  version: number;
  state: string;
  checksum: string;
  body: string;
  author: string | null;
  approver: string | null;
  approved_at: string | null;
  activated_at: string | null;
  withdrawn_at: string | null;
  withdrawal_reason: string | null;
};

type Item = { id: string; slug: string; title: string; kind: string; versions: Version[] };
type ContentData = { items: Item[] };

export function ContentLibrary() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<ContentData>(() => get("/v1/admin/content"), []);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ slug: "", title: "", body: "", kind: "instruction" });
  const [busy, setBusy] = useState(false);
  const [newVersionFor, setNewVersionFor] = useState<Item | null>(null);
  const [newBody, setNewBody] = useState("");
  const [withdrawFor, setWithdrawFor] = useState<Version | null>(null);
  const [reason, setReason] = useState("");

  const act = async (versionId: string, action: string, body: Record<string, unknown> = {}) => {
    try {
      await post(`/v1/admin/content/versions/${versionId}/${action}`, body);
      toast.ok(`Content ${action}d.`);
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Content action failed.");
    }
  };

  const createItem = async () => {
    setBusy(true);
    try {
      await post("/v1/admin/content/items", form);
      toast.ok("Content item created as a draft.");
      setOpen(false);
      setForm({ slug: "", title: "", body: "", kind: "instruction" });
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not create the item.");
    } finally {
      setBusy(false);
    }
  };

  const addVersion = async () => {
    if (!newVersionFor) return;
    setBusy(true);
    try {
      await post(`/v1/admin/content/items/${newVersionFor.id}/versions`, { body: newBody });
      toast.ok("Draft version created.");
      setNewVersionFor(null);
      setNewBody("");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not create the version.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Approved language"
        title="Content library"
        lede="Families only ever receive approved words. Editing approved content creates a new version; safety withdrawal is immediate and permanent in the record."
        actions={<Button variant="primary" icon={<Sparkles size={15} />} onClick={() => setOpen(true)}>New instruction</Button>}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="stack" style={{ gap: 16 }}>
          {data.items.length === 0 && <Empty title="Library empty">Add the instructions your team sends most often.</Empty>}
          {data.items.map((item) => (
            <Panel
              key={item.id}
              title={
                <div>
                  <h3>{item.title}</h3>
                  <div className="tiny mono">{item.slug} · {item.versions.length} versions</div>
                </div>
              }
              right={
                <Button size="sm" variant="ghost" onClick={() => { setNewVersionFor(item); setNewBody(item.versions[0]?.body ?? ""); }}>
                  New version
                </Button>
              }
            >
              <div className="stack" style={{ gap: 10 }}>
                {item.versions.map((v) => (
                  <div key={v.id} style={{ border: "1px solid var(--line)", borderRadius: 10, padding: 12 }}>
                    <div className="row" style={{ gap: 8 }}>
                      <span className="mono small">v{v.version}</span>
                      <StateBadge value={v.state} />
                      <span className="spacer" />
                      <span className="tiny mono">{v.checksum}</span>
                    </div>
                    <p className="small" style={{ marginTop: 6, color: v.state === "withdrawn" ? "var(--danger)" : undefined }}>{v.body}</p>
                    <div className="row wrap" style={{ gap: 6, marginTop: 8 }}>
                      {v.state === "draft" && <Button size="sm" onClick={() => void act(v.id, "submit")}>Submit for review</Button>}
                      {v.state === "in_review" && <Button size="sm" variant="primary" onClick={() => void act(v.id, "approve")}>Approve</Button>}
                      {v.state === "approved" && <Button size="sm" variant="primary" onClick={() => void act(v.id, "activate")}>Activate</Button>}
                      {v.state === "active" && (
                        <>
                          <Badge tone="teal" dot>live</Badge>
                          <Button size="sm" variant="ghost" onClick={() => void act(v.id, "retire")}>Retire</Button>
                          <Button size="sm" variant="ghost" onClick={() => setWithdrawFor(v)}>Safety withdraw</Button>
                        </>
                      )}
                      {v.approver && <span className="tiny">approved by {v.approver}</span>}
                      {v.withdrawn_at && <span className="tiny" style={{ color: "var(--danger)" }}>{v.withdrawal_reason}</span>}
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
          ))}
        </div>
      )}

      <Modal
        title="New instruction"
        open={open}
        onClose={() => setOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={createItem}>Create draft</Button>
          </>
        }
      >
        <div className="stack">
          <Field label="Title">
            <input className="input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </Field>
          <Field label="Slug" hint="Lowercase letters, numbers and hyphens.">
            <input className="input mono" value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "-") })} />
          </Field>
          <Field label="Body">
            <textarea className="textarea" style={{ minHeight: 140 }} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
          </Field>
        </div>
      </Modal>

      <Modal
        title={newVersionFor ? `New version · ${newVersionFor.title}` : "New version"}
        open={Boolean(newVersionFor)}
        onClose={() => setNewVersionFor(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setNewVersionFor(null)}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={addVersion} disabled={newBody.trim().length < 10}>Create draft</Button>
          </>
        }
      >
        <Field label="Body">
          <textarea className="textarea" style={{ minHeight: 160 }} value={newBody} onChange={(e) => setNewBody(e.target.value)} />
        </Field>
      </Modal>

      <Modal
        title="Safety withdrawal"
        open={Boolean(withdrawFor)}
        onClose={() => setWithdrawFor(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setWithdrawFor(null)}>Cancel</Button>
            <Button
              variant="danger"
              onClick={async () => {
                if (!withdrawFor) return;
                await act(withdrawFor.id, "withdraw", { note: reason });
                setWithdrawFor(null);
                setReason("");
              }}
            >
              Withdraw now
            </Button>
          </>
        }
      >
        <div className="stack">
          <InfoNote tone="warn">Withdrawal removes the content from use immediately. The version stays in the record with your reason.</InfoNote>
          <Field label="Reason">
            <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Clinical advice superseded — unsafe wording" />
          </Field>
        </div>
      </Modal>
    </>
  );
}
