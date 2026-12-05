import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { Button, ErrorNote, Field, Loading } from "../components/ui";
import { useAuth } from "../lib/auth";

type Invite = { email: string; kind: string; role: string; practice_name: string; expires_at: string };

export default function Activate() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const navigate = useNavigate();
  const { refresh } = useAuth();
  const [invite, setInvite] = useState<Invite | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ full_name: "", password: "", confirm: "" });

  useEffect(() => {
    if (!token) {
      setError("This link is missing its activation token.");
      return;
    }
    api<Invite>(`/v1/auth/invitation/${encodeURIComponent(token)}`)
      .then(setInvite)
      .catch((err) => setError(err instanceof Error ? err.message : "Invitation could not be loaded."));
  }, [token]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (form.password !== form.confirm) {
      setError("The two passwords do not match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api("/v1/auth/activate", {
        method: "POST",
        body: { token, password: form.password, full_name: form.full_name },
      });
      const session = await refresh();
      navigate(session?.user.kind === "family" ? "/family/home" : "/staff/inbox", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Activation failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-wrap">
      <aside className="auth-art">
        <div className="brand">
          <span className="brand-mark">LR</span>
          <span className="brand-text">
            <b>WZDM LiveRecord</b>
            <span>Invitation only</span>
          </span>
        </div>
        <div className="auth-quote">
          <h2>One invitation, one identity, one practice.</h2>
          <p>
            Activating this link proves you were invited by the practice. It does not grant access to any
            patient by itself — a verified relationship does that.
          </p>
        </div>
      </aside>
      <section className="auth-form-side">
        <div className="auth-form">
          <div>
            <h1>Activate your account</h1>
            {invite && (
              <p className="muted small" style={{ marginTop: 6 }}>
                {invite.email} · {invite.practice_name} · {invite.role.replace(/_/g, " ")}
              </p>
            )}
          </div>
          {error && <ErrorNote message={error} />}
          {!invite && !error && <Loading lines={3} />}
          {invite && (
            <form onSubmit={submit} className="stack" style={{ gap: 14 }}>
              <Field label="Your full name">
                <input
                  className="input"
                  value={form.full_name}
                  onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                  placeholder="First and last name"
                  required
                />
              </Field>
              <Field label="Choose a password" hint="At least 8 characters.">
                <input
                  className="input"
                  type="password"
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  minLength={8}
                  required
                />
              </Field>
              <Field label="Confirm password">
                <input
                  className="input"
                  type="password"
                  value={form.confirm}
                  onChange={(e) => setForm({ ...form, confirm: e.target.value })}
                  minLength={8}
                  required
                />
              </Field>
              <Button type="submit" variant="primary" size="lg" loading={busy}>
                Activate and continue
              </Button>
            </form>
          )}
          <p className="small muted">
            Already activated? <Link to="/sign-in">Sign in</Link>
          </p>
        </div>
      </section>
    </div>
  );
}
