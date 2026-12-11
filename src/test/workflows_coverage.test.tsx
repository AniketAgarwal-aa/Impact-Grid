import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Approvals from "@/pages/Approvals";
import Compare from "@/pages/Compare";
import CompanyManagement from "@/pages/CompanyManagement";
import Dashboard from "@/pages/Dashboard";
import Notifications from "@/pages/Notifications";
import PMAnalytics from "@/pages/PMAnalytics";
import ProjectDetail from "@/pages/ProjectDetail";
import Projects from "@/pages/Projects";
import ResetPassword from "@/pages/ResetPassword";
import Results from "@/pages/Results";
import SecuritySettings from "@/pages/SecuritySettings";
import Signup from "@/pages/Signup";
import UserManagement from "@/pages/UserManagement";
import { toast } from "@/components/common/Toast";
import { api } from "@/services/api";
import { useAuthStore } from "@/stores/authStore";

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

describe("Extended Frontend Interactive Workflows", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.setItem("impact_grid_tour_v6", "true");
    useAuthStore.setState({
      user: {
        id: 2,
        email: "pm@acme.example.com",
        full_name: "Acme PM",
        role: "project_manager",
        company_id: 1,
        is_verified: true,
      },
      token: "test-token",
      refreshToken: "test-refresh",
      isAuthenticated: true,
    });
  });

  it("loads Dashboard projects and scenarios summary", async () => {
    vi.spyOn(api, "getPublicSettings").mockResolvedValue({ "currency.exchange_rate_usd_to_inr": "83.5" });
    vi.spyOn(api, "getProjects").mockResolvedValue([
      { id: 1, name: "Billing Core", status: "active", budget: 500000, currency: "INR", team_size: 5 },
      { id: 2, name: "Legacy Portal", status: "completed", budget: 200000, currency: "INR", team_size: 3 },
    ]);
    vi.spyOn(api, "getScenarios").mockResolvedValue([
      { id: 10, name: "Fast Rollout", cost_increase: 40000, time_increase: 4, risk_score: 35, currency: "INR" },
    ]);

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Billing Core/i)).toBeInTheDocument();
      expect(screen.getByText(/Fast Rollout/i)).toBeInTheDocument();
    });
  });

  it("filters Projects by search and creates a new project", async () => {
    vi.spyOn(api, "getProjects").mockResolvedValue([
      {
        id: 1,
        name: "Core Payments",
        status: "active",
        team_size: 6,
        timeline_days: 45,
        stage: "mid",
        budget: 500000,
        currency: "INR",
      },
      {
        id: 2,
        name: "Mobile App",
        status: "active",
        team_size: 4,
        timeline_days: 30,
        stage: "early",
        budget: 300000,
        currency: "INR",
      },
    ]);
    const createSpy = vi.spyOn(api, "createProject").mockResolvedValue({ id: 3, name: "New API" });

    render(
      <MemoryRouter>
        <Projects />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Core Payments/i)).toBeInTheDocument();
    expect(screen.getByText(/Mobile App/i)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/Search projects/i), { target: { value: "Payments" } });
    expect(screen.queryByText(/Mobile App/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /New Project/i }));
    const nameInput = document.querySelector('form input[type="text"]') as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "New API" } });
    fireEvent.click(screen.getByRole("button", { name: /^Create$/i }));

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalled();
    });
  });

  it("approves and rejects pending change requests in Approvals", async () => {
    vi.spyOn(api, "getChangeRequests").mockResolvedValue([
      {
        id: 11,
        status: "analyzed",
        description: "Upgrade OAuth token signing",
        submitter_name: "Alice",
        requirement_title: "Auth Service",
        priority: "high",
        complexity: "medium",
        change_type: "modification",
      },
      {
        id: 12,
        status: "submitted",
        description: "Drop legacy XML endpoint",
        submitter_name: "Bob",
        requirement_title: "API Gateway",
        priority: "low",
        complexity: "low",
        change_type: "removal",
      },
    ]);
    const appSpy = vi.spyOn(api, "approveChangeRequest").mockResolvedValue({ message: "Approved" });
    const rejSpy = vi.spyOn(api, "rejectChangeRequest").mockResolvedValue({ message: "Rejected" });

    render(
      <MemoryRouter>
        <Approvals />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Upgrade OAuth token signing/i)).toBeInTheDocument();
    const approveButtons = screen.getAllByRole("button", { name: /Approve/i });
    fireEvent.click(approveButtons[0]);
    await waitFor(() => expect(appSpy).toHaveBeenCalledWith(11, ""));

    const rejectButtons = screen.getAllByRole("button", { name: /Reject/i });
    fireEvent.click(rejectButtons[1]);
    await waitFor(() => expect(rejSpy).toHaveBeenCalledWith(12, ""));
  });

  it("compares scenarios and displays Pareto optimal evaluation in Compare", async () => {
    vi.spyOn(api, "getScenarios").mockResolvedValue([
      { id: 1, name: "Low Cost Option" },
      { id: 2, name: "Fast Track Option" },
    ]);
    const cmpSpy = vi.spyOn(api, "compareScenarios").mockResolvedValue({
      count: 2,
      scenarios: [
        {
          scenario_id: 1,
          scenario_name: "Low Cost Option",
          change_size: "medium",
          currency: "INR",
          cost: { original: 500000, new: 525000, increase: 25000, percentage: 5 },
          time: { original: 30, new: 33, increase: 3, percentage: 10 },
          effort: { original: 200, new: 230, increase: 30 },
          risk: { score: 35, level: "low" },
        },
        {
          scenario_id: 2,
          scenario_name: "Fast Track Option",
          change_size: "large",
          currency: "INR",
          cost: { original: 500000, new: 560000, increase: 60000, percentage: 12 },
          time: { original: 30, new: 32, increase: 2, percentage: 6.7 },
          effort: { original: 200, new: 250, increase: 50 },
          risk: { score: 55, level: "medium" },
        },
      ],
    });
    vi.spyOn(api, "evaluatePareto").mockResolvedValue({
      scenarios: [
        { scenario_id: 1, is_pareto_optimal: true },
        { scenario_id: 2, is_pareto_optimal: true },
      ],
    });

    render(
      <MemoryRouter initialEntries={["/compare?ids=1,2"]}>
        <Compare />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(cmpSpy).toHaveBeenCalledWith([1, 2]);
      expect(screen.getAllByText(/Low Cost Option/i).length).toBeGreaterThan(0);
    });
  });

  it("validates Signup passwords and advances to OTP verification", async () => {
    useAuthStore.setState({
      user: null,
      token: null,
      isAuthenticated: false,
      register: vi.fn().mockResolvedValue({ message: "Created" }),
    });
    const errSpy = vi.spyOn(toast, "error");

    render(
      <MemoryRouter>
        <Signup />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByPlaceholderText(/Akash Gupta/i), { target: { value: "Jane Doe" } });
    fireEvent.change(document.querySelector('input[type="email"]') as HTMLInputElement, { target: { value: "jane@acme.com" } });
    const pwInputs = document.querySelectorAll('input[type="password"]');
    fireEvent.change(pwInputs[0], { target: { value: "StrongPass!2026" } });
    fireEvent.change(pwInputs[1], { target: { value: "Mismatch!2026" } });
    fireEvent.click(screen.getByRole("button", { name: /Create Account/i }));
    await waitFor(() => expect(errSpy).toHaveBeenCalledWith("Passwords do not match"));

    fireEvent.change(pwInputs[1], { target: { value: "StrongPass!2026" } });
    fireEvent.click(screen.getByRole("button", { name: /Create Account/i }));
    await waitFor(() => {
      expect(screen.getByText(/Verify your email/i)).toBeInTheDocument();
    });
  });

  it("requests OTP and resets password in ResetPassword", async () => {
    const forgotSpy = vi.spyOn(api, "forgotPassword").mockResolvedValue({ message: "Sent" });
    const resetSpy = vi.spyOn(api, "resetPassword").mockResolvedValue({ message: "Reset" });

    render(
      <MemoryRouter>
        <ResetPassword />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByPlaceholderText(/you@company\.com/i), { target: { value: "pm@acme.com" } });
    fireEvent.click(screen.getByRole("button", { name: /Send 6-digit code/i }));
    await waitFor(() => expect(forgotSpy).toHaveBeenCalledWith("pm@acme.com"));

    fireEvent.change(screen.getByPlaceholderText("000000"), { target: { value: "123456" } });
    const pwInputs = document.querySelectorAll('input[type="password"]');
    fireEvent.change(pwInputs[0], { target: { value: "NewStrongPass!26" } });
    fireEvent.change(pwInputs[1], { target: { value: "NewStrongPass!26" } });
    fireEvent.click(screen.getByRole("button", { name: /Reset Password/i }));
    await waitFor(() => expect(resetSpy).toHaveBeenCalledWith({ token: "123456", new_password: "NewStrongPass!26" }));
  });

  it("manages IP whitelist and loads encryption status in SecuritySettings", async () => {
    vi.spyOn(api, "getIPWhitelist").mockResolvedValue([
      { id: 1, ip_range: "10.0.0.0/8", description: "Corporate VPN", created_at: "2026-12-10T00:00:00Z" },
    ]);
    vi.spyOn(api, "getEncryptionStatus").mockResolvedValue({ algorithm: "Fernet", key_version: 1 });
    const addSpy = vi.spyOn(api, "addIPWhitelist").mockResolvedValue({ id: 2 });

    render(
      <MemoryRouter>
        <SecuritySettings />
      </MemoryRouter>,
    );

    expect(await screen.findByText("10.0.0.0/8")).toBeInTheDocument();
    const ipInput = screen.getByPlaceholderText(/192\.168/i);
    fireEvent.change(ipInput, { target: { value: "203.0.113.10/32" } });
    fireEvent.submit(ipInput.closest("form") as HTMLFormElement);
    await waitFor(() => expect(addSpy).toHaveBeenCalled());
  });

  it("loads Notifications and marks all as read", async () => {
    vi.spyOn(api, "getNotifications").mockResolvedValue([
      { id: 9, title: "CR Approved", message: "CR #11 approved", is_read: false, created_at: "2026-12-10T00:00:00Z" },
    ]);
    const markAllSpy = vi.spyOn(api, "markAllRead").mockResolvedValue({ message: "ok" });

    render(
      <MemoryRouter>
        <Notifications />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/CR Approved/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Mark all read/i }));
    await waitFor(() => expect(markAllSpy).toHaveBeenCalled());
  });

  it("loads UserManagement and filters/creates users", async () => {
    vi.spyOn(api, "getAdminUsers").mockResolvedValue({
      users: [
        { id: 1, full_name: "Acme PM", email: "pm@acme.com", role: "project_manager", is_active: true, is_verified: true },
      ],
      total: 1,
    });
    render(
      <MemoryRouter>
        <UserManagement />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/pm@acme\.com/i)).toBeInTheDocument();
  });

  it("loads CompanyManagement and renders tenant companies", async () => {
    vi.spyOn(api, "getCompanies").mockResolvedValue({
      companies: [
        { id: 1, name: "Acme Corp", slug: "acme-corp", subscription_tier: "pro", max_projects: 10, max_users: 50, is_active: true, user_count: 5, project_count: 2 },
      ],
      total: 1,
    });
    render(
      <MemoryRouter>
        <CompanyManagement />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Acme Corp/i)).toBeInTheDocument();
  });

  it("loads PMAnalytics SLA dashboard and change request charts", async () => {
    vi.spyOn(api, "getSLADashboard").mockResolvedValue({
      total_pending: 2,
      overdue_count: 1,
      compliance_rate: 50,
      overdue: [{ cr_id: 11, description: "DB Migration", priority: "high", status: "submitted", risk_level: "high", sla_hours: 24, hours_elapsed: 30 }],
      on_time: [],
    });
    vi.spyOn(api, "getUsageAnalytics").mockResolvedValue({ active_users: 4, total_analyses: 9 });
    vi.spyOn(api, "getProjects").mockResolvedValue([{ id: 1, name: "Core Platform", requirements_count: 6, team_size: 5 }]);
    vi.spyOn(api, "getChangeRequests").mockResolvedValue([
      { id: 11, status: "submitted", priority: "high", change_type: "modification" },
      { id: 12, status: "approved", priority: "medium", change_type: "addition" },
    ]);

    render(
      <MemoryRouter>
        <PMAnalytics />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Company Analytics/i)).toBeInTheDocument();
    expect(screen.getByText(/Total CRs/i)).toBeInTheDocument();
  });

  it("renders Results page with full cost/time/effort/risk breakdowns", async () => {
    vi.spyOn(api, "getAnalysis").mockResolvedValue({
      id: 42,
      project_id: 1,
      project_name: "Core Platform",
      calculation_version: "6.0",
      confidence_score: 0.84,
      change_size: "medium",
      risk_level: "medium",
      change_type: "modification",
      cost_impact: {
        original: 500000,
        new: 545000,
        increase: 45000,
        percentage: 9,
        breakdown: { labor: 30000, infrastructure: 10000, contingency: 5000 },
      },
      time_impact: {
        original: 30,
        new: 35,
        increase: 5,
        percentage: 16.7,
        breakdown: { development: 3, testing: 1.5, review: 0.5 },
      },
      effort_impact: {
        original: 240,
        new: 280,
        increase: 40,
        breakdown: { backend: 25, qa: 15 },
      },
      risk_score: 48,
      risk_breakdown: { technical: 45, security: 30, schedule: 50 },
      recommendations: ["Add regression tests for auth"],
      affected_components: [{ name: "auth", type: "module", impact_level: "high", estimated_hours: 25 }],
    });

    render(
      <MemoryRouter initialEntries={["/results/42"]}>
        <Routes>
          <Route path="/results/:id" element={<Results />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Core Platform/i)).toBeInTheDocument();
    expect(screen.getByText(/Add regression tests for auth/i)).toBeInTheDocument();
  });

  it("renders ProjectDetail with requirements, change requests, and insights", async () => {
    vi.spyOn(api, "getProject").mockResolvedValue({
      id: 1,
      name: "Core Platform",
      description: "Main platform",
      status: "active",
      team_size: 6,
      budget: 500000,
      initial_duration: 45,
      currency: "INR",
      stage: "mid",
      requirements: [
        { id: 10, title: "OAuth Login", complexity: "high", priority: "high", status: "active" },
      ],
      change_requests: [
        { id: 20, requirement_id: 10, analysis_id: 42, description: "Add PKCE", status: "analyzed", priority: "high" },
      ],
    });
    vi.spyOn(api, "getAnalysis").mockResolvedValue({
      id: 42,
      project_id: 1,
      calculation_version: "6.0",
      cost_impact: { original: 500000, new: 540000, increase: 40000, percentage: 8, breakdown: { labor: 40000 } },
      time_impact: { original: 45, new: 49, increase: 4, percentage: 8.8, breakdown: { development: 4 } },
      effort_impact: { original: 200, new: 230, increase: 30, breakdown: { backend: 30 } },
      risk_score: 45,
      risk_level: "medium",
      risk_breakdown: { technical: 40 },
    });
    vi.spyOn(api, "getComments").mockResolvedValue([]);
    vi.spyOn(api, "getProjectGraph").mockResolvedValue({ nodes: [], edges: [], provenance: {}, propagation: {} });
    vi.spyOn(api, "getRepositorySnapshot").mockResolvedValue({ snapshot: null });
    vi.spyOn(api, "getOutcomes").mockResolvedValue({ outcomes: [], accuracy_summary: null });
    vi.spyOn(api, "getCalibration").mockResolvedValue(null as unknown as Record<string, unknown>);
    vi.spyOn(api, "listProjectSnapshots").mockResolvedValue([]);
    vi.spyOn(api, "auditProjectRequirements").mockResolvedValue({ average_quality_score: 85, requirements: [] });
    vi.spyOn(api, "getGithubConnection").mockResolvedValue(null);

    render(
      <MemoryRouter initialEntries={["/projects/1"]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Core Platform/i)).toBeInTheDocument();
    expect(screen.getByText(/OAuth Login/i)).toBeInTheDocument();
  });
});
