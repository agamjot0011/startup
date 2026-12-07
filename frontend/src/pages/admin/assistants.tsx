import { useState } from "react";
import { BookOpen, GraduationCap, RefreshCw, UserCheck } from "lucide-react";
import { get, post, put } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import {
  Badge,
  Bar,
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

type Protocol = {
  id: string;
  card_type: string;
  title: string;
  version: number;
  body: string;
  state: string;
  required_for_roles: string[];
  active: boolean;
};

type Member = {
  membership_id: string;
  full_name: string;
  email: string;
  title: string;
  training_complete: boolean;
  member_since: string;
  independent_total: number;
  card_types: {
    card_type: string;
    independent_closes: number;
    reassigned_away: number;
    days_to_independent: number | null;
    first_independent_at: string | null;
  }[];
};

type Matrix = { members: Member[]; target: number; definition_version: string };

const CARD_TYPES = ["chair_prep", "patient_outreach", "clinical_review", "booking", "promise_followup", "brief_signoff"];

export default function Assistants() {
  const toast = useToast();
  const protocols = useAsync<{ protocols: Protocol[] }>(() => get("/v1/admin/protocols"), []);
  const matrix = useAsync<Matrix>(() => get("/v1/admin/competency"), []);
  const content = useAsync<{ items: { id: string; title: string; slug: string; kind: string }[] }>(
    () => get("/v1/admin/content"),
    [],
  );
  const [attaching, setAttaching] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const recompute = async () => {
    setBusy(true);
    try {
      const r = await post<{ memberships_updated: number }>("/v1/admin/competency/recompute");
      toast.ok(`Recomputed ${r.memberships_updated} membership record(s) from card history.`);
      void matrix.reload();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not recompute.");
    } finally {
      setBusy(false);
    }
  };

  const m = matrix.data;
  const ready = (m?.members ?? []).filter((x) => x.training_complete).length;

  return (
    <>
      <PageHead
        eyebrow="New-Assistant mode"
        title="Protocol at the chair, competence on the record"
        lede="A new hire sees the practice's own steps on every card from day one. Time to independent work is counted from card history — not from a manager ticking a box — so a raise has evidence behind it."
        actions={
          <Button variant="ghost" icon={<RefreshCw size={14} />} loading={busy} onClick={recompute}>
            Recompute from cards
          </Button>
        }
      />

      {protocols.error && <ErrorNote message={protocols.error} />}
      {matrix.error && <ErrorNote message={matrix.error} />}

      {m && (
        <div className="grid grid-3" style={{ marginBottom: 16 }}>
          <Kpi label="Staff tracked" value={m.members.length} foot="members with card history" />
          <Kpi label="Cleared to work unsupervised" value={ready} tone="accent" foot={`${m.target}+ independent closes`} />
          <Kpi label="Definition" value={m.definition_version.replace(/-v\d+$/, "")} small foot={m.definition_version} />
        </div>
      )}

      <div className="grid grid-2" style={{ marginBottom: 16 }}>
        <Panel title="Attached protocols" right={<Badge tone="teal">{protocols.data?.protocols.length ?? 0}</Badge>} flush>
          {protocols.data && protocols.data.protocols.length === 0 && (
            <Empty title="No protocols attached">Attach an approved instruction to a card type so new staff see it inline.</Empty>
          )}
          {protocols.data && protocols.data.protocols.length > 0 && (
            <table className="table">
              <thead>
                <tr><th>Card type</th><th>Protocol</th><th>Roles</th><th></th></tr>
              </thead>
              <tbody>
                {protocols.data.protocols.map((p) => (
                  <tr key={p.id}>
                    <td><strong style={{ textTransform: "capitalize" }}>{p.card_type.replace(/_/g, " ")}</strong></td>
                    <td>
                      {p.title} <span className="muted small">v{p.version}</span>
                    </td>
                    <td className="small muted">{p.required_for_roles.join(", ")}</td>
                    <td style={{ textAlign: "right" }}>
                      <Button size="sm" variant="ghost" onClick={() => setAttaching(p.card_type)}>Replace</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="card-body" style={{ borderTop: "1px solid var(--line)" }}>
            <div className="row wrap" style={{ gap: 8 }}>
              {CARD_TYPES.filter((t) => !(protocols.data?.protocols ?? []).some((p) => p.card_type === t)).map((t) => (
                <Button key={t} size="sm" variant="ghost" icon={<BookOpen size={13} />} onClick={() => setAttaching(t)}>
                  Attach to {t.replace(/_/g, " ")}
                </Button>
              ))}
            </div>
          </div>
        </Panel>

        <Panel title="How independent is counted">
          <div className="stack" style={{ gap: 10 }}>
            <InfoNote>
              A close counts only when the assignee closed it, with a typed outcome that is not an escalation, and with
              no reassignment or block along the way. All four conditions come from the card's own event history.
            </InfoNote>
            <ul className="small muted" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
              <li>Reassigned cards never count.</li>
              <li>Blocked cards never count.</li>
              <li><code>escalated_to_doctor</code> never counts.</li>
              <li>Changing the threshold does not rewrite history.</li>
            </ul>
          </div>
        </Panel>
      </div>

      <Panel title="Competency by member" flush>
        {matrix.loading && !m && <Loading lines={4} />}
        {m && m.members.length === 0 && (
          <Empty title="No competency records yet">
            Close a few cards, then recompute. Records are derived, never typed in.
          </Empty>
        )}
        {m && m.members.length > 0 && (
          <div style={{ padding: 8 }}>
            {m.members.map((member) => (
              <div key={member.membership_id} className="card" style={{ margin: 10, padding: 16 }}>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
                  <div className="row" style={{ gap: 10 }}>
                    <span className="avatar" style={{ width: 30, height: 30, fontSize: 12 }}>
                      {member.full_name.split(" ").map((s) => s[0]).slice(0, 2).join("")}
                    </span>
                    <div>
                      <strong>{member.full_name}</strong>
                      <div className="tiny muted">{member.title ?? member.email}</div>
                    </div>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <Badge tone={member.training_complete ? "teal" : "gold"} dot>
                      {member.training_complete ? "cleared" : "in training"}
                    </Badge>
                    <Badge tone="neutral">{member.independent_total} independent</Badge>
                  </div>
                </div>

                <div className="grid grid-3" style={{ gap: 10 }}>
                  {member.card_types.map((ct) => (
                    <div key={ct.card_type} style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 10 }}>
                      <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                        <span className="tiny" style={{ textTransform: "capitalize" }}>
                          {ct.card_type.replace(/_/g, " ")}
                        </span>
                        <strong className="small">{ct.independent_closes}</strong>
                      </div>
                      <Bar value={ct.independent_closes} max={m.target} />
                      <div className="tiny muted" style={{ marginTop: 6 }}>
                        {ct.days_to_independent !== null
                          ? `${ct.days_to_independent} days to first independent`
                          : "not yet independent"}
                        {ct.reassigned_away > 0 && ` · ${ct.reassigned_away} reassigned`}
                      </div>
                    </div>
                  ))}
                </div>

                {member.card_types.length === 0 && (
                  <div className="muted small">No closed cards yet.</div>
                )}
              </div>
            ))}
          </div>
        )}
      </Panel>

      <AttachModal
        cardType={attaching}
        items={content.data?.items ?? []}
        onClose={() => setAttaching(null)}
        onDone={() => {
          setAttaching(null);
          void protocols.reload();
          toast.ok("Protocol attached.");
        }}
      />
    </>
  );
}

function AttachModal({
  cardType,
  items,
  onClose,
  onDone,
}: {
  cardType: string | null;
  items: { id: string; title: string; slug: string; kind: string }[];
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [contentId, setContentId] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!contentId || !cardType) return;
    setBusy(true);
    try {
      await put(`/v1/admin/protocols/${cardType}`, { content_id: contentId, roles: ["assistant"] });
      onDone();
    } catch (e) {
      toast.err(e instanceof Error ? e.message : "Could not attach.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={cardType ? `Protocol for ${cardType.replace(/_/g, " ")}` : "Attach protocol"}
      open={!!cardType}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="dark" loading={busy} icon={<GraduationCap size={14} />} onClick={submit}>
            Attach
          </Button>
        </>
      }
    >
      <div className="stack" style={{ gap: 14 }}>
        <Field label="Approved content" hint="Only an active version can be attached">
          <select className="input" value={contentId} onChange={(e) => setContentId(e.target.value)}>
            <option value="">Choose an instruction…</option>
            {items.map((i) => (
              <option key={i.id} value={i.id}>{i.title} · {i.slug}</option>
            ))}
          </select>
        </Field>
        <InfoNote>
          <UserCheck size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
          An assistant working this card type will see the text inline, at the version attached here.
        </InfoNote>
      </div>
    </Modal>
  );
}
