# Impact Grid v6.0 — Machine Learning & Datasets

## 1. Scientific Scope & Data Discipline

Impact Grid strictly separates **observed public datasets**, **synthetic benchmarks**, and **explicitly blocked tasks**:

- **COCOMO81 + NASA93 (`ml/datasets/processed/effort_cocomo_nasa_observed.csv`)**: 156 observed projects with KLOC and effort (person-months). Approved model `effort_cocomo_nasa_v1` (RandomForestRegressor, CV MAE `374.66` vs Dummy `610.04`, $R^2 = 0.4291$). Valid only within observed KLOC/COCOMO scope; out-of-distribution requests automatically fall back to deterministic Engine v6.0.
- **Desharnais (`ml/datasets/processed/effort_desharnais_observed.csv`)**: 77 observed function-point projects (4 missing rows dropped). Marked **experimental** (`effort_desharnais_fp_v1`) due to high variance across small sample size.
- **NASA JM1 (`ml/datasets/processed/risk_defects_jm1_observed.csv`)**: 8,907 deduplicated modules (1,973 duplicate rows and 5 NaNs removed prior to splitting). Approved model `defect_risk_jm1_v1` (Calibrated `HistGradientBoostingClassifier`, held-out ROC-AUC `0.7111`, PR-AUC `0.4109`, Brier `0.158`, `9.61 ms` inference, `269.57 KB`).
- **Blocked Tasks**: Schedule duration ML (`Task B`) and Currency Cost ML (`Task C`) are explicitly blocked because no observed duration or currency-normalized cost labels exist in the verified public datasets.
- **Synthetic Benchmark (`ml/datasets/processed/impact_grid_synthetic_benchmark.csv`)**: 250 rows tagged `is_synthetic=true` for regression/benchmarking only; never merged into observed training sets.

## 2. Artifact Verification & Hybrid Inference

All trained `.joblib` artifacts in `ml/artifacts/` are SHA-256 checksummed in `ml/artifacts/registry.json`. At runtime, `HybridPredictor` (`backend/app/engines/hybrid_predictor.py`) verifies checksums before loading, combines deterministic Impact Engine v6.0 with scope-checked ML advisories and TF-IDF historical similarity, and exposes:
- `GET /api/ml/models`
- `GET /api/ml/evaluation`
- `POST /api/ml/similarity`
- `POST /api/ml/predict-hybrid`
