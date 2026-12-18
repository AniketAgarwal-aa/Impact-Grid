import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Login from "@/pages/Login";
import NewAnalysis from "@/pages/NewAnalysis";
import Reports from "@/pages/Reports";
import Scenarios from "@/pages/Scenarios";
import MLResearch from "@/pages/MLResearch";
import { InteractiveDependencyGraph } from "@/components/projects/InteractiveDependencyGraph";
import { ProjectEngineeringInsights } from "@/components/projects/ProjectEngineeringInsights";
import { api } from "@/services/api";
import { toast } from "@/components/common/Toast";
import { useAuthStore } from "@/stores/authStore";

describe("Core pages rendering & interactive workflows", () => {
  beforeEach(() => {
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

  it("renders Login page with role selector and form controls", () => {
    useAuthStore.setState({ user: null, token: null, isAuthenticated: false });
    render(
      <MemoryRouter>
        <Login />
      </MemoryRouter>,
    );
    expect(screen.getByPlaceholderText(/your@email\.com/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
  });

  it("loads projects on NewAnalysis step 1", async () => {
    vi.spyOn(api, "getProjects").mockResolvedValue([
      {
        id: 1,
        name: "Core Platform",
        team_size: 6,
        total_budget: 500000,
        timeline_days: 45,
        stage: "mid",
        currency: "INR",
      },
    ]);

    render(
      <MemoryRouter>
        <NewAnalysis />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Core Platform/i)).toBeInTheDocument();
    });
  });

  it("loads Scenarios page and renders Monte Carlo simulation controls", async () => {
    vi.spyOn(api, "getScenarios").mockResolvedValue([
      {
        id: 10,
        name: "Baseline Scenario",
        analysis_id: 1,
        cost_increase: 45000,
        time_increase: 5,
        risk_score: 42,
        currency: "INR",
      },
    ]);

    render(
      <MemoryRouter>
        <Scenarios />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Baseline Scenario/i })).toBeInTheDocument();
    });
  });

  it("loads Reports page with project export options", async () => {
    vi.spyOn(api, "getProjects").mockResolvedValue([
      { id: 1, name: "Core Platform", status: "active", currency: "INR", budget: 500000 },
    ]);
    vi.spyOn(api, "getTeamReport").mockResolvedValue({
      total_members: 5,
      total_projects: 1,
      total_change_requests: 3,
    });

    render(
      <MemoryRouter>
        <Reports />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Core Platform/i)).toBeInTheDocument();
    });
  });

  it("renders InteractiveDependencyGraph and switches to accessible table view", async () => {
    render(
      <InteractiveDependencyGraph
        nodes={[
          { id: "req:1", label: "OAuth Login", kind: "requirement" },
          { id: "mod:auth", label: "authentication", kind: "module" },
        ]}
        edges={[{ from: "req:1", to: "mod:auth", relation: "impacts", provenance: "explicit", weight: 1 }]}
      />,
    );

    expect(screen.getByRole("img", { name: /Interactive dependency propagation graph/i })).toBeInTheDocument();
    const toggleBtn = screen.getByRole("button", { name: /Accessible Table/i });
    fireEvent.click(toggleBtn);
    await waitFor(() => {
      expect(screen.getByRole("table")).toBeInTheDocument();
      expect(screen.getByText("req:1")).toBeInTheDocument();
    });
  });

  it("loads MLResearch page with registry models and feasibility matrix", async () => {
    vi.spyOn(api, "getMLModels").mockResolvedValue({
      version: "6.0.0",
      models: [
        {
          name: "effort_cocomo_nasa_v1",
          task: "project_level_effort_cocomo_nasa",
          model_name: "random_forest",
          status: "approved",
          artifact_path: "ml/artifacts/effort_cocomo_nasa_v1.joblib",
          artifact_size_kb: 174.21,
          sha256: "abc123",
          metrics: { mae: 374.659, r2: 0.4291 },
        },
      ],
    });
    vi.spyOn(api, "getMLEvaluation").mockResolvedValue({
      generated_at: "2026-12-07T00:00:00Z",
      seed: 42,
      hardware_target: "Apple Silicon ARM64 / 8GB RAM / CPU-only",
      task_feasibility_summary: {
        task_A_project_effort_cocomo_nasa: "approved",
        task_B_schedule_duration_ml: "not_applicable_blocked_no_observed_duration_labels",
      },
      experiments: {},
    });

    render(
      <MemoryRouter>
        <MLResearch />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/ML Research & Model Governance/i)).toBeInTheDocument();
      expect(screen.getByText("effort_cocomo_nasa_v1")).toBeInTheDocument();
    });
  });

  it("runs Multi-Change Simultaneous Impact simulation on Scenarios page", async () => {
    vi.spyOn(api, "getScenarios").mockResolvedValue([]);
    vi.spyOn(api, "getProjects").mockResolvedValue([
      { id: 1, name: "Core Platform", currency: "INR", team_size: 5, total_budget: 500000, timeline_days: 30 },
    ]);
    vi.spyOn(api, "getChangeRequests").mockResolvedValue([
      { id: 101, description: "Add OAuth2 flow", status: "analyzed", priority: "high" },
      { id: 102, description: "Update session store", status: "submitted", priority: "medium" },
    ]);
    const simMultiSpy = vi.spyOn(api, "simulateMultiple").mockResolvedValue({
      change_count: 2,
      currency: "INR",
      unique_modules: ["auth", "session"],
      deduplicated_shared_modules: ["auth"],
      naive_sum: { cost_increase: 90000, effort_increase_hours: 120, time_increase_days: 14 },
      deduplicated_combined: {
        cost_increase: 72000,
        effort_increase_hours: 95,
        time_increase_days: 11,
        deduplication_savings_hours: 25,
        shared_testing_setup_savings_hours: 16.25,
        independent_implementation_hours: 86.25,
        risk_score: 48,
        risk_level: "medium",
      },
      assumptions: ["Shared integration testing overhead deduplicated."],
      conflicts: [
        {
          severity: "moderate",
          shared_modules: ["auth"],
          recommendation: "Coordinate regression tests for auth.",
        },
      ],
    });
    const cpmSpy = vi.spyOn(api, "computeCpmSchedule").mockResolvedValue({
      project_id: 1,
      project_duration_hours: 40,
      critical_path: ["CR-101", "CR-102"],
      tasks: [
        { id: "CR-101", duration_hours: 16, earliest_start: 0, earliest_finish: 16, latest_start: 0, latest_finish: 16, slack_hours: 0, is_critical: true },
        { id: "CR-102", duration_hours: 24, earliest_start: 16, earliest_finish: 40, latest_start: 16, latest_finish: 40, slack_hours: 0, is_critical: true },
      ],
    });
    const rcpspSpy = vi.spyOn(api, "computeRcpspSchedule").mockResolvedValue({
      project_id: 1,
      feasible: true,
      max_parallel_tasks: 2,
      unconstrained_duration_hours: 40,
      constrained_duration_hours: 40,
    });

    render(
      <MemoryRouter>
        <Scenarios />
      </MemoryRouter>,
    );

    const cr1 = await screen.findByText(/Add OAuth2 flow/i);
    const cr2 = await screen.findByText(/Update session store/i);
    fireEvent.click(cr1);
    fireEvent.click(cr2);

    const runBtn = screen.getByRole("button", { name: /Simulate Combined/i });
    fireEvent.click(runBtn);

    await waitFor(() => {
      expect(simMultiSpy).toHaveBeenCalledWith(1, [101, 102]);
      expect(screen.getByText(/Shared-Work Savings/i)).toBeInTheDocument();
      expect(screen.getByText(/25 hrs/i)).toBeInTheDocument();
      expect(screen.getByText(/Overlap & Potential Conflict Intelligence/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Compute Critical Path/i }));
    await waitFor(() => {
      expect(cpmSpy).toHaveBeenCalled();
      expect(rcpspSpy).toHaveBeenCalled();
      expect(screen.getByText(/Critical Path Schedule/i)).toBeInTheDocument();
    });
  });

  it("displays error feedback when Login fails", async () => {
    useAuthStore.setState({ user: null, token: null, isAuthenticated: false });
    vi.spyOn(api, "login").mockRejectedValue(new Error("Invalid email or password"));
    const toastErrSpy = vi.spyOn(toast, "error");

    render(
      <MemoryRouter>
        <Login />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByPlaceholderText(/your@email\.com/i), {
      target: { value: "bad@example.com" },
    });
    fireEvent.change(screen.getByPlaceholderText(/••••••••/i), {
      target: { value: "WrongPass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(toastErrSpy).toHaveBeenCalledWith("Invalid email or password");
    });
  });

  it("renders ProjectEngineeringInsights and submits an Evidence Assistant query", async () => {
    vi.spyOn(api, "getProjectGraph").mockResolvedValue({
      nodes: [{ id: "req:1", label: "Auth", kind: "requirement" }],
      edges: [],
      provenance: { explicit: 0 },
      propagation: { has_cycles: false, bottlenecks: [], affected_nodes_count: 1 },
    });
    vi.spyOn(api, "getRepositorySnapshot").mockResolvedValue({ snapshot: null });
    vi.spyOn(api, "getOutcomes").mockResolvedValue({ outcomes: [], accuracy_summary: null });
    vi.spyOn(api, "getCalibration").mockResolvedValue(null as unknown as Record<string, unknown>);
    vi.spyOn(api, "listProjectSnapshots").mockResolvedValue([
      { id: 7, version_number: 1, state_hash: "deadbeef1234", created_at: "2026-12-10T00:00:00Z", label: "Baseline v1" },
    ]);
    vi.spyOn(api, "auditProjectRequirements").mockResolvedValue({ average_quality_score: 88, requirements: [] });
    vi.spyOn(api, "getGithubConnection").mockResolvedValue(null);
    const askSpy = vi.spyOn(api, "askAssistant").mockResolvedValue({
      project_id: 1,
      read_only: true,
      answer: "Cost drivers are dominated by labor.",
      citations: [{ type: "impact_analysis", id: 5, label: "ImpactAnalysis #5" }],
    });

    render(
      <MemoryRouter>
        <ProjectEngineeringInsights
          projectId={1}
          requirements={[{ id: 1, title: "Auth Service" }]}
          changeRequests={[{ id: 10, description: "Add SSO", status: "analyzed" }]}
          onUpdated={vi.fn()}
        />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: /Evidence Assistant/i }));
    const input = await screen.findByPlaceholderText(/Ask about dependencies/i);
    fireEvent.change(input, { target: { value: "Why did cost increase?" } });
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    await waitFor(() => {
      expect(askSpy).toHaveBeenCalledWith(1, "Why did cost increase?");
      expect(screen.getByText(/Cost drivers are dominated by labor\./i)).toBeInTheDocument();
      expect(screen.getByText(/ImpactAnalysis #5/i)).toBeInTheDocument();
    });
  });
});
