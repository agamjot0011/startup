import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  BadgeCheck,
  Banknote,
  CalendarClock,
  CalendarRange,
  ChevronDown,
  ClipboardCheck,
  FileBarChart,
  FileClock,
  FileSearch,
  Gauge,
  GraduationCap,
  Inbox,
  LayoutDashboard,
  LifeBuoy,
  ListChecks,
  Lock,
  LogOut,
  MessageSquarePlus,
  Package,
  Repeat,
  ScrollText,
  Send,
  ShieldCheck,
  Siren,
  Sparkles,
  Stethoscope,
  Upload,
  Users,
  UsersRound,
} from "lucide-react";
import { useAuth } from "../lib/auth";
import { get } from "../lib/api";
import { initials } from "../lib/format";
import { Button } from "./ui";

type Counts = { open?: number; overdue?: number; reports?: number };

type NavSpec = { to: string; icon: ReactNode; label: string; cap?: string; feature?: string; count?: number; hot?: boolean };

export function Shell({ children }: { children: ReactNode }) {
  const { session, signOut, isFamily, isStaff, can } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [counts, setCounts] = useState<Counts>({});
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    if (!isStaff) return;
    let cancelled = false;
    const load = async () => {
      try {
        const [cards, reports] = await Promise.all([
          get<{ counts: { total: number; overdue: number } }>("/v1/cards?scope=mine"),
          get<unknown[]>("/v1/problem-reports?status=new"),
        ]);
        if (!cancelled) {
          setCounts({ open: cards.counts.total, overdue: cards.counts.overdue, reports: reports.length });
        }
      } catch {
        /* badge is best-effort */
      }
    };
    void load();
    const timer = window.setInterval(load, 60000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [isStaff, location.pathname]);

  if (!session) return <>{children}</>;

  const roleLabel = session.roles[0]?.replace(/_/g, " ") ?? "member";
  const practiceName = session.practice?.name ?? "Practice";
  const features = session.features ?? [];

  const navGroups: { label: string; items: NavSpec[] }[] = [
    {
      label: "Today",
      items: [
        { to: "/staff/inbox", icon: <Inbox size={16} />, label: "Role inbox", cap: "cards.view", count: counts.open },
        { to: "/staff/dashboard", icon: <Gauge size={16} />, label: "Practice pulse", cap: "ops.view" },
        { to: "/staff/huddle", icon: <ClipboardCheck size={16} />, label: "Daily huddle", cap: "ops.view" },
        { to: "/staff/patients", icon: <Users size={16} />, label: "Patients" },
        {
          to: "/staff/triage",
          icon: <Stethoscope size={16} />,
          label: "Triage queue",
          cap: "triage",
          count: counts.reports,
          hot: (counts.reports ?? 0) > 0,
        },
      ],
    },
    {
      label: "Chair & front desk",
      items: [
        { to: "/staff/chair", icon: <CalendarClock size={16} />, label: "Chair list", cap: "clinical.capture" },
        { to: "/staff/booking", icon: <ListChecks size={16} />, label: "Booking queue", cap: "frontdesk.manage" },
        { to: "/staff/promises", icon: <FileClock size={16} />, label: "Promises", cap: "frontdesk.manage" },
      ],
    },
    {
      label: "Operations",
      items: [
        { to: "/staff/loop-report", icon: <FileBarChart size={16} />, label: "Loop report", cap: "ops.view" },
        { to: "/staff/alert-budget", icon: <Activity size={16} />, label: "Alert budget", cap: "ops.view" },
        { to: "/staff/scheduling", icon: <CalendarRange size={16} />, label: "Visit-light scheduling", cap: "scheduling.read", feature: "scheduling.visit_light" },
        { to: "/staff/imports", icon: <Upload size={16} />, label: "PMS import", cap: "import.run" },
      ],
    },
    {
      label: "Care circle growth",
      items: [
        { to: "/owner/value", icon: <Banknote size={16} />, label: "Dollar dashboard", cap: "owner.value.read", feature: "owner.value" },
        { to: "/staff/retention", icon: <Repeat size={16} />, label: "Retainer-for-Life", cap: "retention.read", feature: "retention.life" },
        { to: "/admin/badge", icon: <BadgeCheck size={16} />, label: "Response badge", cap: "badge.manage", feature: "badge.response" },
        { to: "/admin/assistants", icon: <GraduationCap size={16} />, label: "New-assistant mode", cap: "protocols.read", feature: "workforce.assistant_mode" },
        { to: "/admin/referrals", icon: <Send size={16} />, label: "Referring dentists", cap: "admin.referrals", feature: "referrals.dentist_report" },
      ],
    },
    {
      label: "Administration",
      items: [
        { to: "/admin/readiness", icon: <ShieldCheck size={16} />, label: "Practice readiness", cap: "admin.readiness" },
        { to: "/admin/workforce", icon: <UsersRound size={16} />, label: "Workforce", cap: "workforce.view" },
        { to: "/admin/proxy", icon: <Lock size={16} />, label: "Proxy & consent", cap: "admin.proxy" },
        { to: "/admin/rules", icon: <Sparkles size={16} />, label: "Routing rules", cap: "admin.rules" },
        { to: "/admin/content", icon: <Package size={16} />, label: "Content library", cap: "admin.content" },
        { to: "/admin/audit", icon: <ScrollText size={16} />, label: "Audit & access", cap: "admin.audit" },
        { to: "/admin/support", icon: <LifeBuoy size={16} />, label: "Support grants", cap: "admin.support" },
        { to: "/admin/exports", icon: <FileSearch size={16} />, label: "Record exports", cap: "admin.exports" },
      ],
    },
  ];

  return (
    <div className="shell">
      <aside className="sidebar">
        <Link to={isFamily ? "/family/home" : "/staff/inbox"} className="brand" style={{ textDecoration: "none" }}>
          <span className="brand-mark">LR</span>
          <span className="brand-text">
            <b>WZDM LiveRecord</b>
            <span>Phase 1 alpha</span>
          </span>
        </Link>

        <nav className="nav">
          {isFamily && (
            <div className="nav-group">
              <span>Care circle</span>
              {(session?.features ?? []).includes("family.household") && (
                <NavItem to="/family/household" icon={<Users size={16} />} label="Household" />
              )}
              <NavItem to="/family/home" icon={<LayoutDashboard size={16} />} label="Home" />
              <NavItem to="/family/access-and-sharing" icon={<ShieldCheck size={16} />} label="Access & sharing" />
              <NavItem to="/safe-route" icon={<Siren size={16} />} label="Emergency route" />
            </div>
          )}

          {isStaff &&
            navGroups.map((group) => {
              const items = group.items.filter(
                (item) =>
                  (!item.cap || can(item.cap)) &&
                  (!item.feature || features.includes(item.feature)),
              );
              if (items.length === 0) return null;
              return (
                <div className="nav-group" key={group.label}>
                  <span>{group.label}</span>
                  {items.map((item) => (
                    <NavItem
                      key={item.to}
                      to={item.to}
                      icon={item.icon}
                      label={item.label}
                      count={item.count}
                      hot={item.hot}
                    />
                  ))}
                </div>
              );
            })}
        </nav>

        <div className="sidebar-foot">
          <div className="who">
            <span className="avatar">{initials(session.user.full_name)}</span>
            <span className="who-text">
              <b>{session.user.full_name}</b>
              <span>{roleLabel}</span>
            </span>
            <button
              className="btn btn-ghost btn-sm"
              style={{ color: "#8fa7a1", marginLeft: "auto" }}
              onClick={() => setMenu((v) => !v)}
              aria-label="Account menu"
            >
              <ChevronDown size={14} />
            </button>
          </div>
          {menu && (
            <div className="stack" style={{ gap: 6 }}>
              <div className="tiny" style={{ color: "#7f948f" }}>{session.user.email}</div>
              {session.practices.length > 1 && (
                <div className="tiny" style={{ color: "#7f948f" }}>
                  {session.practices.length} practice memberships
                </div>
              )}
              <Button
                size="sm"
                variant="ghost"
                style={{ color: "#c3cfcb", justifyContent: "flex-start" }}
                icon={<LogOut size={14} />}
                onClick={async () => {
                  await signOut();
                  navigate("/sign-in");
                }}
              >
                Sign out
              </Button>
            </div>
          )}
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="crumb">
            <span className="crumb-practice" title={practiceName}>{practiceName}</span>
            <span>/</span>
            <b>{labelForPath(location.pathname)}</b>
          </div>
          <div className="topbar-right">
            {isFamily && (
              <Button size="sm" variant="ghost" icon={<Siren size={14} />} onClick={() => navigate("/safe-route")}>
                Emergency route
              </Button>
            )}
            {isStaff && (
              <Button
                size="sm"
                variant="ghost"
                icon={<MessageSquarePlus size={14} />}
                onClick={() => navigate("/staff/triage")}
              >
                Review reports
              </Button>
            )}
            <span className="badge ink" title={`Practice timezone: ${session.practice?.timezone ?? "local"}`}>
              {session.practice?.timezone?.split("/")[1]?.replace(/_/g, " ") ?? "Local"} time
            </span>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

function NavItem({
  to,
  icon,
  label,
  count,
  hot,
}: {
  to: string;
  icon: ReactNode;
  label: string;
  count?: number;
  hot?: boolean;
}) {
  return (
    <NavLink to={to} className={({ isActive }) => (isActive ? "active" : "")}>
      {icon}
      <span>{label}</span>
      {count !== undefined && count > 0 && <span className={`count ${hot ? "hot" : ""}`}>{count}</span>}
    </NavLink>
  );
}

function labelForPath(path: string): string {
  const map: Record<string, string> = {
    "/staff/inbox": "Role inbox",
    "/staff/dashboard": "Practice pulse",
    "/staff/huddle": "Daily huddle",
    "/staff/patients": "Patients",
    "/staff/triage": "Triage queue",
    "/staff/chair": "Chair list",
    "/staff/booking": "Booking queue",
    "/staff/promises": "Promises",
    "/staff/loop-report": "Loop report",
    "/staff/alert-budget": "Alert budget",
    "/staff/imports": "PMS import",
    "/admin/readiness": "Practice readiness",
    "/admin/workforce": "Workforce",
    "/admin/proxy": "Proxy & consent",
    "/admin/rules": "Routing rules",
    "/admin/content": "Content library",
    "/admin/audit": "Audit & access",
    "/admin/support": "Support grants",
    "/admin/exports": "Record exports",
    "/family/home": "Home",
    "/family/household": "Household",
    "/family/access-and-sharing": "Access & sharing",
    "/owner/value": "Dollar dashboard",
    "/staff/retention": "Retainer-for-Life",
    "/staff/scheduling": "Visit-light scheduling",
    "/admin/badge": "Response badge",
    "/admin/assistants": "New-assistant mode",
    "/admin/referrals": "Referring dentists",
  };
  if (map[path]) return map[path];
  if (path.startsWith("/staff/patients/")) return "Patient record";
  if (path.startsWith("/staff/appointments/")) return "Chairside";
  if (path.startsWith("/staff/triage/")) return "Triage";
  if (path.startsWith("/staff/imports/")) return "Import reconciliation";
  if (path.startsWith("/family/patients/")) return "Care record";
  return "LiveRecord";
}
