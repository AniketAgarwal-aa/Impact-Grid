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

    @staticmethod
    def simulate_multiple(
        project_ctx: Dict[str, Any],
        changes: List[Dict[str, Any]],
        currency: str = "INR",
    ) -> Dict[str, Any]:
        """
        Evaluate multiple simultaneous change requests while deduplicating shared modules
        and shared dependency blast radius so overlapping implementation/testing effort
        is not double-counted.
        """
        individual = [
            ImpactEngineV6.calculate(project_ctx, ch, currency=currency)
            for ch in changes
        ]
        naive_cost = round(sum(float(r["cost_impact"]["increase"]) for r in individual), 2)
        naive_hours = round(sum(float(r["effort_impact"]["increase_hours"]) for r in individual), 2)
        naive_days = sum(int(r["time_impact"]["increase"]) for r in individual)

        seen_modules: set[str] = set()
        shared_modules: set[str] = set()
        for ch in changes:
            for mod in ch.get("affected_modules") or []:
                m_low = str(mod).strip().lower()
                if m_low in seen_modules:
                    shared_modules.add(m_low)
                seen_modules.add(m_low)

        priority_rank = {"low": 1, "medium": 2, "high": 3, "critical": 4}
        max_priority = max(
            (str(ch.get("priority", "medium")).lower() for ch in changes),
            key=lambda p: priority_rank.get(p, 2),
            default="medium",
        )
        combined_change = {
            "change_type": "architectural" if len(changes) >= 3 else str(changes[0].get("change_type", "modification")),
            "priority": max_priority,
            "complexity": "high" if len(seen_modules) >= 3 else "medium",
            "affected_modules": sorted(seen_modules),
        }
        combined = ImpactEngineV6.calculate(project_ctx, combined_change, currency=currency)
        # Ensure combined deduplicated effort is bounded between max(individual) and naive_sum
        max_ind_hrs = max((float(r["effort_impact"]["increase_hours"]) for r in individual), default=0.0)
        dedup_hours = round(min(naive_hours, max(max_ind_hrs, float(combined["effort_impact"]["increase_hours"]))), 2)
        ratio = (dedup_hours / naive_hours) if naive_hours > 0 else 1.0
        dedup_cost = round(naive_cost * ratio, 2)
        dedup_days = max(
            max((int(r["time_impact"]["increase"]) for r in individual), default=0),
            int(round(naive_days * ratio)),
        )
        savings_hours = round(max(0.0, naive_hours - dedup_hours), 2)
        conflicts = ScenarioSimulator.detect_change_conflicts(changes)

        return {
            "change_count": len(changes),
            "currency": currency,
            "engine_version": "6.0",
            "unique_modules": sorted(seen_modules),
            "deduplicated_shared_modules": sorted(shared_modules),
            "conflicts": conflicts,
            "naive_sum": {
                "cost_increase": naive_cost,
                "effort_increase_hours": naive_hours,
                "time_increase_days": naive_days,
            },
            "deduplicated_combined": {
                "cost_increase": dedup_cost,
                "effort_increase_hours": dedup_hours,
                "time_increase_days": dedup_days,
                "deduplication_savings_hours": savings_hours,
                "shared_testing_setup_savings_hours": round(savings_hours * 0.65, 2),
                "independent_implementation_hours": round(max(0.0, dedup_hours - savings_hours * 0.35), 2),
                "risk_score": combined["risk_score"],
                "risk_level": combined["risk_level"],
            },
            "assumptions": [
                "Shared affected_modules across simultaneous CRs share integration and regression testing overhead.",
                "Deduplicated effort is bounded between max(single CR effort) and naive sum of individual CRs.",
            ],
        }

    @staticmethod
    def detect_change_conflicts(changes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Identify overlapping modules or incompatible change types between simultaneous CRs without auto-rejecting."""
        conflicts: List[Dict[str, Any]] = []
        for i in range(len(changes)):
            mods_i = {str(m).strip().lower() for m in (changes[i].get("affected_modules") or []) if str(m).strip()}
            type_i = str(changes[i].get("change_type", "modification")).lower()
            for j in range(i + 1, len(changes)):
                mods_j = {str(m).strip().lower() for m in (changes[j].get("affected_modules") or []) if str(m).strip()}
                overlap = sorted(mods_i & mods_j)
                if not overlap:
                    continue
                type_j = str(changes[j].get("change_type", "modification")).lower()
                severity = "high" if ("removal" in (type_i, type_j) or "architectural" in (type_i, type_j)) else "moderate"
                conflicts.append({
                    "cr_index_a": i,
                    "cr_index_b": j,
                    "shared_modules": overlap,
                    "severity": severity,
                    "kind": "structural_overlap" if severity == "moderate" else "conflicting_modification",
                    "recommendation": f"Coordinate merge order and regression tests for shared module(s): {', '.join(overlap)}.",
                })
        return conflicts

    @staticmethod
    def compute_cpm_schedule(tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Deterministic Critical Path Method (CPM) over a DAG of tasks:
        each task has {id, duration_hours, depends_on: [id, ...]}.
        Returns earliest/latest start & finish, slack, and critical path.
        """
        if not tasks:
            return {"project_duration_hours": 0.0, "critical_path": [], "tasks": []}
        by_id: Dict[str, Dict[str, Any]] = {}
        for t in tasks:
            tid = str(t["id"])
            dur = max(0.0, float(t.get("duration_hours", 0.0)))
            deps = [str(d) for d in (t.get("depends_on") or []) if str(d) != tid]
            by_id[tid] = {"id": tid, "duration_hours": dur, "depends_on": deps, "succ": []}
        for tid, node in by_id.items():
            for dep in node["depends_on"]:
                if dep in by_id:
                    by_id[dep]["succ"].append(tid)

        # Kahn topological order (cycle-safe fallback if cyclic)
        indeg = {tid: sum(1 for d in n["depends_on"] if d in by_id) for tid, n in by_id.items()}
        queue = [tid for tid, deg in indeg.items() if deg == 0]
        topo: List[str] = []
        while queue:
            curr = queue.pop(0)
            topo.append(curr)
            for nxt in by_id[curr]["succ"]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        has_cycle = len(topo) != len(by_id)
        if has_cycle:
            topo = list(by_id.keys())

        es: Dict[str, float] = {}
        ef: Dict[str, float] = {}
        for tid in topo:
            preds = [d for d in by_id[tid]["depends_on"] if d in ef]
            es[tid] = max((ef[d] for d in preds), default=0.0)
            ef[tid] = round(es[tid] + by_id[tid]["duration_hours"], 4)

        total_dur = round(max(ef.values(), default=0.0), 4)
        ls: Dict[str, float] = {}
        lf: Dict[str, float] = {}
        for tid in reversed(topo):
            succs = [s for s in by_id[tid]["succ"] if s in ls]
            lf[tid] = min((ls[s] for s in succs), default=total_dur)
            ls[tid] = round(lf[tid] - by_id[tid]["duration_hours"], 4)

        out_tasks = []
        critical_path = []
        for tid in topo:
            slack = round(max(0.0, ls[tid] - es[tid]), 4)
            is_crit = slack <= 1e-6 and by_id[tid]["duration_hours"] > 0
            if is_crit:
                critical_path.append(tid)
            out_tasks.append({
                "id": tid,
                "duration_hours": by_id[tid]["duration_hours"],
                "earliest_start": es[tid],
                "earliest_finish": ef[tid],
                "latest_start": ls[tid],
                "latest_finish": lf[tid],
                "slack_hours": slack,
                "is_critical": is_crit,
            })
        return {
            "project_duration_hours": total_dur,
            "has_cycle": has_cycle,
            "critical_path": critical_path,
            "tasks": out_tasks,
        }

    @staticmethod
    def compute_rcpsp_schedule(
        tasks: List[Dict[str, Any]],
        max_parallel_tasks: int = 2,
        delay_cost_per_day: float = 0.0,
    ) -> Dict[str, Any]:
        """
        Resource-Constrained Project Scheduling (RCPSP) using critical-path slack priority.
        Respects both dependency precedence and max_parallel_tasks capacity.
        """
        cpm = ScenarioSimulator.compute_cpm_schedule(tasks)
        if cpm.get("has_cycle") or not tasks:
            return {
                "feasible": not cpm.get("has_cycle"),
                "has_cycle": cpm.get("has_cycle", False),
                "unconstrained_duration_hours": cpm.get("project_duration_hours", 0.0),
                "constrained_duration_hours": cpm.get("project_duration_hours", 0.0),
                "capacity_delay_hours": 0.0,
                "estimated_cost_of_delay": 0.0,
                "max_parallel_tasks": max(1, int(max_parallel_tasks)),
                "tasks": [],
            }

        cap = max(1, int(max_parallel_tasks))
        cpm_map = {t["id"]: t for t in cpm["tasks"]}
        deps_map = {
            str(t["id"]): [str(d) for d in (t.get("depends_on") or []) if str(d) in cpm_map and str(d) != str(t["id"])]
            for t in tasks
        }

        unscheduled = set(cpm_map.keys())
        running: List[Dict[str, Any]] = []
        completed: Dict[str, float] = {}
        scheduled_out: List[Dict[str, Any]] = []
        now = 0.0

        while unscheduled or running:
            # Complete tasks finishing at earliest finish time if needed
            ready = [
                tid
                for tid in unscheduled
                if all(d in completed and completed[d] <= now for d in deps_map[tid])
            ]
            # Sort ready tasks by smallest slack (critical path first), then earliest start
            ready.sort(key=lambda tid: (cpm_map[tid]["slack_hours"], cpm_map[tid]["earliest_start"], tid))

            while ready and len(running) < cap:
                tid = ready.pop(0)
                unscheduled.remove(tid)
                dur = cpm_map[tid]["duration_hours"]
                finish = round(now + dur, 4)
                running.append({"id": tid, "start": now, "finish": finish, "duration_hours": dur})

            if not running:
                break
            next_t = min(r["finish"] for r in running)
            now = next_t
            still_running = []
            for r in running:
                if r["finish"] <= now + 1e-9:
                    completed[r["id"]] = r["finish"]
                    es_unconstrained = cpm_map[r["id"]]["earliest_start"]
                    scheduled_out.append({
                        "id": r["id"],
                        "duration_hours": r["duration_hours"],
                        "scheduled_start": round(r["start"], 4),
                        "scheduled_finish": round(r["finish"], 4),
                        "unconstrained_earliest_start": es_unconstrained,
                        "resource_delayed": r["start"] > es_unconstrained + 1e-6,
                        "is_critical_unconstrained": cpm_map[r["id"]]["is_critical"],
                    })
                else:
                    still_running.append(r)
            running = still_running

        constrained_dur = round(max((t["scheduled_finish"] for t in scheduled_out), default=0.0), 4)
        unconstrained_dur = float(cpm["project_duration_hours"])
        cap_delay = round(max(0.0, constrained_dur - unconstrained_dur), 4)
        cod = round((cap_delay / 8.0) * max(0.0, float(delay_cost_per_day)), 2)

        return {
            "feasible": True,
            "has_cycle": False,
            "unconstrained_duration_hours": unconstrained_dur,
            "constrained_duration_hours": constrained_dur,
            "capacity_delay_hours": cap_delay,
            "estimated_cost_of_delay": cod,
            "max_parallel_tasks": cap,
            "critical_path": cpm["critical_path"],
            "tasks": sorted(scheduled_out, key=lambda x: (x["scheduled_start"], x["id"])),
            "assumptions": [
                f"Capacity limit: at most {cap} concurrent task(s).",
                "Priority rule: minimum unconstrained CPM slack first (heuristic, not global MILP optimum).",
            ],
        }
