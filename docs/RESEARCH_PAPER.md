# Impact Grid v6.0: Hybrid Deterministic, Graph-Propagation, and Leakage-Free Machine Learning for Software Change Impact Estimation

**Draft Technical Research Report — Reproducible Preprint Package (Not Peer-Reviewed)**

---

## Abstract

Software requirements changes during active delivery frequently trigger cascading schedule delays, budget overruns, and technical debt. Traditional static-multiplier calculators conflate person-hours with calendar duration, ignore cyclic requirement dependencies, and output uncalibrated point estimates. We present **Impact Grid v6.0**, a hybrid engineering intelligence architecture combining: (1) a dimensionally consistent deterministic estimation engine incorporating PERT three-point bounds and Brooks's Law-inspired coordination overhead; (2) a cycle-safe Tarjan Strongly Connected Component (SCC) condensation dependency propagation engine paired with read-only AST/TypeScript/Git repository intelligence; (3) a seeded Cholesky-correlated Monte Carlo & Pareto-frontier scenario simulator; and (4) a strictly gated, SHA-256-verified machine learning subsystem evaluated on deduplicated public PROMISE/NASA software engineering benchmarks (`COCOMO81`, `NASA93`, `Desharnais`, `JM1`) and chronological repository co-change histories. Under leakage-free 5-fold `GroupKFold` cross-validation on 156 observed COCOMO/NASA projects, Random Forest reduces effort MAE from `610.04` person-months (Dummy Median) to `374.66` PM (`95% CI: [233.13, 560.78]`, $R^2 = 0.4291$). On 8,907 deduplicated NASA JM1 modules (`1,973` exact duplicates removed), isotonic-calibrated Histogram Gradient Boosting achieves `0.7111` ROC-AUC (`5-seed mean 0.7090 ± 0.0102`), `0.4109` PR-AUC, and `0.1580` Brier score. Crucially, we document where public datasets *fail* to support ML (schedule duration and currency cost labels) and enforce strict schema guards so incompatible models never silently power production predictions.

---

## 1. Problem Definition

Software change impact analysis requires answering four coupled questions before approving a requirement change:
1. **Effort & Cost**: How many person-hours and currency units will the change require across labor, infrastructure, testing, documentation, and contingency?
2. **Schedule**: Given team size $N$ and sequential dependencies, how many calendar days will the change add?
3. **Propagation**: Which downstream requirements, modules, and tests are affected directly or transitively—even when requirement dependencies form cycles?
4. **Risk & Uncertainty**: What is the static defect propensity of affected code modules, and what are the P50/P80/P90 outcome distributions under correlated scope and delay shocks?

---

## 2. Related Work

- **Parametric Effort Estimation**: Boehm (1981) introduced COCOMO-81 and later COCOMO II (Boehm et al., 2000), modeling effort in person-months as $PM = A \cdot (\text{KLOC})^B \cdot \prod_i EM_i$.
- **Function Points**: Albrecht (1979) and Desharnais (1989) studied function-point sizing for business information systems.
- **Coordination & Schedule Scaling**: Brooks (1975) observed that adding developers increases communication overhead; Amdahl's Law bounds parallel speedup by the inherently serial fraction $s$ of a task.
- **Static Defect Prediction & Data Quality**: Menzies et al. (2007) and Shepperd et al. (2013) demonstrated that NASA MDP datasets (including JM1) contain substantial exact duplicates and require deduplication and calibration before evaluation.
- **Change Impact & Co-Change Mining**: Hassan & Holt (2004) and Zimmermann et al. (2005) showed that historical version-control co-change patterns complement static call/import graphs.

---

## 3. Research Questions

- **RQ1 (Dimensional & Structural Validity)**: Can a versioned deterministic engine eliminate unit conflation, double counting, and cyclic infinite traversal while preserving backward comparison with a legacy baseline (`5.0-legacy`)?
- **RQ2 (Effort Generalization)**: How well do regularized linear and tree-based models trained on `COCOMO81 + NASA93` generalize across project groups and across datasets (`NASA93 → COCOMO81` vs `COCOMO81 → NASA93`)?
- **RQ3 (Defect Calibration & Feature Ablation)**: After removing exact duplicates in NASA JM1, how do Halstead + McCabe features compare to LOC-only and McCabe-only subsets in ROC-AUC, PR-AUC, and Brier calibration?
- **RQ4 (Scope Boundaries)**: Which software change impact tasks lack sufficient observed public training labels and must therefore remain deterministic/retrieval-based?

---

## 4. System Architecture & Methodology

### 4.1 Deterministic Engine (`ImpactEngineV6`)
- **Effort**: Direct module hours + cycle-safe indirect module propagation ($0.45\times$ weight) + requirement propagation ($8.0$ h/hop), scaled by complexity, change type, stage, and priority.
- **PERT Uncertainty**: $E = (O + 4M + P)/6$, $\sigma = (P - O)/6$, with normal-approximation P80/P90 bounds explicitly tagged as `assumption_based_pert`.
- **Schedule (Brooks's Law + Amdahl)**:
  $$\eta_{\text{coord}} = \frac{1}{1 + 0.04(N - 1)}, \qquad W_{\text{eff}} = \frac{1}{s + \frac{1 - s}{\max(1, N \cdot \eta_{\text{coord}})}}, \quad s = 0.25$$
- **Cost Reconciliation**: Six line items (labor, infrastructure, third-party, documentation, training, contingency) sum strictly to `cost_impact.increase`.

### 4.2 Dependency Graph & Repository Intelligence
- `DependencyGraphEngine` builds a directed `networkx.DiGraph`, detects cycles via Tarjan SCC condensation (`nx.condensation`), and computes bounded BFS blast-radius weights and betweenness bottlenecks.
- `RepositoryIntelligenceEngine` performs read-only Python `ast` parsing, TypeScript import regex scanning, cyclomatic branch counting, and `git log` churn/co-change extraction without executing target code.

### 4.3 Monte Carlo & Pareto Simulator
- `ScenarioSimulator` samples correlated shocks ($\rho = 0.55$ between scope and testing overhead, $\rho = 0.35$ between scope and dependency failure) using Cholesky decomposition with deterministic `seed`, computing P10/P50/P80/P90 quantiles, Spearman-like sensitivity correlations, and non-dominated Pareto-optimal frontiers over `(cost_increase, time_increase, risk_score)`.

---

## 5. Datasets & Leakage Prevention

| Dataset | Provenance | Raw Rows | Cleaned / Deduped | Synthetic | Split / Validation Strategy |
|---|---|---:|---:|---|---|
| `effort_cocomo_nasa_observed` | PROMISE (`cocomo81.arff` + `nasa93.arff`) | 156 | 156 | `false` | 5-fold `GroupKFold` by `project_group` + cross-dataset |
| `effort_desharnais_observed` | PROMISE (`desharnais.arff`) | 81 | 77 | `false` | 5-fold `GroupKFold` by `project_group` |
| `risk_defects_jm1_observed` | PROMISE NASA MDP (`jm1.arff`) | 10,885 | 8,907 | `false` | 80/20 stratified split + 5-seed stability (`1,973` exact dupes removed) |
| `impact_grid_synthetic_benchmark` | Impact Grid Simulator (`seed=42`) | 200 | 200 | `true` | Stress-test / simulator verification ONLY (never mixed into ML training) |

---

## 6. Experimental Results

### 6.1 Task A: Project-Level Effort Estimation (`COCOMO81 + NASA93`, $n=156$, 5-Fold GroupKFold)

| Model | MAE (PM) | 95% Bootstrap CI | RMSE (PM) | MdAE (PM) | Pred(25) | $R^2$ |
|---|---:|---|---:|---:|---:|---:|
| Dummy Median | 610.04 | [415.07, 859.18] | 1526.37 | 181.92 | 0.0897 | -0.1198 |
| Ridge (`log1p`) | 752.63 | [215.32, 2098.37] | 5767.02 | 52.18 | 0.3269 | -14.9854 |
| **Random Forest** | **374.66** | **[233.13, 560.78]** | **1089.83** | 66.86 | 0.2692 | **0.4291** |
| Gradient Boosting | 383.54 | [238.94, 553.54] | 1058.24 | 65.74 | 0.3077 | 0.4617 |
| HistGradientBoosting | 411.41 | [262.09, 576.67] | 1103.64 | 54.05 | 0.3141 | 0.4146 |

- **Quantile P10–P90 Coverage**: `0.5962` empirical OOF coverage (vs `0.80` nominal target; mean interval width `616.46` PM), demonstrating under-coverage on small-sample heavy-tailed project data.
- **Cross-Dataset Generalization**: `GradientBoosting` achieves MAE `498.14` PM (`NASA93 → COCOMO81`) and `320.29` PM (`COCOMO81 → NASA93`), whereas unclipped `Ridge(log1p)` suffers extreme tail blow-up (`RMSE 5335.01` PM) on `COCOMO81 → NASA93`.
- **Feature Ablation (`Ridge`)**: `kloc_only` MAE `388.31` vs `drivers_only` MAE `557.76`, confirming KLOC dominates project-level scale while cost drivers refine relative adjustments.

### 6.2 Task D: Static Module Defect Risk (`NASA JM1`, $n=8,907$ deduplicated)

| Model | ROC-AUC | PR-AUC | F1 | Precision | Recall | Brier | Latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dummy Majority | 0.5000 | 0.2250 | 0.0000 | 0.0000 | 0.0000 | 0.2250 | 0.02 |
| Logistic Regression | 0.6917 | 0.3948 | 0.4323 | 0.3800 | 0.5012 | 0.2215 | 0.95 |
| Random Forest | 0.7086 | 0.4165 | 0.4702 | 0.3997 | 0.5711 | 0.2033 | 16.50 |
| HistGradientBoosting | 0.7084 | 0.4074 | 0.1937 | 0.4667 | 0.1222 | 0.1594 | 1.63 |
| **Calibrated HistGB (Isotonic)** | **0.7111** | **0.4109** | 0.1866 | 0.5000 | 0.1147 | **0.1580** | 12.16 |

- **5-Seed Stability (`42, 123, 456, 789, 2026`)**: ROC-AUC `0.7090 ± 0.0102`, PR-AUC `0.4279 ± 0.0173`, Brier `0.1564 ± 0.0019`.
- **Feature Ablation (`HistGB`)**: `loc_only` ROC-AUC `0.6855` → `mccabe_subset` `0.6742` → `full_halstead_mccabe` `0.7084` (PR-AUC `0.3786 → 0.4074`).

### 6.3 Blocked & Experimental Tasks (Honest Negative Results)
- **Desharnais (`effort_desharnais_fp_v1`)**: Kept `experimental` due to small sample size ($n=77$) and 1980s function-point domain.
- **Schedule Duration ML & Currency Cost ML**: Explicitly `blocked` — public PROMISE/NASA datasets lack observed change-level calendar durations and modern multi-currency expenditure labels.

---

## 6.5 Multi-Repository Co-Change & Cold-Start Study

An initial single-repository chronological study on `Impact-Grid` (`28` filtered commits, `19` train / `9` test) yielded `Recall@5 = 0.0` (`MRR@5 = 0.0`) vs popularity baseline `0.1111` due to 100% cold-start test files absent from the training window. To test whether temporal decay and structural module fallback resolve cold-start sparsity, we collected `197` filtered maintenance commits (`2–50` files) across three permissive open-source repositories (`Impact-Grid` MIT, `pallets/click` BSD-3-Clause, `fastapi/fastapi` MIT) using blobless git metadata (`ml/datasets/build_multi_repo_cochange.py`).

Across `61` chronological held-out test queries (70/30 per-repo split):
- **Popularity baseline**: `Recall@5 = 0.4590` (95% CI `[0.3357, 0.5902]`), `Precision@5 = 0.1443`, `MRR@5 = 0.3071`, `nDCG@5 = 0.2527`, `coverage = 1.000`.
- **Raw co-change frequency**: `Recall@5 = 0.3607` (`[0.2459, 0.4754]`), `Precision@5 = 0.1082`, `MRR@5 = 0.2984`, `nDCG@5 = 0.2532`, `coverage = 0.6230`.
- **Temporally weighted co-change (30-day decay)**: `Recall@5 = 0.3934` (`[0.2701, 0.5246]`), `Precision@5 = 0.1410`, `MRR@5 = 0.3082`, `nDCG@5 = 0.2840`, `coverage = 0.6230`.
- **Hybrid temporal co-change + module directory fallback**: `Recall@5 = 0.4590` (`[0.3279, 0.5902]`), **`Precision@5 = 0.1541`**, **`MRR@5 = 0.3628`**, **`nDCG@5 = 0.3173`**, `coverage = 0.8689`.

These results empirically support keeping structural AST/module analysis primary while combining temporally decayed co-change for ranking.

---

## 7. Threats to Validity, Ethics & Limitations

1. **Historical Domain Shift**: COCOMO81/NASA93 (1981–1993 aerospace/defense) and JM1 (C modules) do not directly represent modern web/microservices change-request deltas. Impact Grid enforces strict schema guards (`HybridImpactPredictor` refuses inference if Halstead/McCabe features are missing) and uses deterministic PERT + tenant-calibrated actual outcomes as the primary engine.
2. **Quantile Under-Coverage**: Empirical P10–P90 coverage (`59.6%`) on small $n=156$ data is narrower than nominal `80%`; UI labels explicitly mark intervals as assumption/model-reference ranges.
3. **Privacy**: Zero private company data, PII, or repository secrets are included in datasets or model artifacts.

---

## 8. Reproducibility

```bash
cd Impact-Grid
.venv/bin/python ml/datasets/build_datasets.py
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python ml/train_and_evaluate.py
.venv/bin/python ml/hf_kaggle/prepare_publications.py
```

---

## References

1. Boehm, B. W. (1981). *Software Engineering Economics*. Prentice-Hall.
2. Boehm, B. W., et al. (2000). *Software Cost Estimation with COCOMO II*. Prentice-Hall.
3. Brooks, F. P. (1975). *The Mythical Man-Month*. Addison-Wesley.
4. Desharnais, J. M. (1989). *Analyse statistique de la productivité des projets informatiques à partir de la technique des points de fonction*. Université du Québec à Montréal.
5. Menzies, T., Greenwald, J., & Frank, A. (2007). Data Mining Static Code Attributes to Learn Defect Predictors. *IEEE TSE*, 33(1), 2–13.
6. Shepperd, M., Song, Q., Sun, Z., & Mair, C. (2013). Data Quality: Some Comments on the NASA Software Defect Datasets. *IEEE TSE*, 39(9), 1208–1215.
7. Zimmermann, T., Weißgerber, P., Diehl, S., & Zeller, A. (2005). Mining Version Histories to Guide Software Changes. *IEEE TSE*, 31(6), 429–445.
