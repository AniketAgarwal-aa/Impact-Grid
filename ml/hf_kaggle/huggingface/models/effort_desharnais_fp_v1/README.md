---
license: mit
library_name: scikit-learn
tags:
- impact-grid
- project_level_effort_desharnais_fp
---

# Model Card: `effort_desharnais_fp_v1`

- **Project**: Impact Grid v6.0.0
- **Task**: `project_level_effort_desharnais_fp`
- **Architecture**: `random_forest`
- **Promotion Status**: `experimental`
- **Dataset Version**: `1.0.0`
- **Artifact Path**: `ml/artifacts/effort_desharnais_fp_v1.joblib`
- **SHA-256 Checksum**: `f424a83e09f7ab458de1f81a473e213533073e89436e22374a9a508e049785ef`
- **Artifact Size (KB)**: `51.6`

## Evaluation Metrics (Held-Out / GroupKFold)
```json
{
  "mae": 2012.65,
  "rmse": 3193.281,
  "mdae": 1094.374,
  "mmre": 0.5639,
  "pred25": 0.3636,
  "pred30": 0.4286,
  "r2": 0.411
}
```

## Intended Use & Limitations
Kept experimental due to small sample size (n=77) and legacy 1980s function-point domain.

## Reproducible Inference Example
```python
import joblib, hashlib
bundle = joblib.load('ml/artifacts/effort_desharnais_fp_v1.joblib')
print('Features:', bundle['feature_names'])
```
