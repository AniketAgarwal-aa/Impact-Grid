"""Unit & Property-Based Tests for Impact Engine v6.0, Graph Engine, Repo Intel & Simulator."""

import math

from hypothesis import given, settings
from hypothesis import strategies as st

from app.calculators import ImpactCalculator
from app.core.config import ROOT_DIR
from app.database import SessionLocal
from app.engines.graph_engine import DependencyGraphEngine
from app.engines.repo_intel import RepositoryIntelligenceEngine
from app.engines.simulator import ScenarioSimulator
from app.models import Project, Requirement, RequirementDependency


def test_v6_vs_v5_dimensional_and_reconciliation_invariants():
    proj = {
        "team_size": 6,
        "total_budget": 800000,
        "timeline_days": 60,
        "stage": "mid",
        "currency": "INR",
    }
    change = {
        "change_type": "modification",
        "priority": "high",
        "complexity": "high",
        "affected_modules": ["authentication", "database", "api_gateway"],
    }

    v6 = ImpactCalculator.calculate(proj, change, currency="INR", engine_version="6.0")
    v5 = ImpactCalculator.calculate(proj, change, currency="INR", engine_version="5.0")

    assert v6["calculation_version"] == "6.0"
    assert v6["effort_unit"] == "person_days"
    assert v5["calculation_version"] == "5.0-legacy"

    # Reconcile cost breakdown sum against total cost increase
    bd_sum = sum(v6["cost_impact"]["breakdown"].values())
    assert math.isclose(bd_sum, v6["cost_impact"]["increase"], rel_tol=0.02, abs_tol=2.0)

    # PERT three-point bounds
    eff_bounds = v6["engine_metadata"]["uncertainty_bounds"]["effort_hours"]
    assert eff_bounds["optimistic"] <= eff_bounds["p50_expected"] <= eff_bounds["p80"] <= eff_bounds["p90"] <= eff_bounds["pessimistic"]
    cost_bounds = v6["engine_metadata"]["uncertainty_bounds"]["cost_increase"]
    assert cost_bounds["p50_expected"] <= cost_bounds["p80"] <= cost_bounds["p90"]


@given(
    team_size=st.integers(min_value=1, max_value=40),
    budget=st.floats(min_value=10000, max_value=5_000_000, allow_nan=False, allow_infinity=False),
    timeline=st.integers(min_value=5, max_value=365),
    stage=st.sampled_from(["early", "mid", "late", "maintenance"]),
    change_type=st.sampled_from(["addition", "modification", "removal", "enhancement"]),
    priority=st.sampled_from(["low", "medium", "high", "critical"]),
)
@settings(max_examples=40)
def test_impact_v6_property_invariants(team_size, budget, timeline, stage, change_type, priority):
    proj = {
        "team_size": team_size,
        "total_budget": budget,
        "timeline_days": timeline,
        "stage": stage,
        "currency": "INR",
    }
    base_change = {
        "change_type": change_type,
        "priority": priority,
        "complexity": "medium",
        "affected_modules": ["api"],
    }
    more_modules_change = {
        **base_change,
        "affected_modules": ["api", "database", "authentication", "payment"],
    }

    r1 = ImpactCalculator.calculate(proj, base_change, engine_version="6.0")
    r2 = ImpactCalculator.calculate(proj, more_modules_change, engine_version="6.0")

    assert math.isfinite(r1["cost_impact"]["increase"]) and r1["cost_impact"]["increase"] >= 0
    assert math.isfinite(r1["effort_impact"]["increase"]) and r1["effort_impact"]["increase"] >= 0
    assert r1["time_impact"]["increase"] >= 0
    assert 0 <= r1["risk_score"] <= 100
    assert r2["effort_impact"]["increase"] >= r1["effort_impact"]["increase"]


def test_dependency_graph_scc_cycle_condensation():
    db = SessionLocal()
    try:
        p = Project(
            name="Cycle Graph Project",
            team_size=4,
            budget=100000,
            initial_duration=20,
            stage="mid",
            currency="INR",
        )
        db.add(p)
        db.flush()
        r1 = Requirement(project_id=p.id, title="R1", complexity="medium", priority="medium")
        r2 = Requirement(project_id=p.id, title="R2", complexity="medium", priority="medium")
        r3 = Requirement(project_id=p.id, title="R3", complexity="medium", priority="medium")
        db.add_all([r1, r2, r3])
        db.flush()

        # Create cycle R1 -> R2 -> R3 -> R1
        db.add_all([
            RequirementDependency(requirement_id=r1.id, depends_on_id=r2.id, dependency_type="depends_on"),
            RequirementDependency(requirement_id=r2.id, depends_on_id=r3.id, dependency_type="depends_on"),
            RequirementDependency(requirement_id=r3.id, depends_on_id=r1.id, dependency_type="depends_on"),
        ])
        db.commit()

        prop = DependencyGraphEngine.analyze_change_propagation(
            db=db,
            project_id=p.id,
            requirement_id=r1.id,
            affected_modules=["authentication"],
        )
        req_graph = prop["requirement_graph"]
        assert req_graph["has_cycles"] is True
        assert req_graph["total_affected_nodes"] >= 3
        assert prop["combined_blast_radius"] >= 1.0
    finally:
        db.rollback()
        db.close()


def test_repo_intel_scans_workspace_codebase():
    report = RepositoryIntelligenceEngine.analyze_local_repository(
        str(ROOT_DIR),
        change_keywords=["auth", "calculator", "database"],
        affected_modules=["authentication", "database"],
    )
    assert report["files_scanned"] >= 20
    assert report["test_files_count"] >= 2
    assert report["api_endpoints_count"] >= 10
    assert report["average_cyclomatic_complexity"] > 0
    assert len(report["dependency_edges"]) >= 1


def test_monte_carlo_determinism_and_pareto_frontier():
    proj = {"team_size": 5, "total_budget": 500000, "timeline_days": 45, "stage": "mid"}
    chg = {"change_type": "modification", "priority": "high", "complexity": "high", "affected_modules": ["api", "database"]}

    s1 = ScenarioSimulator.simulate(proj, chg, n_iterations=300, seed=42)
    s2 = ScenarioSimulator.simulate(proj, chg, n_iterations=300, seed=42)

    assert s1["quantiles"]["cost_increase"]["p50"] == s2["quantiles"]["cost_increase"]["p50"]
    assert s1["quantiles"]["cost_increase"]["p10"] <= s1["quantiles"]["cost_increase"]["p50"] <= s1["quantiles"]["cost_increase"]["p90"]
    assert s1["quantiles"]["time_increase_days"]["p10"] <= s1["quantiles"]["time_increase_days"]["p50"] <= s1["quantiles"]["time_increase_days"]["p90"]
    assert len(s1["sensitivity"]) >= 3

    pareto = ScenarioSimulator.pareto_frontier([
        {"scenario_id": 1, "cost_increase": 100, "time_increase": 10, "risk_score": 20},
        {"scenario_id": 2, "cost_increase": 150, "time_increase": 15, "risk_score": 40},  # strictly dominated by 1
        {"scenario_id": 3, "cost_increase": 80, "time_increase": 14, "risk_score": 25},   # trade-off (cheaper than 1)
    ])
    by_id = {item["scenario_id"]: item["is_pareto_optimal"] for item in pareto}
    assert by_id[1] is True
    assert by_id[2] is False
    assert by_id[3] is True


@given(
    team_size=st.integers(min_value=-5, max_value=25),
    budget=st.floats(min_value=-1000, max_value=2_000_000, allow_nan=False, allow_infinity=False),
    timeline=st.integers(min_value=-5, max_value=180),
)
@settings(max_examples=30)
def test_impact_v6_zero_negative_and_breakdown_reconciliation(team_size, budget, timeline):
    proj = {
        "team_size": team_size,
        "total_budget": budget,
        "timeline_days": timeline,
        "stage": "mid",
        "currency": "INR",
    }
    chg = {
        "change_type": "modification",
        "priority": "medium",
        "complexity": "medium",
        "affected_modules": ["api", "API", "database"],
    }
    res = ImpactCalculator.calculate(proj, chg, engine_version="6.0")
    assert sum(res["time_impact"]["breakdown"].values()) == res["time_impact"]["increase"]
    assert sum(res["effort_impact"]["breakdown"].values()) == res["effort_impact"]["increase"]

    dedup = ImpactCalculator.calculate(
        proj,
        {**chg, "affected_modules": ["api", "database"]},
        engine_version="6.0",
    )
    assert res["cost_impact"]["increase"] == dedup["cost_impact"]["increase"]
    assert res["effort_impact"]["increase"] == dedup["effort_impact"]["increase"]


def test_hybrid_predictor_refuses_incomplete_jm1_schema():
    from app.engines.hybrid_predictor import HybridImpactPredictor

    proj = {"team_size": 4, "total_budget": 200000, "timeline_days": 30, "stage": "mid"}
    chg = {"change_type": "modification", "priority": "medium", "affected_modules": ["api"]}
    res = HybridImpactPredictor.predict(
        proj,
        chg,
        repo_metrics={"loc": 120, "v(g)": 8},  # Missing 19 Halstead/McCabe features
    )
    assert res["ml_advisory"]["defect_risk"] is None
    assert "Incomplete JM1 static metric schema" in (res["ml_advisory"]["defect_risk_fallback_reason"] or "")
