import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import { Shell } from "./components/Shell";
import { useAuth } from "./lib/auth";
import { Loading } from "./components/ui";
import SignIn from "./pages/SignIn";
import Activate from "./pages/Activate";
import Recover from "./pages/Recover";
import SafeRoute from "./pages/SafeRoute";
import {
  FamilyDigest,
  FamilyHome,
  FamilyReport,
  FamilySharing,
  FamilyTimeline,
  FamilyToday,
} from "./pages/family";
import StaffInbox from "./pages/staff/inbox";
import { AlertBudget, Dashboard, Huddle, LoopReport } from "./pages/staff/ops";
import { PatientRecord, Patients } from "./pages/staff/patients";
import { TriageDetail, TriageQueue } from "./pages/staff/triage";
import { Brief, Chair, ChairList } from "./pages/staff/clinical";
import { Booking, Promises } from "./pages/staff/frontdesk";
import { ImportDetail, Imports } from "./pages/staff/imports";
import { ProxyConsent, Workforce } from "./pages/admin/people";
import { ContentLibrary, Rules } from "./pages/admin/library";
import { AuditAccess, Readiness, RecordExports, SupportGrants } from "./pages/admin/governance";
import OwnerValue from "./pages/owner/value";
import Retention from "./pages/staff/retention";
import Scheduling from "./pages/staff/scheduling";
import BadgeScreen from "./pages/admin/badge";
import Assistants from "./pages/admin/assistants";
import Referrals from "./pages/admin/referrals";
import FamilyHousehold from "./pages/family-household";

function Splash() {
  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "#0c1517" }}>
      <div style={{ color: "#9db4ad", display: "grid", gap: 14, justifyItems: "center" }}>
        <div className="brand-mark" style={{ width: 44, height: 44, fontSize: 20 }}>LR</div>
        <span className="small">Opening LiveRecord…</span>
      </div>
    </div>
  );
}

function RequireAuth({
  children,
  staff,
  cap,
  feature,
}: {
  children: ReactNode;
  staff?: boolean;
  cap?: string;
  feature?: string;
}) {
  const { session, loading, isStaff, can } = useAuth();
  const location = useLocation();
  if (loading) return <Splash />;
  if (!session) return <Navigate to="/sign-in" replace state={{ from: location.pathname }} />;
  if (staff && !isStaff) return <Navigate to="/family/home" replace />;
  if (feature && !(session.features ?? []).includes(feature)) {
    return <Navigate to={isStaff ? "/staff/inbox" : "/family/home"} replace />;
  }
  if (cap && !can(cap)) {
    return (
      <Shell>
        <div className="card" style={{ padding: 28, maxWidth: 560 }}>
          <div className="tiny" style={{ marginBottom: 8 }}>Restricted</div>
          <h1>Not part of your role</h1>
          <p className="muted" style={{ marginTop: 8 }}>
            Your practice role does not include this area. Ask the practice manager if you need access — roles are
            assigned deliberately and every change is audited.
          </p>
        </div>
      </Shell>
    );
  }
  return <Shell>{children}</Shell>;
}

export default function App() {
  const { session, loading } = useAuth();
  if (loading) return <Splash />;

  const familyHome = (session?.features ?? []).includes("family.household")
    ? "/family/household"
    : "/family/home";

  return (
    <Routes>
      <Route path="/sign-in" element={session ? <Navigate to={session.user.kind === "staff" ? "/staff/inbox" : familyHome} replace /> : <SignIn />} />
      <Route path="/activate-account" element={<Activate />} />
      <Route path="/recover-account" element={<Recover />} />
      <Route path="/safe-route" element={<SafeRoute />} />

      <Route path="/staff/inbox" element={<RequireAuth staff><StaffInbox /></RequireAuth>} />
      <Route path="/staff/dashboard" element={<RequireAuth staff><Dashboard /></RequireAuth>} />
      <Route path="/staff/huddle" element={<RequireAuth staff><Huddle /></RequireAuth>} />
      <Route path="/staff/patients" element={<RequireAuth staff><Patients /></RequireAuth>} />
      <Route path="/staff/patients/:patientId/timeline" element={<RequireAuth staff><PatientRecord /></RequireAuth>} />
      <Route path="/staff/triage" element={<RequireAuth staff cap="triage"><TriageQueue /></RequireAuth>} />
      <Route path="/staff/triage/:reportId" element={<RequireAuth staff cap="triage"><TriageDetail /></RequireAuth>} />
      <Route path="/staff/chair" element={<RequireAuth staff><ChairList /></RequireAuth>} />
      <Route path="/staff/appointments/:appointmentId/chair" element={<RequireAuth staff><Chair /></RequireAuth>} />
      <Route path="/staff/appointments/:appointmentId/brief" element={<RequireAuth staff><Brief /></RequireAuth>} />
      <Route path="/staff/booking" element={<RequireAuth staff cap="frontdesk.manage"><Booking /></RequireAuth>} />
      <Route path="/staff/promises" element={<RequireAuth staff cap="frontdesk.manage"><Promises /></RequireAuth>} />
      <Route path="/staff/loop-report" element={<RequireAuth staff><LoopReport /></RequireAuth>} />
      <Route path="/staff/alert-budget" element={<RequireAuth staff><AlertBudget /></RequireAuth>} />
      <Route path="/staff/imports" element={<RequireAuth staff cap="import.run"><Imports /></RequireAuth>} />
      <Route path="/staff/imports/:importId" element={<RequireAuth staff><ImportDetail /></RequireAuth>} />

      <Route path="/admin/readiness" element={<RequireAuth staff cap="admin.readiness"><Readiness /></RequireAuth>} />
      <Route path="/admin/workforce" element={<RequireAuth staff cap="workforce.view"><Workforce /></RequireAuth>} />
      <Route path="/admin/proxy" element={<RequireAuth staff cap="admin.proxy"><ProxyConsent /></RequireAuth>} />
      <Route path="/admin/rules" element={<RequireAuth staff cap="admin.rules"><Rules /></RequireAuth>} />
      <Route path="/admin/content" element={<RequireAuth staff cap="admin.content"><ContentLibrary /></RequireAuth>} />
      <Route path="/admin/audit" element={<RequireAuth staff cap="admin.audit"><AuditAccess /></RequireAuth>} />
      <Route path="/admin/support" element={<RequireAuth staff cap="admin.support"><SupportGrants /></RequireAuth>} />
      <Route path="/admin/exports" element={<RequireAuth staff cap="admin.exports"><RecordExports /></RequireAuth>} />

      {/* ---------------------------------------------------- phase 2 extension */}
      <Route path="/owner/value" element={<RequireAuth staff cap="owner.value.read" feature="owner.value"><OwnerValue /></RequireAuth>} />
      <Route path="/staff/retention" element={<RequireAuth staff cap="retention.read" feature="retention.life"><Retention /></RequireAuth>} />
      <Route path="/staff/scheduling" element={<RequireAuth staff cap="scheduling.read" feature="scheduling.visit_light"><Scheduling /></RequireAuth>} />
      <Route path="/admin/badge" element={<RequireAuth staff cap="badge.manage" feature="badge.response"><BadgeScreen /></RequireAuth>} />
      <Route path="/admin/assistants" element={<RequireAuth staff cap="protocols.read" feature="workforce.assistant_mode"><Assistants /></RequireAuth>} />
      <Route path="/admin/referrals" element={<RequireAuth staff cap="admin.referrals" feature="referrals.dentist_report"><Referrals /></RequireAuth>} />

      <Route path="/family/household" element={<RequireAuth feature="family.household"><FamilyHousehold /></RequireAuth>} />

      <Route path="/family/home" element={<RequireAuth><FamilyHome /></RequireAuth>} />
      <Route path="/family/patients/:patientId/timeline" element={<RequireAuth><FamilyTimeline /></RequireAuth>} />
      <Route path="/family/patients/:patientId/today" element={<RequireAuth><FamilyToday /></RequireAuth>} />
      <Route path="/family/patients/:patientId/report-problem" element={<RequireAuth><FamilyReport /></RequireAuth>} />
      <Route path="/family/patients/:patientId/digest" element={<RequireAuth><FamilyDigest /></RequireAuth>} />
      <Route path="/family/access-and-sharing" element={<RequireAuth><FamilySharing /></RequireAuth>} />

      <Route path="*" element={<Navigate to={session ? (session.user.kind === "staff" ? "/staff/inbox" : familyHome) : "/sign-in"} replace />} />
    </Routes>
  );
}
