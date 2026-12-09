---
license: other
license_name: mixed-academic-and-public-domain
task_categories:
- tabular-regression
- tabular-classification
tags:
- software-engineering
- effort-estimation
- defect-prediction
- impact-grid
---

# Impact Grid Curated Software Engineering Benchmark Datasets (v1.0.0)

Curated, deduplicated, and schema-validated software engineering datasets prepared by Impact Grid (`v6.0.0`).
Includes both **observed public PROMISE/NASA datasets** (`is_synthetic=false`) and a strictly separated **synthetic simulator stress-test dataset** (`is_synthetic=true`).

## Licensing & Provenance Notice
Third-party PROMISE datasets are **not** relicensed under CC-BY-4.0:
- **NASA93 & NASA JM1**: US Government / NASA Metrics Data Program public research releases with attribution (`1,973` exact duplicate rows removed from JM1 to prevent leakage).
- **COCOMO-81 & Desharnais**: PROMISE Software Engineering Repository academic benchmarks (Boehm 1981; Desharnais 1989; Shepperd) without explicit SPDX license headers; retained with original attribution for non-commercial academic reproducibility.
- **Synthetic Benchmark**: Project-owned deterministic simulation benchmark (`seed=42`, MIT). Never presented as real-world observation.

## Files & SHA-256 Checksums
| Dataset | Rows | Synthetic | SHA-256 |
|---|---:|---|---|
| `effort_cocomo_nasa_observed` | 156 | `False` | `ddb0c70fce61d3034baf64ff6a47db4828625b9973f5a7ec0bf0e71cf648c405` |
| `effort_desharnais_observed` | 77 | `False` | `61e4aae00f49d5d88becb67a1ac5ed2bba0c8917011a2e25f86efecd178a34aa` |
| `risk_defects_jm1_observed` | 8907 | `False` | `d2f1ab99abcd93422b46f9d623c4bada6c1b25e9d1b450b150996e5ce877cc3e` |
| `impact_grid_synthetic_benchmark` | 250 | `True` | `a8af1b7864d2626d793413397d0a1146ce734cbe788d18fb51ccd2d6573429bf` |
