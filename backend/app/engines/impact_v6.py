"""
Impact Grid v6.0 - Scientific Deterministic Calculation Engine
Fixes v5.0 dimensional, scaling, discontinuity, double-counting, and reconciliation flaws.
"""

import math
from typing import Any, Dict, List

from .calculator_v5 import ImpactCalculatorV5
from .graph_engine import DependencyGraphEngine, deduplicate_modules


class ImpactEngineV6:
    """
    Versioned v6.0 deterministic calculation engine.
    Units:
      - Effort: person-hours (and person-days = person-hours / 8.0)
      - Schedule / Time: calendar days
      - Cost: project currency (reconciled sum of breakdown line items)
    """

    VERSION = "6.0"

    COMPLEXITY_SCALE = {
        "very_low": 0.45,
        "low": 0.75,
        "medium": 1.00,
        "high": 1.45,
        "very_high": 2.00,
    }
    CHANGE_TYPE_SCALE = {
        "removal": 0.70,
        "optimization": 0.85,
        "modification": 1.00,
        "refactor": 1.15,
        "addition": 1.30,
    }
    PRIORITY_OVERHEAD = {
        "low": 0.95,
        "medium": 1.00,
        "high": 1.10,
        "critical": 1.22,
        "emergency": 1.35,
    }
    STAGE_REWORK = {
        "early": 0.85,
        "mid": 1.00,
        "late": 1.35,
    }

    # Baseline direct implementation effort (person-hours) per canonical module
    MODULE_HOURS = {
        "authentication": 36,
        "database": 28,
        "api": 28,
        "frontend": 20,
        "backend": 34,
        "reports": 14,
        "notification": 12,
        "payment": 44,
        "search": 22,
        "analytics": 26,
        "mobile": 30,
        "security": 42,
        "infrastructure": 30,
        "devops": 20,
        "testing": 16,
        "integration": 32,
        "documentation": 10,
    }

    @classmethod
    def calculate(
        cls,
        project: Dict[str, Any],
        change: Dict[str, Any],
        currency: str = "INR",
        db=None,
    ) -> Dict[str, Any]:
        team_size = max(1, int(project.get("team_size") or 1))
        timeline_days = max(1, int(project.get("timeline_days") or project.get("initial_duration") or 30))
        total_budget = max(
            0.0,
            float(
                project.get("total_budget")
                or project.get("budget")
                or (float(project.get("cost_per_day") or 0) * timeline_days)
            ),
        )
        stage = (project.get("stage") or "mid").lower()

        change_type = (change.get("change_type") or "modification").lower()
        priority = (change.get("priority") or "medium").lower()
        raw_modules = change.get("affected_modules") or []
        modules = deduplicate_modules(raw_modules)
        complexity = (
            change.get("complexity")
            or ImpactCalculatorV5.auto_complexity(change_type, change.get("description", ""), modules, priority)
        ).lower()

        # 1. Graph-based blast radius (cycle-safe, deduplicated)
        graph_res = DependencyGraphEngine.analyze_change_propagation(
            db=db,
            project_id=project.get("project_id"),
            requirement_id=change.get("requirement_id"),
            affected_modules=modules,
        )

        # 2. Direct + Indirect Effort (person-hours)
        if modules:
            direct_hours = sum(cls.MODULE_HOURS.get(m, 20) for m in modules)
        else:
            direct_hours = 24.0

        indirect_mod_impacts = graph_res["module_graph"]["node_impacts"]
        indirect_hours = sum(
            cls.MODULE_HOURS.get(m, 16) * weight * 0.45
            for m, weight in indirect_mod_impacts.items()
            if m not in modules
        )
        req_indirect_count = graph_res["requirement_graph"]["indirect_count"]
        req_propagation_hours = req_indirect_count * 8.0

        c_scale = cls.COMPLEXITY_SCALE.get(complexity, 1.0)
        ct_scale = cls.CHANGE_TYPE_SCALE.get(change_type, 1.0)
        p_scale = cls.PRIORITY_OVERHEAD.get(priority, 1.0)
        s_scale = cls.STAGE_REWORK.get(stage, 1.0)

        most_likely_hours = max(
            4.0,
            (direct_hours + indirect_hours + req_propagation_hours) * c_scale * ct_scale * s_scale * p_scale,
        )

        # PERT Three-Point Uncertainty (Explicit Assumptions)
        uncertainty_factor = 0.15 + 0.05 * min(len(modules), 5) + (0.15 if stage == "late" else 0.0)
        optimistic_hours = round(most_likely_hours * 0.78, 2)
        pessimistic_hours = round(most_likely_hours * (1.30 + uncertainty_factor), 2)
        pert_expected_hours = round((optimistic_hours + 4.0 * most_likely_hours + pessimistic_hours) / 6.0, 2)
        pert_std_hours = round((pessimistic_hours - optimistic_hours) / 6.0, 2)

        # Effort in person-days (1 person-day = 8 person-hours)
        effort_increase_pd = max(1, round(pert_expected_hours / 8.0))
        effort_original_pd = timeline_days * team_size
        effort_senior = int(round(effort_increase_pd * 0.30))
        effort_mid = int(round(effort_increase_pd * 0.50))
        effort_junior = max(0, effort_increase_pd - effort_senior - effort_mid)

        # 3. Calendar Duration via Brooks's Law coordination factor
        # Effective parallel capacity diminishes smoothly with coordination overhead (1 + 0.04*(n-1))
        # and Amdahl's serial fraction (~25% of single change is inherently sequential).
        serial_fraction = 0.25
        coord_efficiency = 1.0 / (1.0 + 0.04 * (team_size - 1))
        effective_parallel_workers = 1.0 / (serial_fraction + (1.0 - serial_fraction) / max(1.0, team_size * coord_efficiency))
        raw_calendar_days = pert_expected_hours / (8.0 * effective_parallel_workers)
        time_increase_days = max(1, math.ceil(raw_calendar_days))

        # Reconcile time breakdown strictly to time_increase_days
        t_dev = max(1, round(time_increase_days * 0.48))
        t_test = round(time_increase_days * 0.24)
        t_deploy = round(time_increase_days * 0.12)
        t_review = round(time_increase_days * 0.09)
        t_doc = max(0, time_increase_days - (t_dev + t_test + t_deploy + t_review))
        if t_dev + t_test + t_deploy + t_review + t_doc != time_increase_days:
            t_dev += time_increase_days - (t_dev + t_test + t_deploy + t_review + t_doc)

        # 4. Continuous Risk Scoring [0, 100]
        effort_ratio = pert_expected_hours / max(1.0, effort_original_pd * 8.0)
        schedule_ratio = time_increase_days / timeline_days

        r_schedule = min(100, round(15 + schedule_ratio * 140 + (s_scale - 0.85) * 35))
        r_budget = min(100, round(12 + effort_ratio * 130 + (p_scale - 0.95) * 45))
        r_quality = min(100, round(10 + c_scale * 22 + len(modules) * 5 + req_indirect_count * 4))
        touches_sec = any(m in ("security", "authentication", "payment") for m in modules)
        r_security = min(100, round((52 if touches_sec else 12) + c_scale * 10 + (8 if ct_scale > 1.1 else 0)))
        r_technical = min(100, round(12 + c_scale * 24 + graph_res["module_graph"]["max_depth"] * 6))

        overall_risk = round(
            r_schedule * 0.25 + r_budget * 0.25 + r_quality * 0.20 + r_security * 0.15 + r_technical * 0.15
        )
        risk_level = (
            "low" if overall_risk < 30 else "medium" if overall_risk < 60 else "high" if overall_risk < 80 else "critical"
        )

        # 5. Dimensionally Consistent Cost Calculation (reconciled penny-exact)
        # Derive per-person-day labor rate from project's labor allocation (72% of total budget)
        if total_budget > 0:
            daily_team_budget = total_budget / timeline_days
            per_person_daily_labor = (daily_team_budget * 0.72) / team_size
        else:
            per_person_daily_labor = 0.0

        exact_person_days = pert_expected_hours / 8.0
        cost_labor = round(exact_person_days * per_person_daily_labor, 2)
        cost_infra = round(cost_labor * 0.12, 2)
        cost_third_party = round(cost_labor * (0.08 if any(m in ("payment", "integration", "notification") for m in modules) else 0.04), 2)
        cost_doc = round(cost_labor * 0.06, 2)
        cost_training = round(cost_labor * (0.05 if overall_risk >= 55 else 0.02), 2)
        contingency_rate = round(0.08 + 0.14 * (overall_risk / 100.0), 4)
        cost_contingency = round((cost_labor + cost_infra + cost_third_party) * contingency_rate, 2)

        total_cost_increase = round(
            cost_labor + cost_infra + cost_third_party + cost_doc + cost_training + cost_contingency, 2
        )

        # Smooth change_size classification using continuous impact index
        impact_index = round((effort_ratio * 4.0) + (c_scale * 0.8) + (len(modules) * 0.15), 3)
        if impact_index < 1.2:
            change_size = "Small"
        elif impact_index < 2.2:
            change_size = "Medium"
        elif impact_index < 3.4:
            change_size = "Large"
        else:
            change_size = "Very Large"

        components = cls._build_components(modules, indirect_mod_impacts, c_scale * ct_scale)
        recommendations = cls._recommendations(risk_level, change_type, modules, graph_res)

        # Uncertainty bounds (PERT normal approximation for assumption-based ranges)
        cost_per_hour = total_cost_increase / max(1.0, pert_expected_hours)
        effort_p80 = round(pert_expected_hours + 0.8416 * pert_std_hours, 2)
        effort_p90 = round(pert_expected_hours + 1.2816 * pert_std_hours, 2)
        cost_p80 = round(effort_p80 * cost_per_hour, 2)
        cost_p90 = round(effort_p90 * cost_per_hour, 2)

        # Compatibility integer score (explicitly documented as heuristic certainty index, not calibrated %)
        heuristic_certainty = max(45, min(90, round(88 - overall_risk * 0.35 - (5 if not modules else 0))))

        engine_metadata = {
            "engine_version": cls.VERSION,
            "methodology": "Dimensionally consistent COCOMO-II-inspired effort + PERT three-point + Brooks's Law capacity + Cycle-safe graph propagation",
            "units": {
                "effort": "person_days (1 person_day = 8 person_hours)",
                "effort_hours": "person_hours",
                "time": "calendar_days",
                "cost": currency,
            },
            "inputs": {
                "team_size": team_size,
                "timeline_days": timeline_days,
                "total_budget": total_budget,
                "stage": stage,
                "change_type": change_type,
                "priority": priority,
                "complexity": complexity,
                "canonical_modules": modules,
            },
            "assumptions": {
                "hours_per_person_day": 8,
                "labor_budget_share": 0.72,
                "serial_fraction_amdahl": serial_fraction,
                "brooks_coordination_alpha": 0.04,
                "contingency_rate": contingency_rate,
                "confidence_type": "assumption_based_pert",
                "confidence_disclaimer": "Range bounds are derived from PERT three-point assumptions unless calibrated by verified project actual outcomes.",
            },
            "uncertainty_bounds": {
                "effort_hours": {
                    "optimistic": optimistic_hours,
                    "most_likely": round(most_likely_hours, 2),
                    "p50_expected": pert_expected_hours,
                    "p80": effort_p80,
                    "p90": effort_p90,
                    "pessimistic": pessimistic_hours,
                },
                "cost_increase": {
                    "p50_expected": total_cost_increase,
                    "p80": cost_p80,
                    "p90": cost_p90,
                },
            },
            "graph_summary": {
                "direct_modules": graph_res["module_graph"]["direct_count"],
                "indirect_modules": graph_res["module_graph"]["indirect_nodes"],
                "requirement_indirect_count": req_indirect_count,
                "has_cycles": graph_res["module_graph"]["has_cycles"] or graph_res["requirement_graph"]["has_cycles"],
                "used_fallback_architecture_graph": graph_res["used_fallback_architecture_graph"],
            },
            "driver_contributions": {
                "direct_hours": round(direct_hours, 2),
                "indirect_module_hours": round(indirect_hours, 2),
                "requirement_propagation_hours": round(req_propagation_hours, 2),
                "complexity_multiplier": c_scale,
                "change_type_multiplier": ct_scale,
                "stage_multiplier": s_scale,
                "priority_multiplier": p_scale,
            },
        }

        return {
            "calculation_version": cls.VERSION,
            "effort_unit": "person_days",
            "change_size": change_size,
            "auto_complexity": complexity,
            "confidence_score": heuristic_certainty,
            "cost_impact": {
                "original": round(total_budget, 2),
                "new": round(total_budget + total_cost_increase, 2),
                "increase": total_cost_increase,
                "percentage": round((total_cost_increase / total_budget * 100) if total_budget > 0 else 0.0, 2),
                "breakdown": {
                    "labor": cost_labor,
                    "infrastructure": cost_infra,
                    "third_party": cost_third_party,
                    "documentation": cost_doc,
                    "training": cost_training,
                    "contingency": cost_contingency,
                },
            },
            "time_impact": {
                "original": timeline_days,
                "new": timeline_days + time_increase_days,
                "increase": time_increase_days,
                "percentage": round((time_increase_days / timeline_days * 100), 2),
                "breakdown": {
                    "development": t_dev,
                    "testing": t_test,
                    "deployment": t_deploy,
                    "review": t_review,
                    "documentation": t_doc,
                },
            },
            "effort_impact": {
                "original": effort_original_pd,
                "new": effort_original_pd + effort_increase_pd,
                "increase": effort_increase_pd,
                "increase_hours": pert_expected_hours,
                "percentage": round((effort_increase_pd / max(1, effort_original_pd) * 100), 2),
                "breakdown": {
                    "senior": effort_senior,
                    "mid": effort_mid,
                    "junior": effort_junior,
                },
            },
            "risk_level": risk_level,
            "risk_score": overall_risk,
            "risk_breakdown": {
                "schedule": r_schedule,
                "budget": r_budget,
                "quality": r_quality,
                "security": r_security,
                "technical": r_technical,
            },
            "quality_impact": min(100, round(r_quality * 0.9)),
            "performance_impact": min(100, round(15 + (25 if "database" in modules else 0) + (20 if "api" in modules else 0) + (20 if "infrastructure" in modules else 0))),
            "security_impact": r_security,
            "maintainability_impact": min(100, round(r_technical * 0.85)),
            "recommendations": recommendations,
            "affected_components": components,
            "dependency_chain": graph_res["dependency_chain_str"],
            "currency": currency,
            "engine_metadata": engine_metadata,
        }

    @classmethod
    def _build_components(
        cls,
        direct_modules: List[str],
        node_impacts: Dict[str, float],
        scale: float,
    ) -> List[Dict[str, Any]]:
        components: List[Dict[str, Any]] = []
        ordered = list(dict.fromkeys([*direct_modules, *node_impacts.keys()]))
        for idx, mod in enumerate(ordered[:12]):
            meta = ImpactCalculatorV5.COMPONENT_MAP.get(mod)
            weight = node_impacts.get(mod, 1.0)
            base_hrs = cls.MODULE_HOURS.get(mod, 16)
            est_hrs = max(1, round(base_hrs * weight * scale))
            is_direct = mod in direct_modules
            components.append({
                "name": meta["name"] if meta else mod.title(),
                "type": meta["type"] if meta else "Module",
                "impact_level": (meta["impact_level"] if meta else "Medium") if is_direct else "Indirect",
                "estimated_hours": est_hrs,
                "propagation_weight": round(weight, 3),
                "direct": is_direct,
                "impact_description": meta["description"] if meta else "Downstream propagated module impact",
                "priority": idx + 1,
            })
        return components

    @classmethod
    def _recommendations(cls, risk_level: str, change_type: str, modules: List[str], graph_res: Dict) -> List[str]:
        recs: List[str] = []
        if risk_level == "critical":
            recs.append("CRITICAL: Executive / Admin sign-off required before modifying approved project baseline.")
        elif risk_level == "high":
            recs.append("HIGH RISK: Conduct architecture & security review with senior PM prior to approval.")
        elif risk_level == "medium":
            recs.append("MEDIUM RISK: Document acceptance criteria and peer-review all impacted modules.")
        else:
            recs.append("LOW RISK: Standard peer review and regression test checklist apply.")

        if graph_res["module_graph"]["indirect_count"] > 0:
            ind = ", ".join(graph_res["module_graph"]["indirect_nodes"][:4])
            recs.append(f"Graph propagation flagged downstream modules ({ind}); include integration tests.")
        if graph_res["module_graph"]["has_cycles"] or graph_res["requirement_graph"]["has_cycles"]:
            recs.append("Cyclic dependency detected in dependency graph; decouple interfaces before rollout.")
        if "database" in modules:
            recs.append("Verify reversible database migration and backup snapshot before deployment.")
        if "payment" in modules or "security" in modules or "authentication" in modules:
            recs.append("Run security regression, authz boundary checks, and sandbox verification.")
        if change_type == "removal":
            recs.append("Audit all consumers and dead references before removing endpoints or fields.")
        return recs[:6]
