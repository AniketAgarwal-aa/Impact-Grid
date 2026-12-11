# Impact Grid Dataset Card (v1.0.0)

## 1. Overview & Strict Separation Policy
Impact Grid maintains a strict boundary between **observed real-world software engineering datasets** and **synthetic simulation benchmarks**:
- Observed datasets (`is_synthetic = false`): sourced exclusively from public PROMISE / NASA Software Engineering repositories with documented provenance.
- Synthetic benchmarks (`is_synthetic = true`): generated strictly for simulator stress-testing, schema verification, and constraint-probability testing. **Never used to train production ML models or reported as real-world observations.**

## 2. Dataset Inventory

### A. `effort_cocomo_nasa_observed.csv`
- **Source & Provenance**: PROMISE Software Engineering Repository — `cocomo81.arff` (Boehm, 1981; transcribed by Srinivasan & Fisher; curated by Tim Menzies) + `nasa93.arff` (NASA software project effort records).
- **Records**: 156 projects (63 COCOMO-81 + 93 NASA-93; 0 duplicates).
- **Features**: `log1p(kloc)` / `kloc` (KSLOC / equivalent physical KLOC) and 15 COCOMO-81 effort multipliers (`rely`, `data`, `cplx`, `time`, `stor`, `virt`, `turn`, `acap`, `aexp`, `pcap`, `vexp`, `lexp`, `modp`, `tool`, `sced`). NASA-93 nominal letter ratings (`vl`, `l`, `n`, `h`, `vh`, `xh`) were mapped using Boehm's published COCOMO-81 multiplier table.
- **Target**: `effort_pm` (actual person-months) and `effort_hours` (`effort_pm * 152` standard person-hours/month).
- **Limitations**: Project-level historical effort (1970s–1990s aerospace/enterprise projects), NOT change-request-level deltas.

### B. `effort_desharnais_observed.csv`
- **Source & Provenance**: PROMISE Software Engineering Repository — `desharnais.arff` (J. M. Desharnais, 1989; donated by Martin Shepperd).
- **Records**: 77 clean rows (81 raw; 4 rows with missing `TeamExp`/`ManagerExp` `-1` dropped).
- **Features**: `TeamExp`, `ManagerExp`, `Transactions`, `Entities`, `PointsAdjust`, `Envergure`, `Language`.
- **Target**: `Effort` (person-hours).
- **Limitations**: Small sample size (`n=77`); retained as `experimental` research benchmark only.

### C. `risk_defects_jm1_observed.csv`
- **Source & Provenance**: PROMISE / NASA Metrics Data Program — `jm1.arff`.
- **Records**: 8,907 deduplicated modules (10,885 raw; 5 NaN rows dropped; **1,973 exact duplicate rows removed** to prevent train/test leakage).
- **Positive Rate**: 22.5% (`defects = 1`).
- **Features**: 21 McCabe & Halstead static complexity metrics (`loc`, `v(g)`, `ev(g)`, `iv(g)`, `n`, `v`, `l`, `d`, `i`, `e`, `b`, `t`, `lOCode`, `lOComment`, `lOBlank`, `locCodeAndComment`, `uniq_Op`, `uniq_Opnd`, `total_Op`, `total_Opnd`, `branchCount`).
- **Target**: `defects` (`0` = clean, `1` = defective).
- **Limitations**: Module-level static C-era code metrics; captures structural complexity propensity, not runtime/business logic errors.

### D. `impact_grid_synthetic_benchmark.csv`
- **Provenance**: Deterministic synthetic generator (`seed=42`, `is_synthetic=true`).
- **Purpose**: Monte Carlo simulation stress testing, schema validation, and load benchmarking. Not real-world observations.

## 3. Licensing & Redistribution (Source-by-Source Rights)
- See `ml/datasets/RIGHTS_MANIFEST.json` for full source URLs, original authors, license evidence, and SHA-256 checksums.
- **NASA93 & NASA JM1**: US Government / NASA Metrics Data Program public research releases with attribution.
- **COCOMO-81 & Desharnais**: PROMISE Software Engineering Repository academic research benchmarks; original ARFF headers do not carry an explicit SPDX CC-BY-4.0 grant, so Impact Grid preserves original donor attributions without claiming blanket CC-BY-4.0 ownership over third-party records.
- **Impact Grid Synthetic Benchmark**: Original project-owned artifact (`MIT` / `CC-BY-4.0`), strictly isolated (`is_synthetic=true`).
