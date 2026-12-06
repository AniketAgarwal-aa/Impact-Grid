"""
Monte Carlo & Pareto Scenario Simulator (v6.0)
Seeded, reproducible correlated simulation with sensitivity analysis and Pareto trade-offs.
"""

from typing import Any, Dict, List

import numpy as np
from scipy.stats import spearmanr

from .impact_v6 import ImpactEngineV6


class ScenarioSimulator:
    """Assumption-based Monte Carlo simulator with deterministic seeding and correlated shocks."""

    # Correlation matrix across [scope_factor, team_efficiency_factor, rework_factor, infra_factor]
    CORR_MATRIX = np.array([
        [1.00, -0.25, 0.55, 0.35],
        [-0.25, 1.00, -0.35, -0.10],
        [0.55, -0.35, 1.00, 0.25],
        [0.35, -0.10, 0.25, 1.00],
    ])

    @classmethod
    def simulate(
        cls,
        project: Dict[str, Any],
        change: Dict[str, Any],
        *,
        currency: str = "INR",
        n_iterations: int = 1000,
        seed: int = 42,
        scope_multiplier: float = 1.0,
        team_size_override: int | None = None,
        approval_delay_days: int = 0,
        dependency_failure_prob: float = 0.10,
        testing_overhead_mult: float = 1.0,
        infra_cost_mult: float = 1.0,
        budget_limit: float | None = None,
        timeline_limit_days: int | None = None,
        db=None,
    ) -> Dict[str, Any]:
        n_iterations = max(100, min(5000, int(n_iterations)))
        sim_project = {**project}
        if team_size_override is not None:
            sim_project["team_size"] = max(1, int(team_size_override))

        base = ImpactEngineV6.calculate(sim_project, change, currency=currency, db=db)
        base_cost = float(base["cost_impact"]["increase"])
        base_days = float(base["time_impact"]["increase"])
        base_effort_hrs = float(base["effort_impact"].get("increase_hours") or base["effort_impact"]["increase"] * 8)
        base_risk = float(base["risk_score"])

        rng = np.random.default_rng(seed)
        chol = np.linalg.cholesky(cls.CORR_MATRIX)
        z = rng.standard_normal((n_iterations, 4)) @ chol.T

        # Lognormal positive multipliers centered around scenario overrides
        scope_shocks = np.clip(np.exp(0.18 * z[:, 0]) * scope_multiplier, 0.5, 3.0)
        eff_shocks = np.clip(np.exp(0.12 * z[:, 1]), 0.65, 1.6)
        rework_shocks = np.clip(np.exp(0.20 * z[:, 2]) * testing_overhead_mult, 0.6, 2.8)
        infra_shocks = np.clip(np.exp(0.15 * z[:, 3]) * infra_cost_mult, 0.7, 2.5)
        dep_failures = rng.binomial(1, max(0.0, min(0.95, dependency_failure_prob)), size=n_iterations)

        effort_samples = base_effort_hrs * scope_shocks * (0.75 + 0.25 * rework_shocks) * (1.0 + 0.35 * dep_failures) / eff_shocks
        days_samples = np.ceil(
            (base_days * scope_shocks * (0.7 + 0.3 * rework_shocks) / eff_shocks)
            + approval_delay_days
            + dep_failures * 3.0
        )
        cost_samples = base_cost * (
            0.70 * scope_shocks * rework_shocks / np.sqrt(eff_shocks)
            + 0.30 * infra_shocks
        ) * (1.0 + 0.25 * dep_failures)
        risk_samples = np.clip(
            base_risk * (0.75 + 0.25 * scope_shocks) + dep_failures * 12.0 + approval_delay_days * 0.5,
            0.0,
            100.0,
        )

        def pcts(arr: np.ndarray) -> Dict[str, float]:
            return {
                "min": round(float(np.min(arr)), 2),
                "p10": round(float(np.percentile(arr, 10)), 2),
                "p50": round(float(np.percentile(arr, 50)), 2),
                "p80": round(float(np.percentile(arr, 80)), 2),
                "p90": round(float(np.percentile(arr, 90)), 2),
                "max": round(float(np.max(arr)), 2),
                "mean": round(float(np.mean(arr)), 2),
                "std": round(float(np.std(arr)), 2),
            }

        # Sensitivity analysis via Spearman rank correlation
        factors = {
            "scope_variation": scope_shocks,
            "team_efficiency": eff_shocks,
            "testing_and_rework": rework_shocks,
            "infrastructure_variation": infra_shocks,
            "dependency_failure": dep_failures.astype(float),
        }
        sensitivity = []
        for fname, farr in factors.items():
            if np.std(farr) > 0:
                corr_c, _ = spearmanr(farr, cost_samples)
                corr_t, _ = spearmanr(farr, days_samples)
                sensitivity.append({
                    "factor": fname,
                    "cost_correlation": round(float(corr_c), 4),
                    "duration_correlation": round(float(corr_t), 4),
                })
        sensitivity.sort(key=lambda x: abs(x["cost_correlation"]), reverse=True)

        # Histogram bins for distribution chart (10 bins)
        hist_counts, hist_edges = np.histogram(cost_samples, bins=10)
        cost_distribution = [
            {
                "range_start": round(float(hist_edges[i]), 2),
                "range_end": round(float(hist_edges[i + 1]), 2),
                "count": int(hist_counts[i]),
            }
            for i in range(len(hist_counts))
        ]

        budget_exceed_prob = (
            round(float(np.mean(cost_samples > budget_limit)), 4)
            if budget_limit is not None and budget_limit > 0
            else None
        )
        timeline_exceed_prob = (
            round(float(np.mean(days_samples > timeline_limit_days)), 4)
            if timeline_limit_days is not None and timeline_limit_days > 0
            else None
        )

        # Scenario presets summary (best / expected / worst)
        return {
            "seed": seed,
            "iterations": n_iterations,
            "currency": currency,
            "is_assumption_based_simulation": True,
            "disclaimer": "Probabilities and quantiles are generated from parametric Monte Carlo assumptions (correlated lognormal shocks and Bernoulli dependency failures), not empirical guarantees.",
            "baseline_deterministic": {
                "cost_increase": base_cost,
                "time_increase_days": base_days,
                "effort_increase_hours": base_effort_hrs,
                "risk_score": base_risk,
            },
            "quantiles": {
                "cost_increase": pcts(cost_samples),
                "time_increase_days": pcts(days_samples),
                "effort_increase_hours": pcts(effort_samples),
                "risk_score": pcts(risk_samples),
            },
            "scenarios": {
                "best_case": {
                    "cost_increase": round(float(np.percentile(cost_samples, 10)), 2),
                    "time_increase_days": int(np.ceil(np.percentile(days_samples, 10))),
                    "effort_hours": round(float(np.percentile(effort_samples, 10)), 2),
                    "risk_score": round(float(np.percentile(risk_samples, 10)), 1),
                },
                "expected": {
                    "cost_increase": round(float(np.percentile(cost_samples, 50)), 2),
                    "time_increase_days": int(np.ceil(np.percentile(days_samples, 50))),
                    "effort_hours": round(float(np.percentile(effort_samples, 50)), 2),
                    "risk_score": round(float(np.percentile(risk_samples, 50)), 1),
                },
                "worst_case": {
                    "cost_increase": round(float(np.percentile(cost_samples, 90)), 2),
                    "time_increase_days": int(np.ceil(np.percentile(days_samples, 90))),
                    "effort_hours": round(float(np.percentile(effort_samples, 90)), 2),
                    "risk_score": round(float(np.percentile(risk_samples, 90)), 1),
                },
            },
            "constraint_probabilities": {
                "prob_exceed_budget_limit": budget_exceed_prob,
                "prob_exceed_timeline_limit": timeline_exceed_prob,
            },
            "sensitivity": sensitivity,
            "cost_distribution": cost_distribution,
        }

    @staticmethod
    def pareto_frontier(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Identify Pareto-optimal alternatives minimizing (cost_increase, time_increase, risk_score).
        A candidate is dominated if another candidate is <= on all 3 and strictly < on at least 1.
        """
        annotated = []
        for idx, c in enumerate(candidates):
            cost = float(c.get("cost_increase", 0))
            days = float(c.get("time_increase", 0))
            risk = float(c.get("risk_score", 0))
            dominated = False
            for jdx, other in enumerate(candidates):
                if idx == jdx:
                    continue
                oc = float(other.get("cost_increase", 0))
                od = float(other.get("time_increase", 0))
                orisk = float(other.get("risk_score", 0))
                if oc <= cost and od <= days and orisk <= risk and (oc < cost or od < days or orisk < risk):
                    dominated = True
                    break
            annotated.append({**c, "is_pareto_optimal": not dominated})
        return annotated
