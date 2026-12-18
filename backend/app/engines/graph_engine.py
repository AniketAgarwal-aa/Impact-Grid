"""
Graph-Based Change Propagation Engine (v6.0)
Uses NetworkX directed weighted graphs over requirements, modules, and repository nodes.
Handles cycles safely via strongly connected components (Tarjan condensation) without infinite loops or double-counting.
"""

from collections import deque
from typing import Any

import networkx as nx

# Canonical module aliases to prevent duplicate counting
MODULE_ALIASES = {
    "auth": "authentication",
    "db": "database",
    "ui": "frontend",
    "tests": "testing",
    "docs": "documentation",
}

# Deterministic default architectural dependency edges when no DB/repo graph exists
DEFAULT_MODULE_EDGES: list[tuple[str, str, float, str]] = [
    ("database", "backend", 0.85, "schema_coupling"),
    ("database", "analytics", 0.70, "data_pipeline"),
    ("database", "reports", 0.65, "reporting_queries"),
    ("authentication", "database", 0.80, "session_store"),
    ("authentication", "api", 0.85, "token_verification"),
    ("security", "authentication", 0.90, "policy_enforcement"),
    ("security", "api", 0.75, "authz_middleware"),
    ("api", "backend", 0.85, "controller_service"),
    ("api", "frontend", 0.80, "api_contract"),
    ("api", "mobile", 0.75, "mobile_contract"),
    ("backend", "frontend", 0.60, "domain_model"),
    ("backend", "notification", 0.55, "event_dispatch"),
    ("payment", "backend", 0.85, "ledger_integration"),
    ("payment", "security", 0.80, "pci_compliance"),
    ("payment", "notification", 0.50, "receipt_webhook"),
    ("infrastructure", "database", 0.70, "runtime_hosting"),
    ("infrastructure", "api", 0.70, "ingress_gateway"),
    ("devops", "infrastructure", 0.75, "deployment_pipeline"),
    ("integration", "api", 0.75, "webhook_adapter"),
    ("search", "database", 0.65, "index_sync"),
]


def canonicalize_module(name: str) -> str:
    clean = (name or "").strip().lower()
    return MODULE_ALIASES.get(clean, clean)


def deduplicate_modules(modules: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for m in modules or []:
        canon = canonicalize_module(m)
        if canon and canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out


class DependencyGraphEngine:
    """Directed, weighted, cycle-safe dependency propagation engine."""

    @staticmethod
    def build_default_module_graph() -> nx.DiGraph:
        g = nx.DiGraph()
        for src, dst, w, rel in DEFAULT_MODULE_EDGES:
            g.add_edge(src, dst, weight=w, confidence=0.75, source="default_architecture", relationship=rel)
        return g

    @staticmethod
    def build_project_graph(db, project_id: int | None) -> tuple[nx.DiGraph, dict[str, Any]]:
        """Build combined requirement + dependency graph for a project."""
        g = nx.DiGraph()
        provenance_counts = {"manual": 0, "inferred": 0, "repository": 0}
        if db is None or not project_id:
            return g, provenance_counts

        from ..models import Requirement, RequirementDependency

        reqs = db.query(Requirement).filter(Requirement.project_id == project_id).all()
        req_ids = {r.id for r in reqs}
        for r in reqs:
            node_id = f"req:{r.id}"
            g.add_node(
                node_id,
                label=r.title,
                kind="requirement",
                complexity=r.complexity,
                category=r.category,
                estimated_hours=r.estimated_hours or 16,
            )

        if req_ids:
            deps = (
                db.query(RequirementDependency)
                .filter(
                    RequirementDependency.requirement_id.in_(req_ids),
                    RequirementDependency.depends_on_id.in_(req_ids),
                )
                .all()
            )
            for d in deps:
                # If requirement A depends_on B, changing B propagates downstream impact to A
                src = f"req:{d.depends_on_id}"
                dst = f"req:{d.requirement_id}"
                src_type = d.source or "manual"
                provenance_counts[src_type] = provenance_counts.get(src_type, 0) + 1
                g.add_edge(
                    src,
                    dst,
                    weight=float(d.weight or 1.0),
                    confidence=float(d.confidence or 1.0),
                    source=src_type,
                    relationship=d.dependency_type or "blocked_by",
                )
        return g, provenance_counts

    @classmethod
    def analyze_graph(
        cls,
        g: nx.DiGraph,
        seed_nodes: list[str],
        decay: float = 0.72,
        max_depth: int = 6,
    ) -> dict[str, Any]:
        """Traverse directed weighted graph safely, handling cycles via SCC condensation."""
        valid_seeds = [s for s in seed_nodes if s in g]
        if not valid_seeds:
            # Ensure isolated seed nodes are represented
            for s in seed_nodes:
                if s and s not in g:
                    g.add_node(s, kind="module")
            valid_seeds = [s for s in seed_nodes if s in g]

        cycles = [list(c) for c in nx.simple_cycles(g)] if g.number_of_nodes() <= 200 else []
        sccs = [list(c) for c in nx.strongly_connected_components(g) if len(c) > 1]

        # Condensed DAG guarantees safe critical path & depth calculation even with cycles
        condensed = nx.condensation(g) if g.number_of_nodes() > 0 else nx.DiGraph()
        critical_path_len = nx.dag_longest_path_length(condensed) if condensed.number_of_nodes() > 0 else 0

        # Propagate impact score per node taking max weighted path (never double-counting cycles!)
        impact_weights: dict[str, float] = {s: 1.0 for s in valid_seeds}
        depths: dict[str, int] = {s: 0 for s in valid_seeds}
        paths: list[dict[str, Any]] = []

        queue = deque((s, 0, 1.0, [s]) for s in valid_seeds)
        while queue:
            curr, depth, strength, path = queue.popleft()
            if depth >= max_depth:
                continue
            for nxt in g.successors(curr):
                if nxt in path:
                    # Cycle edge detected; stop traversal along this branch without double counting
                    continue
                edge_data = g.get_edge_data(curr, nxt) or {}
                w = float(edge_data.get("weight", 0.7))
                next_strength = round(strength * w * decay, 4)
                if next_strength < 0.08:
                    continue
                if next_strength > impact_weights.get(nxt, 0.0):
                    impact_weights[nxt] = next_strength
                    depths[nxt] = depth + 1
                    new_path = [*path, nxt]
                    paths.append({
                        "from": path[0],
                        "to": nxt,
                        "depth": depth + 1,
                        "impact_weight": next_strength,
                        "path": new_path,
                        "source": edge_data.get("source", "manual"),
                    })
                    queue.append((nxt, depth + 1, next_strength, new_path))

        # Bottleneck detection via betweenness centrality
        centrality = nx.betweenness_centrality(g, normalized=True) if g.number_of_nodes() >= 3 else {}
        bottlenecks = [
            {"node": node, "centrality": round(score, 4)}
            for node, score in sorted(centrality.items(), key=lambda x: x[1], reverse=True)[:5]
            if score > 0
        ]

        indirect_nodes = [n for n in impact_weights if n not in valid_seeds]
        blast_radius_score = round(sum(impact_weights.values()), 4)
        max_reached_depth = max(depths.values(), default=0)

        return {
            "seed_nodes": valid_seeds,
            "direct_count": len(valid_seeds),
            "indirect_nodes": indirect_nodes,
            "indirect_count": len(indirect_nodes),
            "total_affected_nodes": len(impact_weights),
            "blast_radius_score": blast_radius_score,
            "max_depth": max_reached_depth,
            "critical_path_length": critical_path_len,
            "has_cycles": len(sccs) > 0,
            "strongly_connected_components": sccs,
            "cycles_sample": cycles[:10],
            "weighted_paths": sorted(paths, key=lambda p: p["impact_weight"], reverse=True)[:25],
            "bottlenecks": bottlenecks,
            "node_impacts": impact_weights,
        }

    @classmethod
    def analyze_change_propagation(
        cls,
        *,
        db=None,
        project_id: int | None = None,
        requirement_id: int | None = None,
        affected_modules: list[str] | None = None,
    ) -> dict[str, Any]:
        clean_mods = deduplicate_modules(affected_modules or [])
        mod_graph = cls.build_default_module_graph()
        mod_analysis = cls.analyze_graph(mod_graph, clean_mods)

        req_graph, provenance = cls.build_project_graph(db, project_id)
        req_seeds = [f"req:{requirement_id}"] if requirement_id and f"req:{requirement_id}" in req_graph else []
        req_analysis = cls.analyze_graph(req_graph, req_seeds) if req_seeds else {
            "seed_nodes": [],
            "direct_count": 0,
            "indirect_nodes": [],
            "indirect_count": 0,
            "total_affected_nodes": 0,
            "blast_radius_score": 0.0,
            "max_depth": 0,
            "critical_path_length": 0,
            "has_cycles": False,
            "strongly_connected_components": [],
            "weighted_paths": [],
            "bottlenecks": [],
            "node_impacts": {},
        }

        ordered_chain = list(dict.fromkeys([*mod_analysis["seed_nodes"], *mod_analysis["indirect_nodes"]]))
        return {
            "canonical_modules": clean_mods,
            "module_graph": mod_analysis,
            "requirement_graph": req_analysis,
            "dependency_provenance": provenance,
            "dependency_chain_str": " -> ".join(ordered_chain),
            "combined_blast_radius": round(
                mod_analysis["blast_radius_score"] + 0.5 * req_analysis["blast_radius_score"], 4
            ),
            "used_fallback_architecture_graph": req_analysis["total_affected_nodes"] == 0,
        }

    @staticmethod
    def diff_graphs(
        prev_edges: list[dict[str, Any]],
        curr_edges: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Compare two dependency edge snapshots for architecture evolution & drift."""
        def _to_graph(edges: list[dict[str, Any]]) -> nx.DiGraph:
            g = nx.DiGraph()
            for e in edges or []:
                u = str(e.get("from", "")).strip()
                v = str(e.get("to", "")).strip()
                if u and v:
                    g.add_edge(u, v)
            return g

        g_prev = _to_graph(prev_edges)
        g_curr = _to_graph(curr_edges)

        prev_nodes = set(g_prev.nodes())
        curr_nodes = set(g_curr.nodes())
        prev_e = set(g_prev.edges())
        curr_e = set(g_curr.edges())

        prev_sccs = {tuple(sorted(c)) for c in nx.strongly_connected_components(g_prev) if len(c) > 1}
        curr_sccs = {tuple(sorted(c)) for c in nx.strongly_connected_components(g_curr) if len(c) > 1}

        return {
            "added_nodes": sorted(curr_nodes - prev_nodes),
            "removed_nodes": sorted(prev_nodes - curr_nodes),
            "added_edges": [{"from": u, "to": v} for u, v in sorted(curr_e - prev_e)],
            "removed_edges": [{"from": u, "to": v} for u, v in sorted(prev_e - curr_e)],
            "new_cycles": [list(c) for c in sorted(curr_sccs - prev_sccs)],
            "resolved_cycles": [list(c) for c in sorted(prev_sccs - curr_sccs)],
            "coupling_delta": len(curr_e) - len(prev_e),
            "prev_edge_count": len(prev_e),
            "curr_edge_count": len(curr_e),
        }

    @staticmethod
    def evaluate_policies(
        edges: list[dict[str, Any]],
        rules: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Evaluate configurable architecture boundary & cycle policies against observed edges."""
        default_rules = [
            {"id": "no_ui_to_db", "forbidden_from": "frontend", "forbidden_to": "database", "severity": "high", "reason": "UI/presentation layers should not couple directly to database modules."},
            {"id": "no_ui_to_models", "forbidden_from": "src", "forbidden_to": "models", "severity": "medium", "reason": "Frontend modules should communicate via API contracts rather than ORM models."},
        ]
        active_rules = rules if rules is not None else default_rules
        violations: list[dict[str, Any]] = []
        g = nx.DiGraph()

        for e in edges or []:
            u = str(e.get("from", "")).strip()
            v = str(e.get("to", "")).strip()
            if not u or not v:
                continue
            g.add_edge(u, v)
            u_low, v_low = u.lower(), v.lower()
            for r in active_rules:
                f_from = str(r.get("forbidden_from", "")).lower()
                f_to = str(r.get("forbidden_to", "")).lower()
                if f_from and f_to and f_from in u_low and f_to in v_low:
                    violations.append({
                        "policy_id": r.get("id", "custom_rule"),
                        "severity": r.get("severity", "medium"),
                        "edge": {"from": u, "to": v},
                        "evidence_file": e.get("evidence_file"),
                        "reason": r.get("reason", "Restricted dependency boundary"),
                    })

        sccs = [sorted(c) for c in nx.strongly_connected_components(g) if len(c) > 1]
        for scc in sccs:
            violations.append({
                "policy_id": "no_dependency_cycles",
                "severity": "medium",
                "nodes": scc,
                "reason": f"Cyclic dependency detected across modules: {', '.join(scc)}",
            })

        return {
            "total_edges_checked": g.number_of_edges(),
            "violation_count": len(violations),
            "violations": violations,
            "is_compliant": len(violations) == 0,
        }
