/**
 * Impact Grid v6.0 — Role-Based Responsive Sidebar
 */
import { NavLink, useNavigate } from "react-router-dom";
import { useAuthStore } from "@/stores/authStore";
import { cn } from "@/lib/utils";
import {
  Zap,
  LayoutDashboard,
  FolderKanban,
  PlusCircle,
  CheckSquare,
  Users,
  Bell,
  User,
  LogOut,
  Shield,
  BarChart3,
  GitCompare,
  FileBarChart,
  Calendar,
  Building2,
  Settings,
  FileText,
  Webhook,
  Lock,
  Activity,
  Brain,
  X,
} from "lucide-react";
import { useState } from "react";
import { toast } from "@/components/common/Toast";

interface NavItem {
  label: string;
  path: string;
  icon: React.ElementType;
}

const CLIENT_NAV: NavItem[] = [
  { label: "Dashboard", path: "/dashboard", icon: LayoutDashboard },
  { label: "My Projects", path: "/projects", icon: FolderKanban },
  { label: "Submit Change", path: "/new-analysis", icon: PlusCircle },
  { label: "Scenarios", path: "/scenarios", icon: GitCompare },
  { label: "Reports", path: "/reports", icon: FileBarChart },
  { label: "Forecasts", path: "/analytics", icon: Activity },
  { label: "Notifications", path: "/notifications", icon: Bell },
  { label: "Profile", path: "/profile", icon: User },
];

const PM_NAV: NavItem[] = [
  { label: "Dashboard", path: "/pm/dashboard", icon: LayoutDashboard },
  { label: "Projects", path: "/projects", icon: FolderKanban },
  { label: "Approvals", path: "/pm/approvals", icon: CheckSquare },
  { label: "Sprints", path: "/pm/sprints", icon: Calendar },
  { label: "Scenarios", path: "/scenarios", icon: GitCompare },
  { label: "Team & Clients", path: "/pm/team", icon: Users },
  { label: "Templates", path: "/pm/templates", icon: FileText },
  { label: "Analytics", path: "/pm/analytics", icon: BarChart3 },
  { label: "ML Research", path: "/ml-research", icon: Brain },
  { label: "Reports", path: "/reports", icon: FileBarChart },
  { label: "Integrations", path: "/integrations", icon: Webhook },
  { label: "Notifications", path: "/notifications", icon: Bell },
  { label: "Profile", path: "/profile", icon: User },
];

const ADMIN_NAV: NavItem[] = [
  { label: "Dashboard", path: "/admin/dashboard", icon: Shield },
  { label: "All Projects", path: "/projects", icon: FolderKanban },
  { label: "Approvals", path: "/pm/approvals", icon: CheckSquare },
  { label: "Users", path: "/admin/users", icon: Users },
  { label: "Companies", path: "/admin/companies", icon: Building2 },
  { label: "Analytics", path: "/pm/analytics", icon: BarChart3 },
  { label: "ML Research", path: "/ml-research", icon: Brain },
  { label: "Reports", path: "/reports", icon: FileBarChart },
  { label: "Audit Logs", path: "/admin/audit", icon: FileText },
  { label: "Security", path: "/admin/security", icon: Lock },
  { label: "Integrations", path: "/integrations", icon: Webhook },
  { label: "Settings", path: "/admin/settings", icon: Settings },
  { label: "Notifications", path: "/notifications", icon: Bell },
  { label: "Profile", path: "/profile", icon: User },
];

const ROLE_CONFIG = {
  admin: { nav: ADMIN_NAV, label: "Administrator", color: "from-red-500 to-orange-500" },
  project_manager: { nav: PM_NAV, label: "Project Manager", color: "from-purple-500 to-indigo-500" },
  client: { nav: CLIENT_NAV, label: "Client", color: "from-indigo-500 to-blue-500" },
};

interface SidebarProps {
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

export default function Sidebar({ mobileOpen = false, onCloseMobile }: SidebarProps) {
  const { user, logout } = useAuthStore();
  const [collapsed, setCollapsed] = useState(false);
  const navigate = useNavigate();

  const role = user?.role || "client";
  const config = ROLE_CONFIG[role as keyof typeof ROLE_CONFIG] || ROLE_CONFIG.client;

  const handleLogout = async () => {
    await logout();
    toast.success("Logged out");
    navigate("/login");
  };

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 md:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        aria-label="Primary Navigation"
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex flex-col border-r border-border bg-card transition-all duration-300 md:static md:translate-x-0",
          collapsed ? "md:w-16 w-64" : "w-64 md:w-56",
          mobileOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0",
        )}
      >
        <div className="flex items-center justify-between gap-3 border-b border-border p-4 h-16">
          <div className="flex items-center gap-3 min-w-0">
            <div
              className={cn(
                "flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br",
                config.color,
              )}
            >
              <Zap className="h-5 w-5 text-white" />
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <div className="text-sm font-bold truncate">Impact Grid</div>
                <div className="text-xs text-muted-foreground truncate">{config.label}</div>
              </div>
            )}
          </div>
          {onCloseMobile && (
            <button
              onClick={onCloseMobile}
              aria-label="Close navigation menu"
              className="rounded-lg p-1.5 text-muted-foreground hover:bg-accent md:hidden"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {config.nav.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              onClick={() => onCloseMobile?.()}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  isActive
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-accent hover:text-foreground",
                )
              }
            >
              <item.icon className="h-4 w-4 shrink-0" />
              {!collapsed && <span className="truncate">{item.label}</span>}
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-border p-3">
          <button
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="hidden md:block mb-2 w-full rounded-lg px-3 py-1.5 text-xs text-muted-foreground hover:bg-accent"
          >
            {collapsed ? "→" : "← Collapse"}
          </button>
          <button
            onClick={handleLogout}
            className="flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium text-muted-foreground hover:bg-red-500/10 hover:text-red-500"
          >
            <LogOut className="h-4 w-4 shrink-0" />
            {!collapsed && <span>Logout</span>}
          </button>
        </div>
      </aside>
    </>
  );
}
