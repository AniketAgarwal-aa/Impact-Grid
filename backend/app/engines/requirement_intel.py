"""
Requirement Quality & Traceability Engine (v6.0)
Deterministic linguistic checks + TF-IDF duplicate detection.
"""

import re
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

AMBIGUOUS_TERMS = (
    "fast",
    "quick",
    "user-friendly",
    "easy to use",
    "robust",
    "scalable",
    "flexible",
    "seamless",
    "appropriate",
    "etc",
    "tbd",
    "asap",
    "reasonable",
    "efficient",
    "high performance",
    "intuitive",
)

UNTESTABLE_PHRASES = (
    "support everything",
    "handle all cases",
    "never fail",
    "100% secure",
    "zero bugs",
    "always available",
)

METRIC_PATTERN = re.compile(
    r"(\d+\s*(?:ms|s|sec|seconds|minutes|hours|days|%|mb|gb|kb|rps|req/s|users|concurrent))",
    re.IGNORECASE,
)


class RequirementQualityAnalyzer:
    """Evaluates requirement clarity, measurability, scope, NFRs, and potential duplicates."""

    @staticmethod
    def analyze_single(
        title: str,
        description: str,
        existing_requirements: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        text = f"{title or ''} {description or ''}".strip()
        low = text.lower()
        findings: list[dict[str, str]] = []

        matched_ambiguous = [t for t in AMBIGUOUS_TERMS if re.search(rf"\b{re.escape(t)}\b", low)]
        if matched_ambiguous:
            findings.append({
                "category": "ambiguity",
                "severity": "medium",
                "message": f"Vague/subjective terms detected: {', '.join(matched_ambiguous)}.",
                "suggestion": "Replace subjective adjectives with measurable thresholds or concrete behaviors.",
            })

        matched_untestable = [p for p in UNTESTABLE_PHRASES if p in low]
        if matched_untestable:
            findings.append({
                "category": "untestable_statement",
                "severity": "high",
                "message": f"Absolute/untestable phrasing detected: {', '.join(matched_untestable)}.",
                "suggestion": "Bound the requirement with explicit acceptance conditions and failure modes.",
            })

        if len((description or "").strip()) < 25:
            findings.append({
                "category": "incomplete_constraints",
                "severity": "medium",
                "message": "Description is very brief (< 25 characters); constraints and edge cases may be missing.",
                "suggestion": "Specify actor, trigger, expected output, and error handling.",
            })

        if not METRIC_PATTERN.search(text) and "given " not in low and "when " not in low:
            findings.append({
                "category": "missing_acceptance_criteria",
                "severity": "low",
                "message": "No quantitative metric (e.g., ms, %, count) or Given/When/Then acceptance clause found.",
                "suggestion": "Add at least one measurable acceptance criterion or BDD scenario.",
            })

        if any(k in low for k in ("login", "auth", "payment", "token", "password", "upload")) and not any(
            nfr in low for nfr in ("encrypt", "rate limit", "audit", "rbac", "timeout", "tls", "hash")
        ):
            findings.append({
                "category": "unspecified_nfr",
                "severity": "medium",
                "message": "Security/sensitive workflow lacks explicit non-functional security or audit constraints.",
                "suggestion": "Specify authentication, authorization, rate-limit, or audit-log expectations.",
            })

        # TF-IDF duplicate detection against existing project requirements
        duplicates: list[dict[str, Any]] = []
        if existing_requirements and text:
            corpus = [f"{r.get('title', '')} {r.get('description', '')}".strip() for r in existing_requirements]
            non_empty = [(i, c) for i, c in enumerate(corpus) if c]
            if non_empty:
                try:
                    vec = TfidfVectorizer(stop_words="english", max_features=1000)
                    mat = vec.fit_transform([text] + [c for _, c in non_empty])
                    sims = cosine_similarity(mat[0:1], mat[1:]).flatten()
                    for idx_pos, sim in enumerate(sims):
                        if sim >= 0.65:
                            orig_req = existing_requirements[non_empty[idx_pos][0]]
                            duplicates.append({
                                "requirement_id": orig_req.get("id"),
                                "title": orig_req.get("title"),
                                "similarity": round(float(sim), 3),
                            })
                except Exception:
                    pass

        if duplicates:
            findings.append({
                "category": "potential_duplicate",
                "severity": "medium",
                "message": f"High lexical similarity to {len(duplicates)} existing requirement(s).",
                "suggestion": "Review matching requirements to merge or link dependencies instead of duplicating.",
            })

        penalty = sum(20 if f["severity"] == "high" else 12 if f["severity"] == "medium" else 6 for f in findings)
        score = max(10, 100 - penalty)

        return {
            "quality_score": score,
            "findings": findings,
            "potential_duplicates": duplicates[:5],
            "methodology": "Deterministic linguistic rules + TF-IDF cosine similarity (not formal logical verification).",
        }
