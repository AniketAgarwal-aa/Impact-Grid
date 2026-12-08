---
license: mit
library_name: scikit-learn
tags:
- impact-grid
- module_static_defect_risk_jm1
---

# Model Card: `defect_risk_jm1_v1`

- **Project**: Impact Grid v6.0.0
- **Task**: `module_static_defect_risk_jm1`
- **Architecture**: `calibrated_hist_gb`
- **Promotion Status**: `approved`
- **Dataset Version**: `1.0.0`
- **Artifact Path**: `ml/artifacts/defect_risk_jm1_v1.joblib`
- **SHA-256 Checksum**: `2d8bf8c53fec9c0d6b94acf36266c1956360ea451cd13c11eaab41c0fe536846`
- **Artifact Size (KB)**: `269.57`

## Evaluation Metrics (Held-Out / GroupKFold)
```json
{
  "roc_auc": 0.7111,
  "pr_auc": 0.4109,
  "f1": 0.1866,
  "precision": 0.5,
  "recall": 0.1147,
  "brier_score": 0.158,
  "latency_ms": 12.1632
}
```

## Intended Use & Limitations
Trained on deduplicated NASA JM1 static C/software module metrics (LOC, McCabe, Halstead). Scores static module defect propensity ONLY when full Halstead/McCabe schema is supplied; never used for schedule, budget, or business risk.

## Reproducible Inference Example
```python
import joblib, hashlib
bundle = joblib.load('ml/artifacts/defect_risk_jm1_v1.joblib')
print('Features:', bundle['feature_names'])
```
