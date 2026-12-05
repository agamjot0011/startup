import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { AlertCircle, CheckCircle2, Loader2, X } from "lucide-react";

/* ------------------------------------------------------------------ toast */
type Toast = { id: number; message: string; tone: "ok" | "err" };
type ToastApi = {
  ok: (message: string) => void;
  err: (message: string) => void;
};
const ToastContext = createContext<ToastApi>({ ok: () => {}, err: () => {} });

export function ToastHost({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((message: string, tone: "ok" | "err") => {
    const id = Date.now() + Math.random();
    setItems((prev) => [...prev, { id, message, tone }]);
    window.setTimeout(() => setItems((prev) => prev.filter((t) => t.id !== id)), 4200);
  }, []);
  const api = useMemo<ToastApi>(
    () => ({ ok: (m) => push(m, "ok"), err: (m) => push(m, "err") }),
    [push],
  );
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toast-wrap">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.tone}`}>
            {t.tone === "ok" ? <CheckCircle2 size={15} /> : <AlertCircle size={15} />}
            <span>{t.message}</span>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);

/* ----------------------------------------------------------------- button */
type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "default" | "primary" | "dark" | "danger" | "ghost";
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  icon?: ReactNode;
};

export function Button({ variant = "default", size = "md", loading, icon, children, className = "", ...rest }: BtnProps) {
  const v = variant === "default" ? "" : `btn-${variant}`;
  const s = size === "md" ? "" : `btn-${size}`;
  return (
    <button className={`btn ${v} ${s} ${className}`} disabled={rest.disabled || loading} {...rest}>
      {loading ? <Loader2 size={14} className="spin" /> : icon}
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------ badge */
export function Badge({ tone = "neutral", children, dot }: { tone?: string; children: ReactNode; dot?: boolean }) {
  return (
    <span className={`badge ${tone}`}>
      {dot && <span className="dot" />}
      {children}
    </span>
  );
}

const STATE_TONE: Record<string, string> = {
  available: "gold",
  acknowledged: "teal",
  in_progress: "teal",
  awaiting_signoff: "clay",
  blocked: "danger",
  closed: "neutral",
  cancelled: "neutral",
  urgent: "danger",
  soon: "clay",
  routine: "neutral",
  new: "gold",
  triaged: "teal",
  actioned: "teal",
  active: "teal",
  draft: "neutral",
  in_review: "gold",
  approved: "clay",
  retired: "neutral",
  withdrawn: "danger",
  open: "gold",
  kept: "teal",
  missed: "danger",
  escalated: "danger",
  scheduled: "teal",
  in_chair: "clay",
  complete: "neutral",
  verified: "teal",
  pending: "gold",
  revoked: "danger",
  queued: "gold",
  sent: "teal",
  suppressed: "neutral",
  failed: "danger",
};

export function StateBadge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>;
  return <Badge tone={STATE_TONE[value] ?? "neutral"}>{value.replace(/_/g, " ")}</Badge>;
}

/* ------------------------------------------------------------------- card */
export function Panel({
  title,
  right,
  children,
  flush,
  className = "",
}: {
  title?: ReactNode;
  right?: ReactNode;
  children: ReactNode;
  flush?: boolean;
  className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || right) && (
        <header className="card-head">
          {typeof title === "string" ? <h3>{title}</h3> : title}
          {right && <div className="right">{right}</div>}
        </header>
      )}
      <div className={`card-body ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

export function PageHead({
  title,
  lede,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  lede?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div>
        {eyebrow && <div className="tiny" style={{ marginBottom: 6 }}>{eyebrow}</div>}
        <h1>{title}</h1>
        {lede && <p className="lede">{lede}</p>}
      </div>
      {actions && <div className="page-head-actions">{actions}</div>}
    </div>
  );
}

export function Kpi({
  label,
  value,
  foot,
  tone,
  small,
}: {
  label: string;
  value: ReactNode;
  foot?: ReactNode;
  tone?: "accent" | "alert";
  small?: boolean;
}) {
  return (
    <div className={`card kpi ${tone ?? ""}`}>
      <div className="label">{label}</div>
      <div className={`value ${small ? "sm" : ""}`}>{value}</div>
      {foot && <div className="foot">{foot}</div>}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children}
      {action && <div style={{ marginTop: 12 }}>{action}</div>}
    </div>
  );
}

export function Loading({ lines = 3 }: { lines?: number }) {
  return (
    <div className="stack" aria-busy="true" style={{ padding: 4 }}>
      {Array.from({ length: lines }).map((_, i) => (
        <div key={i} className="skeleton" style={{ width: `${92 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="field">
      <label>{label}</label>
      {children}
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

/* ------------------------------------------------------------------ modal */
export function Modal({
  title,
  open,
  onClose,
  children,
  footer,
  wide,
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h3>{title}</h3>
          <div className="spacer" />
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X size={15} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------- tabs */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: { id: T; label: string; count?: number }[];
  value: T;
  onChange: (id: T) => void;
}) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button
          key={t.id}
          role="tab"
          aria-selected={value === t.id}
          className={value === t.id ? "on" : ""}
          onClick={() => onChange(t.id)}
        >
          {t.label}
          {t.count !== undefined && <span className="muted small"> · {t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <div className="note danger" role="alert">
      {message}
    </div>
  );
}

export function InfoNote({ children, tone }: { children: ReactNode; tone?: "warn" }) {
  return <div className={`note ${tone ?? ""}`}>{children}</div>;
}

export function Bar({ value, max = 100, tone }: { value: number; max?: number; tone?: "clay" }) {
  const width = Math.max(0, Math.min(100, (value / Math.max(max, 1)) * 100));
  return (
    <div className={`bar ${tone ?? ""}`}>
      <span style={{ width: `${width}%` }} />
    </div>
  );
}
