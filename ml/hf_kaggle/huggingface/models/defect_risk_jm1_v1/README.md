---
license: mit
library_name: scikit-learn
tags:
- impact-grid
- risk
---

# Model Card: `defect_risk_jm1_v1`

- **Project**: Impact Grid v6.0.0
- **Task**: `risk`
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
  "latency_ms": 9.6062
}
```

## Intended Use & Limitations
Trained on deduplicated NASA JM1 static C/software module metrics (LOC, McCabe, Halstead). Used to score repository-analyzed module complexity when repository metrics are available.

## Reproducible Inference Example
```python
import joblib, hashlib
bundle = joblib.load('ml/artifacts/defect_risk_jm1_v1.joblib')
print('Features:', bundle['feature_names'])
```
