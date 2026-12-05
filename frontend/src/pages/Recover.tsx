import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { Button, ErrorNote, Field, InfoNote } from "../components/ui";

export default function Recover() {
  const [email, setEmail] = useState("");
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [stage, setStage] = useState<"request" | "confirm" | "done">("request");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const request = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api<{ message: string; recovery_token?: string }>("/v1/auth/recover", {
        method: "POST",
        body: { email },
      });
      setNote(res.message);
      if (res.recovery_token) setToken(res.recovery_token);
      setStage("confirm");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Recovery could not be started.");
    } finally {
      setBusy(false);
    }
  };

  const confirm = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/v1/auth/recover/confirm", { method: "POST", body: { token, password } });
      setStage("done");
    } catch (err) {
      setError(err instanceof Error ? err.message : "That recovery link is not valid.");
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
            <span>Account recovery</span>
          </span>
        </div>
        <div className="auth-quote">
          <h2>Recovery that does not confirm who has an account.</h2>
          <p>We answer the same way whether or not an address is registered. Links expire in 45 minutes.</p>
        </div>
      </aside>
      <section className="auth-form-side">
        <div className="auth-form">
          <h1>{stage === "done" ? "Password changed" : "Recover your account"}</h1>
          {error && <ErrorNote message={error} />}
          {note && stage !== "done" && <InfoNote>{note}</InfoNote>}

          {stage === "request" && (
            <form onSubmit={request} className="stack" style={{ gap: 14 }}>
              <Field label="Work email">
                <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </Field>
              <Button type="submit" variant="primary" size="lg" loading={busy}>
                Send recovery link
              </Button>
            </form>
          )}

          {stage === "confirm" && (
            <form onSubmit={confirm} className="stack" style={{ gap: 14 }}>
              <Field label="Recovery token" hint="Pre-filled in development; in production this arrives by email.">
                <input className="input mono" value={token} onChange={(e) => setToken(e.target.value)} required />
              </Field>
              <Field label="New password" hint="At least 8 characters.">
                <input
                  className="input"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  minLength={8}
                  required
                />
              </Field>
              <Button type="submit" variant="primary" size="lg" loading={busy}>
                Set new password
              </Button>
            </form>
          )}

          {stage === "done" && (
            <div className="stack">
              <p className="muted">
                Your password was replaced and every existing session was revoked.
              </p>
              <Link className="btn btn-primary btn-lg" to="/sign-in">
                Sign in
              </Link>
            </div>
          )}

          <p className="small muted">
            <Link to="/sign-in">Back to sign in</Link>
          </p>
        </div>
      </section>
    </div>
  );
}
