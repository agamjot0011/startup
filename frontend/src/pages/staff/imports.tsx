import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, CheckCircle2, Download, FileUp, Upload } from "lucide-react";
import { api, get, post } from "../../lib/api";
import { useAsync } from "../../lib/useAsync";
import { fmtDateTime, relative, titleCase } from "../../lib/format";
import { Badge, Button, Empty, ErrorNote, InfoNote, Kpi, Loading, PageHead, Panel, StateBadge, useToast } from "../../components/ui";

type ImportRow = {
  id: string;
  filename: string;
  state: string;
  row_count: number;
  ok_count: number;
  error_count: number;
  created_at: string;
  committed_at: string | null;
  created_by: string | null;
  sha256: string;
};

export function Imports() {
  const toast = useToast();
  const navigate = useNavigate();
  const { data, loading, error, reload } = useAsync<ImportRow[]>(() => get("/v1/imports/pms"), []);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);

  const upload = async (file: File) => {
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api<{ batch: { id: string } }>("/v1/imports/pms", { method: "POST", form });
      toast.ok("Package quarantined and dry-run complete.");
      navigate(`/staff/imports/${res.batch.id}`);
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHead
        eyebrow="PMS reconciliation"
        title="Daily PMS import"
        lede="Every package is quarantined, validated and dry-run before a single patient record changes. Errors are visible, never silently dropped."
        actions={
          <>
            <a className="btn" href="/v1/imports/pms/template" download>
              <Download size={15} /> CSV template
            </a>
            <Button variant="primary" icon={<Upload size={15} />} loading={busy} onClick={() => input.current?.click()}>
              Upload package
            </Button>
            <input
              ref={input}
              type="file"
              accept=".csv,text/csv"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void upload(file);
                e.target.value = "";
              }}
            />
          </>
        }
      />
      {error && <ErrorNote message={error} />}

      <div className="split">
        <div className="stack" style={{ gap: 16 }}>
          {loading && <Loading lines={4} />}
          {data && (
            <Panel flush>
              <table className="table">
                <thead><tr><th>Package</th><th>Rows</th><th>State</th><th>Received</th><th /></tr></thead>
                <tbody>
                  {data.map((b) => (
                    <tr key={b.id}>
                      <td>
                        <div className="strong">{b.filename}</div>
                        <div className="tiny mono">sha256 {b.sha256}…</div>
                      </td>
                      <td className="small">
                        <span className="mono">{b.ok_count}</span> ok
                        {b.error_count > 0 && (
                          <span style={{ color: "var(--danger)" }}>
                            {" "}· {b.error_count} {b.error_count === 1 ? "error" : "errors"}
                          </span>
                        )}
                      </td>
                      <td><StateBadge value={b.state} /></td>
                      <td className="small">{relative(b.created_at)}</td>
                      <td style={{ textAlign: "right" }}>
                        <Link className="btn btn-sm" to={`/staff/imports/${b.id}`}>Open</Link>
                      </td>
                    </tr>
                  ))}
                  {data.length === 0 && <tr><td colSpan={5}><span className="small muted">No packages yet.</span></td></tr>}
                </tbody>
              </table>
            </Panel>
          )}
        </div>

        <div className="stack" style={{ gap: 16 }}>
          <Panel title="How a package is applied">
            <ol className="stack small muted" style={{ paddingLeft: 18, margin: 0 }}>
              <li>Quarantine: the file is stored with its SHA-256 and never overwrites a patient.</li>
              <li>Dry run: every row is normalised, validated and matched to an existing PMS reference.</li>
              <li>Commit: only rows that passed are applied, inside one transaction, with a care event each.</li>
              <li>Reconcile: the practice closes import-error cards for anything that failed.</li>
            </ol>
          </Panel>
          <InfoNote tone="warn">
            Structural failures (missing columns, wrong encoding) stop the whole package before any row is written.
          </InfoNote>
        </div>
      </div>
    </>
  );
}

type Detail = {
  batch: {
    id: string;
    filename: string;
    state: string;
    row_count: number;
    ok_count: number;
    error_count: number;
    created_at: string;
    committed_at: string | null;
    mapping: Record<string, unknown>;
  };
  rows: {
    id: number;
    row_number: number;
    raw: Record<string, string>;
    normalized: Record<string, unknown>;
    status: string;
    issues: string[];
  }[];
  summary?: { created: number; updated: number; skipped: number };
};

export function ImportDetail() {
  const { importId = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const { data, loading, error, reload } = useAsync<Detail>(() => get(`/v1/imports/pms/${importId}`), [importId]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ created: number; updated: number; skipped: number } | null>(null);

  const commit = async () => {
    setBusy(true);
    try {
      const res = await post<Detail>(`/v1/imports/pms/${importId}/commit`);
      setResult(res.summary ?? null);
      toast.ok("Package committed.");
      void reload();
    } catch (err) {
      toast.err(err instanceof Error ? err.message : "Commit failed.");
    } finally {
      setBusy(false);
    }
  };

  const errors = data?.rows.filter((r) => r.status === "error") ?? [];

  return (
    <>
      <PageHead
        eyebrow={data ? `Import ${data.batch.id.slice(0, 8)}` : "Import"}
        title={data?.batch.filename ?? "Package"}
        lede={data ? `Received ${fmtDateTime(data.batch.created_at)} · ${data.batch.row_count} rows` : ""}
        actions={
          <>
            <Button variant="ghost" icon={<ArrowLeft size={14} />} onClick={() => navigate("/staff/imports")}>Back</Button>
            {data && data.batch.state !== "committed" && (
              <Button variant="primary" loading={busy} onClick={commit} icon={<CheckCircle2 size={15} />} disabled={data.batch.ok_count === 0}>
                Commit {data.batch.ok_count} clean rows
              </Button>
            )}
          </>
        }
      />
      {(loading || error) && (error ? <ErrorNote message={error} /> : <Loading lines={4} />)}

      {data && (
        <>
          <div className="grid grid-4" style={{ marginBottom: 16 }}>
            <Kpi label="Rows" value={data.batch.row_count} small />
            <Kpi label="Clean" value={data.batch.ok_count} small />
            <Kpi label="Errors" value={data.batch.error_count} small tone={data.batch.error_count ? "alert" : undefined} />
            <Kpi label="State" value={<span style={{ fontSize: 18 }}><StateBadge value={data.batch.state} /></span>} small />
          </div>

          {result && (
            <InfoNote>
              Committed: {result.created} created, {result.updated} updated, {result.skipped} skipped. Each applied row wrote a care event.
            </InfoNote>
          )}

          {errors.length > 0 && (
            <Panel title="Rows requiring reconciliation" flush className="card" >
              <table className="table">
                <thead><tr><th>#</th><th>Reference</th><th>Name</th><th>Issues</th></tr></thead>
                <tbody>
                  {errors.map((r) => (
                    <tr key={r.id} className="overdue">
                      <td className="mono">{r.row_number}</td>
                      <td className="mono small">{String(r.normalized.external_ref ?? "—")}</td>
                      <td className="small">{String(r.normalized.first_name ?? "")} {String(r.normalized.last_name ?? "")}</td>
                      <td className="small" style={{ color: "var(--danger)" }}>{r.issues.join("; ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )}

          <Panel title="All rows" flush className="mt-16">
            <div style={{ maxHeight: 520, overflow: "auto" }}>
              <table className="table">
                <thead><tr><th>#</th><th>Reference</th><th>Name</th><th>Matched</th><th>Status</th></tr></thead>
                <tbody>
                  {data.rows.map((r) => (
                    <tr key={r.id}>
                      <td className="mono small">{r.row_number}</td>
                      <td className="mono small">{String(r.normalized.external_ref ?? "—")}</td>
                      <td className="small">{String(r.normalized.first_name ?? "")} {String(r.normalized.last_name ?? "")}</td>
                      <td className="small">{r.normalized.matched_patient_id ? <Badge tone="teal" dot>existing</Badge> : <span className="muted">new</span>}</td>
                      <td><StateBadge value={r.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          {data.batch.state === "committed" && (
            <div className="note" style={{ marginTop: 14 }}>
              <FileUp size={14} /> Committed {data.batch.committed_at ? relative(data.batch.committed_at) : ""}. Re-uploading the same file creates a new package rather than mutating this one.
            </div>
          )}
        </>
      )}
    </>
  );
}
