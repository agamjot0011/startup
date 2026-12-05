import { useState } from "react";
import { Check, Copy, Mail, ShieldCheck, UserRoundPlus } from "lucide-react";
import { get, patch, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { useAuth } from "../../lib/auth";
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

type Member = {
  membership_id: string;
  name: string;
  email: string;
  status: string;
  title: string | null;
  roles: string[];
  on_call: boolean;
  training_complete: boolean;
  mfa_enabled: boolean;
  last_login_at: string | null;
};

type WorkforceData = {
  members: Member[];
  invitations: { id: string; email: string; role: string; kind: string; expires_at: string; created_at: string; invited_by: string | null }[];
  can_manage: boolean;
};

const ROLES = ["orthodontist", "assistant", "front_desk", "practice_manager"];

export function Workforce() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<WorkforceData>(() => get("/v1/admin/workforce"), []);
  const [open, setOpen] = useState(false);
  const [invite, setInvite] = useState({ email: "", role: "assistant", full_name: "" });
  const [inviteLink, setInviteLink] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState<Member | null>(null);
  const [editRoles, setEditRoles] = useState<string[]>([]);

  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await post<{ activation_path: string }>("/v1/admin/workforce/invitations", invite);
      setInviteLink(res.activation_path);
      toast.ok("Invitation created.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Invitation failed.");
    } finally {
      setBusy(false);
    }
  };

  const update = async (member: Member, body: Record<string, unknown>) => {
    try {
      await patch(`/v1/admin/workforce/${member.membership_id}`, body);
      toast.ok("Member updated.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Update failed.");
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Administration"
        title="Workforce"
        lede="Invitation-only accounts, explicit roles, training state and termination that revokes sessions immediately."
        actions={data?.can_manage ? <Button variant="primary" icon={<UserRoundPlus size={15} />} onClick={() => setOpen(true)}>Invite staff</Button> : null}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="split">
          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Members" flush>
              <table className="table">
                <thead><tr><th>Person</th><th>Roles</th><th>Status</th><th>Security</th><th /></tr></thead>
                <tbody>
                  {data.members.map((m) => (
                    <tr key={m.membership_id}>
                      <td>
                        <div className="strong">{m.name}</div>
                        <div className="tiny">{m.email} · {m.title ?? "—"}</div>
                        <div className="tiny">{m.last_login_at ? `last seen ${relative(m.last_login_at)}` : "never signed in"}</div>
                      </td>
                      <td>
                        <div className="pill-row">
                          {m.roles.map((r) => <Badge key={r} tone="neutral">{titleCase(r)}</Badge>)}
                        </div>
                        {m.on_call && <div className="tiny" style={{ marginTop: 4 }}>on call</div>}
                      </td>
                      <td><StateBadge value={m.status} /></td>
                      <td className="small">
                        {m.mfa_enabled ? <Badge tone="teal" dot>MFA</Badge> : <Badge tone="gold">no MFA</Badge>}
                        <div className="tiny" style={{ marginTop: 4 }}>{m.training_complete ? "trained" : "training pending"}</div>
                      </td>
                      <td>
                        <div className="row" style={{ gap: 4, justifyContent: "flex-end" }}>
                          {data.can_manage && (
                            <>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => {
                                  setEdit(m);
                                  setEditRoles(m.roles);
                                }}
                              >
                                Roles
                              </Button>
                              {m.status === "active" ? (
                                <Button size="sm" variant="ghost" onClick={() => void update(m, { status: "suspended" })}>Suspend</Button>
                              ) : (
                                <Button size="sm" variant="ghost" onClick={() => void update(m, { status: "active" })}>Reactivate</Button>
                              )}
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          </div>

          <div className="stack" style={{ gap: 16 }}>
            <Panel title="Pending invitations" flush>
              {data.invitations.length === 0 && <div style={{ padding: 16 }}><span className="small muted">No outstanding invitations.</span></div>}
              {data.invitations.map((i) => (
                <div key={i.id} style={{ padding: "11px 16px", borderBottom: "1px solid var(--line)" }}>
                  <div className="row"><Mail size={13} className="muted" /><span className="small">{i.email}</span></div>
                  <div className="tiny">{titleCase(i.role)} · expires {relative(i.expires_at)} · invited by {i.invited_by ?? "—"}</div>
                </div>
              ))}
            </Panel>
            <Panel title="Access model">
              <div className="stack small muted">
                <div className="row"><ShieldCheck size={14} /> Roles are additive and enforced server-side.</div>
                <div className="row"><ShieldCheck size={14} /> Termination revokes every live session.</div>
                <div className="row"><ShieldCheck size={14} /> Front desk never receives clinical detail.</div>
              </div>
            </Panel>
            <SecurityPanel />
          </div>
        </div>
      )}

      <Modal
        title="Invite a staff member"
        open={open}
        onClose={() => {
          setOpen(false);
          setInviteLink(null);
          setInvite({ email: "", role: "assistant", full_name: "" });
        }}
        footer={
          <>
            <Button variant="ghost" onClick={() => { setOpen(false); setInviteLink(null); }}>Close</Button>
            {!inviteLink && <Button variant="primary" loading={busy} onClick={(e) => void send(e as unknown as React.FormEvent)}>Create invitation</Button>}
          </>
        }
      >
        {inviteLink ? (
          <div className="stack">
            <InfoNote>Send this single-use link to the staff member. It expires in seven days and creates no authority on its own.</InfoNote>
            <div className="row">
              <input className="input mono" readOnly value={`${window.location.origin}${inviteLink}`} onFocus={(e) => e.currentTarget.select()} />
              <Button size="sm" icon={<Copy size={14} />} onClick={() => void navigator.clipboard.writeText(`${window.location.origin}${inviteLink}`)}>Copy</Button>
            </div>
          </div>
        ) : (
          <form onSubmit={send} className="stack">
            <Field label="Work email">
              <input className="input" type="email" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} required />
            </Field>
            <Field label="Full name">
              <input className="input" value={invite.full_name} onChange={(e) => setInvite({ ...invite, full_name: e.target.value })} />
            </Field>
            <Field label="Role">
              <select className="select" value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}>
                {ROLES.map((r) => <option key={r} value={r}>{titleCase(r)}</option>)}
              </select>
            </Field>
          </form>
        )}
      </Modal>

      <Modal
        title={edit ? `Roles · ${edit.name}` : "Roles"}
        open={Boolean(edit)}
        onClose={() => setEdit(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
            <Button
              variant="primary"
              onClick={async () => {
                if (!edit) return;
                await update(edit, { roles: editRoles });
                setEdit(null);
              }}
            >
              Save roles
            </Button>
          </>
        }
      >
        <div className="stack">
          {ROLES.map((r) => (
            <label key={r} className="row small" style={{ gap: 8 }}>
              <input
                type="checkbox"
                checked={editRoles.includes(r)}
                onChange={(e) =>
                  setEditRoles((prev) => (e.target.checked ? [...prev, r] : prev.filter((x) => x !== r)))
                }
              />
              {titleCase(r)}
            </label>
          ))}
        </div>
      </Modal>
    </>
  );
}

/* ------------------------------------------------------------ security panel */
function SecurityPanel() {
  const { session, refresh } = useAuth();
  const toast = useToast();
  const [secret, setSecret] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const enrolled = session?.user.mfa_enabled;

  const start = async () => {
    setBusy(true);
    try {
      const res = await post<{ secret: string; otpauth_uri: string }>("/v1/auth/mfa/enroll");
      setSecret(res);
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Could not start enrolment.");
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    setBusy(true);
    try {
      await post("/v1/auth/mfa/confirm", { code });
      toast.ok("MFA enrolled. Next sign-in will ask for a code.");
      setSecret(null);
      setCode("");
      await refresh();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "That code was not accepted.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel
      title="Your security"
      right={enrolled ? <Badge tone="teal" dot>MFA enrolled</Badge> : <Badge tone="gold">MFA not enrolled</Badge>}
    >
      {enrolled ? (
        <div className="stack small muted">
          <p>Sign-in requires a six-digit code from your authenticator app. Sessions expire after 12 hours, or after an hour of inactivity.</p>
        </div>
      ) : secret ? (
        <div className="stack">
          <InfoNote tone="warn">Add this secret to your authenticator app, then enter the current code to finish.</InfoNote>
          <div className="mono small" style={{ wordBreak: "break-all", background: "#f4f1ea", padding: 10, borderRadius: 8 }}>
            {secret.secret}
          </div>
          <input className="input" readOnly value={secret.otpauth_uri} onFocus={(e) => e.currentTarget.select()} />
          <div className="row">
            <input
              className="input mono"
              placeholder="000000"
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            />
            <Button variant="primary" loading={busy} onClick={confirm} disabled={code.length !== 6}>
              Confirm
            </Button>
          </div>
        </div>
      ) : (
        <div className="stack">
          <p className="small muted">
            Enrol an authenticator app so this account cannot be used with a password alone. You can do this at any time.
          </p>
          <Button variant="primary" loading={busy} onClick={start} icon={<ShieldCheck size={14} />}>
            Enrol MFA
          </Button>
        </div>
      )}
    </Panel>
  );
}

/* ------------------------------------------------------------ proxy/consent */
type ProxyData = {
  links: {
    id: string;
    patient: string;
    patient_id: string;
    guardian: string;
    email: string;
    relationship: string;
    scope: string;
    status: string;
    verified_at: string | null;
  }[];
  consents: {
    id: string;
    patient: string | null;
    user_email: string | null;
    purpose: string;
    version: string;
    decision: string;
    channel: string;
    granted_at: string;
    withdrawn_at: string | null;
  }[];
  pending_count: number;
};

export function ProxyConsent() {
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<ProxyData>(() => get("/v1/admin/proxy-and-consent"), []);

  const act = async (id: string, action: "verify" | "revoke") => {
    try {
      await post(`/v1/admin/proxy/${id}/${action}`);
      toast.ok(action === "verify" ? "Relationship verified." : "Access revoked and sessions ended.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Action failed.");
    }
  };

  return (
    <>
      <PageHead
        eyebrow="Administration"
        title="Proxy and consent"
        lede="A guardian relationship is only real once the practice verifies it. Imports never create authority."
        actions={data ? <Badge tone={data.pending_count ? "gold" : "teal"} dot>{data.pending_count} pending verification</Badge> : null}
      />
      {error && <ErrorNote message={error} />}
      {loading && <Loading lines={4} />}

      {data && (
        <div className="split">
          <Panel title="Guardian relationships" flush>
            <table className="table">
              <thead><tr><th>Patient</th><th>Guardian</th><th>Scope</th><th>Status</th><th /></tr></thead>
              <tbody>
                {data.links.map((l) => (
                  <tr key={l.id}>
                    <td className="strong small">{l.patient}</td>
                    <td className="small">
                      {l.guardian}
                      <div className="tiny">{l.email} · {l.relationship}</div>
                    </td>
                    <td className="small">{l.scope.replace(/_/g, " ")}</td>
                    <td>
                      <StateBadge value={l.status} />
                      {l.verified_at && <div className="tiny">{relative(l.verified_at)}</div>}
                    </td>
                    <td>
                      <div className="row" style={{ gap: 4, justifyContent: "flex-end" }}>
                        {l.status !== "verified" && (
                          <Button size="sm" variant="primary" onClick={() => void act(l.id, "verify")} icon={<Check size={13} />}>Verify</Button>
                        )}
                        {l.status === "verified" && (
                          <Button size="sm" variant="ghost" onClick={() => void act(l.id, "revoke")}>Revoke</Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {data.links.length === 0 && <tr><td colSpan={5}><span className="small muted">No guardian links.</span></td></tr>}
              </tbody>
            </table>
          </Panel>

          <Panel title="Consent register" flush>
            {data.consents.length === 0 && <div style={{ padding: 16 }}><span className="small muted">No consent records.</span></div>}
            {data.consents.map((c) => (
              <div key={c.id} style={{ padding: "11px 16px", borderBottom: "1px solid var(--line)" }}>
                <div className="row">
                  <span className="small">{c.purpose.replace(/_/g, " ")}</span>
                  <span className="spacer" />
                  <StateBadge value={c.decision} />
                </div>
                <div className="tiny">
                  {c.patient ?? "—"} · {c.user_email ?? "—"} · v{c.version} · {c.channel} · {relative(c.granted_at)}
                  {c.withdrawn_at ? ` · withdrawn ${relative(c.withdrawn_at)}` : ""}
                </div>
              </div>
            ))}
          </Panel>
        </div>
      )}
    </>
  );
}
