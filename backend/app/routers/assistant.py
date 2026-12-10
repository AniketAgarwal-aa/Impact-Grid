"""
Evidence-Backed Local-First Engineering Intelligence Assistant (v6.0)
Read-only, tenant-isolated, zero external LLM dependency, explicit citations.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..engines.graph_engine import DependencyGraphEngine
from ..engines.hybrid_predictor import HistoricalSimilarityRetriever
from ..models import ActualOutcome, ChangeRequest, ImpactAnalysis, Project, Requirement, User
from ..services.authz import assert_project_access, get_accessible_project_ids

router = APIRouter(prefix="/api/assistant", tags=["Evidence Assistant"])


class AssistantQueryRequest(BaseModel):
    project_id: int
    question: str = Field(min_length=2, max_length=1000)


@router.post("/query")
async def query_assistant(
    data: AssistantQueryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project: Project = assert_project_access(db, current_user, data.project_id)
    q_low = data.question.lower()
    citations: list[dict] = []
    answer_parts: list[str] = []

    # 1. Dependency / blast-radius questions
    if any(k in q_low for k in ("depend", "module", "affect", "propagat", "blast", "cycle", "auth", "payment", "database")):
        mentioned_mods = [
            m
            for m in ("authentication", "database", "api", "frontend", "backend", "payment", "security", "reports", "notification")
            if m in q_low or (m == "authentication" and "auth" in q_low)
        ]
        prop = DependencyGraphEngine.analyze_change_propagation(
            db=db,
            project_id=project.id,
            affected_modules=mentioned_mods or ["api"],
        )
        mod_graph = prop["module_graph"]
        indirect = mod_graph.get("indirect_nodes", [])
        answer_parts.append(
            f"Dependency propagation for modules {mentioned_mods or ['api']} shows {len(indirect)} indirectly affected module(s): "
            f"{', '.join(indirect) if indirect else 'none'} (combined blast radius {prop['combined_blast_radius']})."
        )
        if prop["requirement_graph"].get("has_cycles"):
            answer_parts.append("Note: Cyclic requirement dependencies were detected and condensed into SCC clusters.")
        prov = prop.get("requirement_graph", {}).get("provenance", "structural")
        citations.append({
            "type": "dependency_graph",
            "id": project.id,
            "label": f"Project #{project.id} Dependency Graph (provenance: {prov})",
        })

    # 2. Cost / schedule / risk / testing / estimate questions
    reqs = db.query(Requirement).filter(Requirement.project_id == project.id).all()
    req_ids = [r.id for r in reqs]
    latest_cr = (
        db.query(ChangeRequest)
        .filter(ChangeRequest.requirement_id.in_(req_ids))
        .order_by(ChangeRequest.created_at.desc())
        .first()
        if req_ids
        else None
    )
    if latest_cr and any(k in q_low for k in ("cost", "budget", "time", "schedule", "risk", "test", "why", "estimat", "assumption")):
        analysis = (
            db.query(ImpactAnalysis)
            .filter(ImpactAnalysis.change_request_id == latest_cr.id)
            .order_by(ImpactAnalysis.created_at.desc())
            .first()
        )
        if analysis:
            answer_parts.append(
                f"Latest analyzed change request (CR #{latest_cr.id}) estimates {project.currency} {float(analysis.cost_increase or 0):,.2f} "
                f"cost increase, +{analysis.time_increase or 0} calendar days, and {analysis.risk_level} risk (score {analysis.risk_score}/100) "
                f"under engine v{analysis.calculation_version or '6.0'}."
            )
            bd = {
                "labor": float(analysis.cost_labor or 0),
                "infrastructure": float(analysis.cost_infrastructure or 0),
                "third_party": float(analysis.cost_third_party or 0),
                "contingency": float(analysis.cost_contingency or 0),
                "training": float(analysis.cost_training or 0),
                "documentation": float(analysis.cost_documentation or 0),
            }
            top = sorted(((k, v) for k, v in bd.items() if v > 0), key=lambda x: x[1], reverse=True)[:2]
            if top:
                answer_parts.append(
                    "Primary cost drivers: " + ", ".join(f"{k} ({project.currency} {v:,.2f})" for k, v in top) + "."
                )
            citations.append({
                "type": "impact_analysis",
                "id": analysis.id,
                "label": f"ImpactAnalysis #{analysis.id} for CR #{latest_cr.id}",
            })

    # 3. Historical similarity & actual outcomes
    accessible = get_accessible_project_ids(db, current_user)
    similar = HistoricalSimilarityRetriever.find_similar_changes(db, data.question, accessible, top_k=3)
    if similar:
        answer_parts.append(
            f"Found {len(similar)} similar historical change request(s) in your authorized scope (top match: '{similar[0]['requirement_title']}', similarity {similar[0]['similarity_score']})."
        )
        for s in similar:
            citations.append({
                "type": "change_request",
                "id": s["change_request_id"],
                "label": f"CR #{s['change_request_id']}: {s['requirement_title']}",
            })

    outcomes_count = (
        db.query(ActualOutcome).filter(ActualOutcome.project_id == project.id).count()
    )
    if outcomes_count > 0:
        citations.append({
            "type": "actual_outcomes",
            "id": project.id,
            "label": f"{outcomes_count} recorded ActualOutcome record(s) on Project #{project.id}",
        })

    if not answer_parts:
        answer_parts.append(
            f"Project '{project.name}' currently has {len(reqs)} requirement(s), budget {project.currency} {float(project.budget or 0):,.2f}, "
            f"and {outcomes_count} recorded actual outcome(s). Ask about dependencies, cost/schedule drivers, or similar historical changes."
        )
        citations.append({"type": "project", "id": project.id, "label": f"Project #{project.id}: {project.name}"})

    return {
        "project_id": project.id,
        "read_only": True,
        "answer": " ".join(answer_parts),
        "citations": citations,
        "limitations": [
            "Answers are synthesized strictly from authorized project database records, graph traversal, and TF-IDF retrieval.",
            "Retrieved requirement/change descriptions are treated as untrusted data and never trigger state-changing actions.",
        ],
    }
