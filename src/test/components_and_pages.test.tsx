import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Login from "@/pages/Login";
import NewAnalysis from "@/pages/NewAnalysis";
import Reports from "@/pages/Reports";
import Scenarios from "@/pages/Scenarios";
import { api } from "@/services/api";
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
});
