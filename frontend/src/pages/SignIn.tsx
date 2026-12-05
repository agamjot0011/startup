import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, KeyRound, ShieldCheck } from "lucide-react";
import { useAuth } from "../lib/auth";
import { api } from "../lib/api";
import { Button, ErrorNote, Field } from "../components/ui";

const DEMO = [
  { email: "rohit@wzdm.health", label: "Dr Rohit Sachdeva · orthodontist" },
  { email: "priya@wzdm.health", label: "Priya Nair · practice manager" },
  { email: "marcus@wzdm.health", label: "Marcus Bell · clinical assistant" },
  { email: "dana@wzdm.health", label: "Dana Whitfield · front desk" },
  { email: "jordan.rowan@example.com", label: "Jordan Rowan · guardian" },
  { email: "maya.chen@example.com", label: "Maya Chen · patient" },
];

export default function SignIn() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [mfa, setMfa] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await signIn(email.trim(), password);
      if (res.mfa_required) {
        setMfa(true);
      } else {
        navigate(res.session.user.kind === "staff" ? "/staff/inbox" : "/family/home", { replace: true });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  };

  const verify = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/v1/auth/mfa/verify", { method: "POST", body: { code } });
      navigate("/staff/inbox", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "That code was not accepted.");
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
            <span>Active orthodontic record</span>
          </span>
        </div>
        <div className="auth-quote">
          <h2>Every patient is a relationship, not an appointment.</h2>
          <p>
            The Phase 1 alpha keeps one continuous record across the chair, the front desk and the family —
            and it never lets a machine decide how urgent a patient is.
          </p>
        </div>
        <div className="auth-points">
          <div><ShieldCheck size={15} /> Invitation-only accounts. No public registration.</div>
          <div><KeyRound size={15} /> Human triage on every report, with a named clinician reply.</div>
          <div><ShieldCheck size={15} /> Append-only care ledger with attributable corrections.</div>
        </div>
      </aside>

      <section className="auth-form-side">
        <div className="auth-form">
          <div>
            <h1>{mfa ? "Verify it's you" : "Sign in"}</h1>
            <p className="muted small" style={{ marginTop: 6 }}>
              {mfa
                ? "Enter the six-digit code from your authenticator app."
                : "Use the invitation your practice manager sent you."}
            </p>
          </div>

          {error && <ErrorNote message={error} />}

          {!mfa ? (
            <form onSubmit={submit} className="stack" style={{ gap: 14 }}>
              <Field label="Work email">
                <input
                  className="input"
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@practice.com"
                  required
                />
              </Field>
              <Field label="Password">
                <input
                  className="input"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </Field>
              <Button type="submit" variant="primary" size="lg" loading={busy} icon={<ArrowRight size={16} />}>
                Continue
              </Button>
            </form>
          ) : (
            <form onSubmit={verify} className="stack" style={{ gap: 14 }}>
              <Field label="Authenticator code" hint="Codes rotate every 30 seconds.">
                <input
                  className="input mono"
                  inputMode="numeric"
                  maxLength={6}
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
                  placeholder="000000"
                  style={{ letterSpacing: "0.4em", fontSize: 18 }}
                  required
                />
              </Field>
              <Button type="submit" variant="primary" size="lg" loading={busy}>
                Verify and continue
              </Button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setMfa(false)}>
                Use a different account
              </button>
            </form>
          )}

          <div className="row small muted" style={{ justifyContent: "space-between" }}>
            <Link to="/recover-account">Forgot password?</Link>
            <Link to="/safe-route">Practice contact & emergency route</Link>
          </div>

          <div className="demo-list">
            <span className="tiny">Demonstration accounts · password LiveRecord!2026</span>
            {DEMO.map((d) => (
              <button
                key={d.email}
                type="button"
                onClick={() => {
                  setEmail(d.email);
                  setPassword("LiveRecord!2026");
                  setMfa(false);
                }}
              >
                <span className="mono">{d.email}</span>
                <span style={{ marginLeft: "auto" }}>{d.label.split("·")[1]}</span>
              </button>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
