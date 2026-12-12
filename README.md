# AML Transaction Monitoring & Alert Triage Engine (SQL + Python)

An end-to-end **Anti-Money Laundering (AML)** transaction monitoring and alert triage portfolio project built with **SQLite (SQL)**, **Python**, and **Jupyter Notebook**.

> **Start Here (Recommended for GitHub):** Open [`notebooks/aml_walkthrough.ipynb`](notebooks/aml_walkthrough.ipynb) for the complete step-by-step narrative, readable SQL outputs, inline charts, and real customer case studies.

Rather than relying on a single static amount threshold (which floods compliance teams with false positives), this project implements **4 behavioral & regulatory SQL detection rules** and combines them into a **composite AML Risk Scoring & Alert Triage Mart** — cutting false positives by **96.1%** while preserving **100.0% recall** on planted money-laundering typologies.

---

## Business Problem: Overcoming AML Alert Fatigue

In retail and SME banking, naive single-threshold rules (e.g., *"flag any transaction >= €8,500"*) generate massive **alert noise**:
- Legitimate B2B freelancers, SMEs, and high-net-worth customers routinely trigger threshold alerts.
- Meanwhile, sophisticated launderers deliberately stay *under* reporting limits (**Structuring / Smurfing**) or split funds across fast **Money Mule** pass-through cycles.

This project demonstrates how **behavioral SQL analytics** + **multi-signal risk scoring** separate genuine financial crime patterns from legitimate high-value banking activity.

---

## Key Results (300 Customers | 10,509 Transactions | €9.34M Volume)

| Detection Approach | Total Alerts | True Positives | False Positives | Precision | Recall | F1 Score |
|---|---:|---:|---:|---:|---:|---:|
| **Naive Threshold Rule** (`Tx >= €8,500`) | 65 | 14 | 51 | 21.5% | 63.6% | 32.2% |
| **Multi-Signal SQL Engine** (`Risk Score >= 25`) | **24** | **22** | **2** | **91.7%** | **100.0%** | **95.7%** |

- **96.1% reduction in False Positives** (from 51 down to 2)
- **+70.2 percentage-point gain in Alert Precision** (`21.5%` -> `91.7%`)
- **Zero missed true AML cases** (`22 / 22` caught, including hybrid multi-typology actors)

![Alert Precision Comparison](reports/figures/01_alert_precision_comparison.png)

---

## AML Typologies & SQL Techniques Implemented

All detection logic lives in modular, readable SQL queries inside [`sql/`](sql/):

| Rule | AML Typology | SQL Techniques Used | Risk Weight |
|---|---|---|---:|
| [`02_rule_structuring_smurfing.sql`](sql/02_rule_structuring_smurfing.sql) | **Structuring / Smurfing** (`>= 3` deposits of €8,000–€9,999.99 totaling `>= €18,000` in 48h) | CTEs + Rolling window frame (`RANGE BETWEEN 2.0 PRECEDING AND CURRENT ROW`) over `julianday()` | `+35` |
| [`03_rule_rapid_passthrough.sql`](sql/03_rule_rapid_passthrough.sql) | **Money Mule / Rapid Pass-Through** (`>= 2` inbound -> outbound cycles within 4h at 85–105% exit ratio) | Significant-flow filtering + temporal self-join on `account_id` | `+35` |
| [`04_rule_velocity_anomaly.sql`](sql/04_rule_velocity_anomaly.sql) | **Behavioral Velocity Anomaly** (7-day volume `>= 4.0x` prior weekly baseline & `>= 2.5x` declared income) | Conditional aggregations, KYC income normalization, `NULLIF` division guards | `+30` |
| [`05_rule_high_risk_corridor.sql`](sql/05_rule_high_risk_corridor.sql) | **High-Risk FATF Corridor & PEP Exposure** (Transfers to Grey/Black-listed jurisdictions + PEP modifier) | Multi-table joins with `high_risk_jurisdictions` + `GROUP_CONCAT(DISTINCT ...)` | `+25` (+15 PEP) |
| [`06_aml_risk_scoring_mart.sql`](sql/06_aml_risk_scoring_mart.sql) | **Alert Triage & Risk Scoring Mart** (Aggregates all 4 rules into `CRITICAL` / `HIGH` / `MEDIUM` / `LOW`) | Multi-CTE pipeline, `COALESCE`, composite scoring & tier classification | Final Score |

> **Audit Integrity Note:** The synthetic data generator stores simulation labels in `audit_simulation_labels` strictly for post-hoc precision/recall benchmarking in Python. None of the SQL detection queries read or reference that table.

![Typology Breakdown](reports/figures/02_typology_breakdown.png)

![Risk Score vs Volume](reports/figures/03_risk_score_vs_volume.png)

---

## Project Structure

```text
├── notebooks/
│   └── aml_walkthrough.ipynb           # Guided story-style walkthrough (renders on GitHub)
├── sql/
│   ├── 01_exploratory_overview.sql     # Channel & direction portfolio summary
│   ├── 02_rule_structuring_smurfing.sql
│   ├── 03_rule_rapid_passthrough.sql
│   ├── 04_rule_velocity_anomaly.sql
│   ├── 05_rule_high_risk_corridor.sql
│   └── 06_aml_risk_scoring_mart.sql    # Unified AML Risk Score & Priority Triage mart
├── src/
│   ├── generate_data.py                # Reproducible 90-day SQLite AML dataset generator
│   └── run_analysis.py                 # Executes SQL pipeline, benchmarks & exports charts
├── reports/
│   └── figures/                        # High-resolution PNG charts embedded in README
├── tests/
│   └── test_aml_engine.py              # Automated pytest verification of DB, SQL & metrics
├── pyproject.toml
└── requirements.txt
```

---

## Quickstart

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Generate SQLite database, run all SQL detection rules, and export README charts
python -m src.run_analysis

# 4. Run automated tests
pytest -v
```

To inspect or re-run the interactive narrative, open [`notebooks/aml_walkthrough.ipynb`](notebooks/aml_walkthrough.ipynb) in VS Code or Jupyter.

---

## Future Improvements

- **Entity Resolution / Network Graph**: Detect shared counterparties or mule rings across multiple customer accounts.
- **Dynamic Peer-Group Thresholds**: Replace fixed rule cutoffs with segment-specific percentiles (Retail vs. SME vs. HNWI).
- **SAR Narrative Export**: Auto-generate a draft Suspicious Activity Report (SAR) summary markdown/PDF for `CRITICAL` cases.
