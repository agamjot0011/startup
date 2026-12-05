import { Link } from "react-router-dom";
import { AlertTriangle, ArrowLeft, Phone, ShieldAlert } from "lucide-react";
import { useAsync } from "../lib/useAsync";
import { get } from "../lib/api";
import { Loading } from "../components/ui";

type PublicPractice = {
  name: string;
  phone: string | null;
  emergency_text: string | null;
  timezone: string | null;
  address: string | null;
};

export default function SafeRoute() {
  const { data, loading } = useAsync<PublicPractice>(() => get("/v1/public/practice"), []);

  return (
    <div style={{ minHeight: "100vh", background: "#f5f3ee" }}>
      <header style={{ background: "#10191b", color: "#e9f4f0", padding: "18px 28px", display: "flex", alignItems: "center", gap: 12 }}>
        <span className="brand-mark">LR</span>
        <div style={{ lineHeight: 1.25 }}>
          <div style={{ fontFamily: "var(--font-display)", fontSize: 16 }}>WZDM LiveRecord</div>
          <div className="tiny" style={{ color: "#7d918c" }}>Safe route · works without an account</div>
        </div>
        <Link to="/sign-in" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto", color: "#c3cfcb" }}>
          <ArrowLeft size={14} /> Back to sign in
        </Link>
      </header>

      <main style={{ maxWidth: 760, margin: "0 auto", padding: "40px 24px 80px" }}>
        {loading && <Loading lines={4} />}
        {data && (
          <>
            <div className="tiny" style={{ marginBottom: 10 }}>Practice contact</div>
            <h1 style={{ fontSize: 34 }}>{data.name}</h1>
            <p className="muted" style={{ marginTop: 10, maxWidth: "58ch" }}>
              This page is deliberately static and independent of the clinical application. It stays usable when
              the app, the network or the API is unavailable.
            </p>

            <div className="card" style={{ marginTop: 26, borderLeft: "4px solid #a0342e" }}>
              <div className="card-body stack">
                <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
                  <ShieldAlert size={20} style={{ color: "#a0342e", marginTop: 2 }} />
                  <div>
                    <h3 style={{ color: "#a0342e" }}>If this is an emergency</h3>
                    <p style={{ marginTop: 6, fontSize: 14 }}>{data.emergency_text}</p>
                  </div>
                </div>
                {data.phone && (
                  <a className="btn btn-danger btn-lg" href={`tel:${data.phone.replace(/[^\d+]/g, "")}`} style={{ justifySelf: "start" }}>
                    <Phone size={16} /> Call {data.phone}
                  </a>
                )}
              </div>
            </div>

            <div className="grid grid-2" style={{ marginTop: 18 }}>
              <div className="card">
                <div className="card-head"><h3>Practice hours</h3></div>
                <div className="card-body stack small">
                  <div className="row"><span className="muted" style={{ width: 110 }}>Mon – Thu</span><span>8:00 – 17:30</span></div>
                  <div className="row"><span className="muted" style={{ width: 110 }}>Friday</span><span>8:00 – 14:00</span></div>
                  <div className="row"><span className="muted" style={{ width: 110 }}>Weekend</span><span>Closed · emergency line only</span></div>
                  <p className="muted" style={{ marginTop: 8 }}>
                    Messages sent through LiveRecord are monitored during practice hours ({data.timezone ?? "practice time"}).
                    They are not a live emergency channel.
                  </p>
                </div>
              </div>
              <div className="card">
                <div className="card-head"><h3>What to do next</h3></div>
                <div className="card-body stack small">
                  <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                    <AlertTriangle size={15} style={{ color: "#a8792b", marginTop: 2 }} />
                    <span>Broken appliance with no pain — call during opening hours and we will fit you into the repair slot.</span>
                  </div>
                  <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                    <AlertTriangle size={15} style={{ color: "#a8792b", marginTop: 2 }} />
                    <span>Pain that stops you eating or sleeping — call us; a clinician reviews every urgent message the same day.</span>
                  </div>
                  <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                    <AlertTriangle size={15} style={{ color: "#a8792b", marginTop: 2 }} />
                    <span>Knocked-out tooth or facial swelling — go to urgent care or the emergency department now.</span>
                  </div>
                </div>
              </div>
            </div>

            {data.address && (
              <p className="small muted" style={{ marginTop: 22 }}>{data.address}</p>
            )}
          </>
        )}
      </main>
    </div>
  );
}
