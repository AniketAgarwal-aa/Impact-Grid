"""
Hybrid Prediction Architecture (v6.0)
Integrates deterministic ImpactEngineV6 + DependencyGraphEngine + TF-IDF historical retrieval
+ SHA-256 verified, acceptance-gated scikit-learn models with deterministic fallback.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..core.config import ROOT_DIR
from .impact_v6 import ImpactEngineV6

ML_DIR = ROOT_DIR / "ml"
REGISTRY_PATH = ML_DIR / "artifacts" / "registry.json"
EVAL_REPORT_PATH = ML_DIR / "evaluation_report.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class ModelRegistryLoader:
    """Safely loads SHA-256 verified, gate-approved ML artifacts with automatic fallback."""

    _cache: dict[str, Any] = {}

    @classmethod
    def get_registry(cls) -> dict[str, Any]:
        if not REGISTRY_PATH.exists():
            return {"version": "6.0.0", "models": []}
        try:
            return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except (ValueError, TypeError):
            return {"version": "6.0.0", "models": []}

    @classmethod
    def load_approved_model(cls, model_name: str) -> tuple[dict | None, str | None]:
        """Return (bundle, error_or_reason). Only loads 'approved' models with matching SHA-256."""
        reg = cls.get_registry()
        entry = next((m for m in reg.get("models", []) if m.get("name") == model_name), None)
        if not entry:
            return None, f"Model '{model_name}' not found in registry"
        if entry.get("status") != "approved":
            return None, f"Model '{model_name}' status is '{entry.get('status')}', excluded from production"

        rel_path = entry.get("artifact_path")
        expected_sha = entry.get("sha256")
        if not rel_path or not expected_sha:
            return None, f"Model '{model_name}' missing artifact path or checksum"

        art_path = (ROOT_DIR / rel_path).resolve()
        if ROOT_DIR.resolve() not in art_path.parents or not art_path.exists():
            return None, f"Model artifact missing at {rel_path}"

        actual_sha = _sha256_file(art_path)
        if actual_sha != expected_sha:
            return None, f"Checksum mismatch for '{model_name}'; refused to load untrusted artifact"

        if model_name in cls._cache and cls._cache[model_name].get("_sha") == actual_sha:
            return cls._cache[model_name]["bundle"], None

        try:
            bundle = joblib.load(art_path)
            cls._cache[model_name] = {"_sha": actual_sha, "bundle": bundle}
            return bundle, None
        except Exception as exc:
            return None, f"Failed to load model artifact '{model_name}': {exc}"


class HistoricalSimilarityRetriever:
    """Lightweight TF-IDF + cosine retrieval over historical project change requests & outcomes."""

    @staticmethod
    def find_similar_changes(
        db,
        query_text: str,
        accessible_project_ids: list[int] | None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        if db is None or not query_text.strip():
            return []

        from ..models import ActualOutcome, ChangeRequest, ImpactAnalysis, Requirement

        q = (
            db.query(ChangeRequest, Requirement)
            .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
        )
        if accessible_project_ids is not None:
            if not accessible_project_ids:
                return []
            q = q.filter(Requirement.project_id.in_(accessible_project_ids))

        rows = q.order_by(ChangeRequest.created_at.desc()).limit(250).all()
        if not rows:
            return []

        corpus = [
            f"{req.title or ''} {cr.change_type or ''} {cr.description or ''} {cr.affected_modules or ''}"
            for cr, req in rows
        ]
        try:
            vec = TfidfVectorizer(stop_words="english", max_features=2000)
            mat = vec.fit_transform([query_text] + corpus)
            sims = cosine_similarity(mat[0:1], mat[1:]).flatten()
        except Exception:
            return []

        top_indices = np.argsort(sims)[::-1][:top_k]
        results = []
        for idx in top_indices:
            score = float(sims[idx])
            if score < 0.05:
                continue
            cr, req = rows[int(idx)]
            analysis = (
                db.query(ImpactAnalysis)
                .filter(ImpactAnalysis.change_request_id == cr.id)
                .order_by(ImpactAnalysis.created_at.desc())
                .first()
            )
            outcome = (
                db.query(ActualOutcome)
                .filter(ActualOutcome.change_request_id == cr.id)
                .order_by(ActualOutcome.created_at.desc())
                .first()
            )
            results.append({
                "change_request_id": cr.id,
                "requirement_title": req.title,
                "description": cr.description[:160],
                "status": cr.status,
                "similarity_score": round(score, 4),
                "estimated_cost_increase": float(analysis.cost_increase) if analysis and analysis.cost_increase is not None else None,
                "estimated_time_days": int(analysis.time_increase) if analysis and analysis.time_increase is not None else None,
                "actual_cost": float(outcome.actual_cost) if outcome else None,
                "actual_duration_days": int(outcome.actual_duration_days) if outcome else None,
            })
        return results


class HybridImpactPredictor:
    """Combines deterministic v6 engine, graph propagation, verified ML models, and historical retrieval."""

    @classmethod
    def predict(
        cls,
        project: dict[str, Any],
        change: dict[str, Any],
        *,
        currency: str = "INR",
        db=None,
        accessible_project_ids: list[int] | None = None,
        repo_metrics: dict[str, float] | None = None,
        kloc: float | None = None,
        cocomo_drivers: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        # 1. Deterministic + Graph baseline (always succeeds)
        deterministic = ImpactEngineV6.calculate(project, change, currency=currency, db=db)

        # 2. Historical similarity retrieval
        query_text = f"{change.get('change_type', '')} {change.get('description', '')} {' '.join(change.get('affected_modules', []))}"
        similar = HistoricalSimilarityRetriever.find_similar_changes(
            db, query_text, accessible_project_ids, top_k=5
        )

        # 3. Optional verified defect-risk ML inference (only when full JM1 Halstead/McCabe schema is present)
        ml_defect_risk = None
        defect_fallback_reason = None
        if repo_metrics:
            bundle, err = ModelRegistryLoader.load_approved_model("defect_risk_jm1_v1")
            if bundle:
                feat_names = bundle["feature_names"]
                missing_feats = [
                    c for c in feat_names if c not in repo_metrics or repo_metrics[c] is None
                ]
                if missing_feats:
                    preview = ", ".join(missing_feats[:5])
                    suffix = f" (+{len(missing_feats) - 5} more)" if len(missing_feats) > 5 else ""
                    defect_fallback_reason = (
                        f"Incomplete JM1 static metric schema (missing: {preview}{suffix}); "
                        "refusing to manufacture missing Halstead/McCabe features."
                    )
                else:
                    vec = np.array([[float(repo_metrics[c]) for c in feat_names]], dtype=np.float64)
                    prob = float(bundle["model"].predict_proba(vec)[0, 1])
                    ml_defect_risk = {
                        "model_name": "defect_risk_jm1_v1",
                        "task": "module_static_defect_risk_jm1",
                        "predicted_defect_probability": round(prob, 4),
                        "domain_note": (
                            "Calibrated static code module defect propensity from NASA JM1 Halstead/McCabe metrics; "
                            "not a predictor of schedule, budget, or business risk."
                        ),
                    }
            else:
                defect_fallback_reason = err
        else:
            defect_fallback_reason = "No repository static complexity metrics provided for JM1 defect scoring."

        # 4. Optional COCOMO-81/NASA93 project-level effort advisory (only if KLOC provided and model approved)
        ml_project_effort = None
        effort_fallback_reason = None
        if kloc is not None and kloc > 0:
            bundle, err = ModelRegistryLoader.load_approved_model("effort_cocomo_nasa_v1")
            if bundle:
                driver_names = [f for f in bundle["feature_names"] if f != "log1p_kloc"]
                drv = cocomo_drivers or {}
                drivers_assumed_nominal = [d for d in driver_names if d not in drv]
                vec = np.array(
                    [[float(np.log1p(kloc))] + [float(drv.get(d, 1.0)) for d in driver_names]],
                    dtype=np.float64,
                )
                p50_pm = max(0.0, float(np.expm1(bundle["model"].predict(vec)[0])))
                p10_pm = max(0.0, float(np.expm1(bundle["q10"].predict(vec)[0])))
                p90_pm = max(0.0, float(np.expm1(bundle["q90"].predict(vec)[0])))
                ml_project_effort = {
                    "model_name": "effort_cocomo_nasa_v1",
                    "task": "project_level_effort_cocomo_nasa",
                    "kloc": kloc,
                    "predicted_effort_person_months_p50": round(p50_pm, 2),
                    "predicted_effort_hours_p50": round(p50_pm * 152.0, 2),
                    "quantile_interval_pm": [round(min(p10_pm, p50_pm), 2), round(max(p90_pm, p50_pm), 2)],
                    "drivers_assumed_nominal_count": len(drivers_assumed_nominal),
                    "domain_note": (
                        "Project-level COCOMO-81/NASA-93 reference estimate (1 PM = 152 hrs); "
                        "advisory benchmark only, NOT a change-request delta predictor."
                    ),
                }
            else:
                effort_fallback_reason = err
        else:
            effort_fallback_reason = "KLOC not supplied; deterministic change-level PERT engine used."

        # Explanations & transparency
        cost_bd = deterministic["cost_impact"]["breakdown"]
        top_cost_drivers = sorted(cost_bd.items(), key=lambda x: x[1], reverse=True)[:3]
        time_bd = deterministic["time_impact"]["breakdown"]
        top_time_drivers = sorted(time_bd.items(), key=lambda x: x[1], reverse=True)[:3]

        missing_info = []
        if not change.get("affected_modules"):
            missing_info.append("No affected modules specified; fallback baseline effort applied.")
        if not similar:
            missing_info.append("No historical comparable changes found in accessible tenant scope.")
        if not repo_metrics:
            missing_info.append("No connected repository static metrics; code-level defect risk model skipped.")

        return {
            "deterministic_estimate": deterministic,
            "ml_advisory": {
                "defect_risk": ml_defect_risk,
                "defect_risk_fallback_reason": defect_fallback_reason,
                "project_effort_cocomo": ml_project_effort,
                "project_effort_fallback_reason": effort_fallback_reason,
            },
            "historical_similarity": similar,
            "explanation": {
                "major_cost_drivers": [{"driver": k, "amount": v, "currency": currency} for k, v in top_cost_drivers],
                "major_schedule_drivers": [{"phase": k, "days": v} for k, v in top_time_drivers],
                "relevant_dependencies": deterministic.get("dependency_chain", ""),
                "historical_evidence_count": len(similar),
                "influential_inputs": deterministic["engine_metadata"]["driver_contributions"],
                "important_assumptions": deterministic["engine_metadata"]["assumptions"],
                "missing_information": missing_info,
                "versions": {
                    "deterministic_engine": deterministic["calculation_version"],
                    "registry_version": ModelRegistryLoader.get_registry().get("version", "6.0.0"),
                },
                "limitations": [
                    "Change-request delta estimates are deterministic PERT/COCOMO-inspired unless calibrated by >= 3 verified project actual outcomes.",
                    "ML defect probabilities reflect NASA JM1 static module metrics and do not guarantee runtime defect counts.",
                ],
            },
        }
