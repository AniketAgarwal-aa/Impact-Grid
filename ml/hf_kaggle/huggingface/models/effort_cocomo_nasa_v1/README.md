---
license: mit
library_name: scikit-learn
tags:
- impact-grid
- project_level_effort_cocomo_nasa
---

# Model Card: `effort_cocomo_nasa_v1`

- **Project**: Impact Grid v6.0.0
- **Task**: `project_level_effort_cocomo_nasa`
- **Architecture**: `random_forest`
- **Promotion Status**: `approved`
- **Dataset Version**: `1.0.0`
- **Artifact Path**: `ml/artifacts/effort_cocomo_nasa_v1.joblib`
- **SHA-256 Checksum**: `2161d15b7f60d18aecab15e14d51a56dd5eb9dc888dd6913626d12a8f1c408fa`
- **Artifact Size (KB)**: `174.21`

## Evaluation Metrics (Held-Out / GroupKFold)
```json
{
  "mae": 374.659,
  "rmse": 1089.834,
  "mdae": 66.86,
  "mmre": 0.7481,
  "pred25": 0.2692,
  "pred30": 0.3526,
  "r2": 0.4291,
  "mae_ci95": [
    233.125,
    560.781
  ]
}
```

## Intended Use & Limitations
Trained on project-level COCOMO81 + NASA93 (KLOC + 15 cost drivers -> person-months). Applicable when KLOC/driver inputs exist; NOT a replacement for change-request delta estimation without KLOC/driver mapping.

## Reproducible Inference Example
```python
import joblib, hashlib
bundle = joblib.load('ml/artifacts/effort_cocomo_nasa_v1.joblib')
print('Features:', bundle['feature_names'])
```
