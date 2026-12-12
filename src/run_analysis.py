"""
AML Analysis Pipeline & Report Generator.

Executes modular SQL detection rules against the SQLite AML database,
benchmarks the multi-signal AML Risk Scoring engine against a naive
single-threshold baseline rule, and exports publication-ready charts
to `reports/figures/`.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Dict, Tuple

import matplotlib
if "ipykernel" not in sys.modules:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.generate_data import DEFAULT_DB_PATH, generate_aml_database

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = PROJECT_ROOT / "sql"
REPORTS_DIR = PROJECT_ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"


def load_sql(filename: str) -> str:
    """Read a SQL query file from the `sql/` directory."""
    return (SQL_DIR / filename).read_text(encoding="utf-8")


def run_sql_query(conn: sqlite3.Connection, filename: str) -> pd.DataFrame:
    """Execute a SQL file and return results as a pandas DataFrame."""
    query = load_sql(filename)
    return pd.read_sql_query(query, conn)


def ensure_database(db_path: Path = DEFAULT_DB_PATH, force_rebuild: bool = False) -> Path:
    """Ensure the SQLite AML database exists, generating it if needed."""
    if force_rebuild or not db_path.exists():
        return generate_aml_database(db_path=db_path)
    return db_path


def compute_benchmark_metrics(df_eval: pd.DataFrame) -> Dict[str, Dict[str, float]]:
    """
    Compare a naive single-threshold rule (any tx >= 8,500 EUR) against
    the Multi-Signal SQL Risk Engine (`is_aml_alert == 1`).
    """
    y_true = df_eval["is_true_aml"].astype(int)

    def _metrics(y_pred: pd.Series) -> Dict[str, float]:
        tp = int(((y_pred == 1) & (y_true == 1)).sum())
        fp = int(((y_pred == 1) & (y_true == 0)).sum())
        fn = int(((y_pred == 0) & (y_true == 1)).sum())
        tn = int(((y_pred == 0) & (y_true == 0)).sum())
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        return {
            "total_alerts": tp + fp,
            "true_positives": tp,
            "false_positives": fp,
            "false_negatives": fn,
            "true_negatives": tn,
            "precision_pct": round(precision * 100, 1),
            "recall_pct": round(recall * 100, 1),
            "f1_pct": round(f1 * 100, 1),
        }

    naive_pred = (df_eval["naive_large_tx_count"] >= 1).astype(int)
    engine_pred = df_eval["is_aml_alert"].astype(int)

    naive_stats = _metrics(naive_pred)
    engine_stats = _metrics(engine_pred)

    fp_naive = naive_stats["false_positives"]
    fp_engine = engine_stats["false_positives"]
    fp_reduction = ((fp_naive - fp_engine) / fp_naive * 100) if fp_naive > 0 else 0.0

    return {
        "naive_threshold_rule": naive_stats,
        "multi_signal_sql_engine": engine_stats,
        "summary": {
            "total_customers": int(len(df_eval)),
            "true_aml_cases": int(y_true.sum()),
            "false_positive_reduction_pct": round(fp_reduction, 1),
        },
    }


def _plot_precision_comparison(metrics: Dict, out_path: Path) -> None:
    """Chart 1: Naive Single-Threshold Rule vs. Multi-Signal SQL Engine."""
    naive = metrics["naive_threshold_rule"]
    engine = metrics["multi_signal_sql_engine"]

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.8), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")

    # Left panel: Alert Breakdown (True Positives vs False Positives)
    labels = ["Naive Rule\n(Tx >= €8,500)", "Multi-Signal\nSQL Engine"]
    tps = [naive["true_positives"], engine["true_positives"]]
    fps = [naive["false_positives"], engine["false_positives"]]

    x = [0, 1]
    width = 0.5
    axes[0].bar(x, tps, width, label="True Positives (Real AML)", color="#0F766E")
    axes[0].bar(x, fps, width, bottom=tps, label="False Positives (Noise)", color="#E11D48", alpha=0.85)
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(labels, fontsize=10, fontweight="bold")
    axes[0].set_ylabel("Flagged Customers (Alerts)", fontsize=10)
    axes[0].set_title("Alert Volume & Noise Reduction", fontsize=11.5, fontweight="bold", pad=12)
    axes[0].legend(frameon=False, loc="upper right")
    axes[0].grid(axis="y", linestyle="--", alpha=0.35)
    axes[0].spines["top"].set_visible(False)
    axes[0].spines["right"].set_visible(False)

    for i, (tp, fp) in enumerate(zip(tps, fps)):
        total = tp + fp
        axes[0].text(i, total + 1.0, f"{total} alerts\n({fp} FP)", ha="center", va="bottom", fontsize=9, fontweight="bold")

    # Right panel: Precision & Recall Comparison
    metric_names = ["Precision (%)", "Recall (%)", "F1 Score (%)"]
    naive_vals = [naive["precision_pct"], naive["recall_pct"], naive["f1_pct"]]
    engine_vals = [engine["precision_pct"], engine["recall_pct"], engine["f1_pct"]]

    x2 = [0, 1, 2]
    w2 = 0.34
    b1 = axes[1].bar([p - w2 / 2 for p in x2], naive_vals, w2, label="Naive Rule", color="#94A3B8")
    b2 = axes[1].bar([p + w2 / 2 for p in x2], engine_vals, w2, label="Multi-Signal SQL Engine", color="#1D4ED8")
    axes[1].set_xticks(x2)
    axes[1].set_xticklabels(metric_names, fontsize=10, fontweight="bold")
    axes[1].set_ylim(0, 128)
    axes[1].set_ylabel("Percentage (%)", fontsize=10)
    axes[1].set_title("Detection Quality Benchmark", fontsize=11.5, fontweight="bold", pad=12)
    axes[1].legend(frameon=False, loc="upper left", ncol=2)
    axes[1].grid(axis="y", linestyle="--", alpha=0.35)
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)

    for bar in list(b1) + list(b2):
        h = bar.get_height()
        axes[1].text(bar.get_x() + bar.get_width() / 2, h + 2, f"{h:.1f}%", ha="center", va="bottom", fontsize=8.5, fontweight="bold")

    fp_red = metrics["summary"]["false_positive_reduction_pct"]
    fig.suptitle(
        f"AML Alert Efficiency: {fp_red:.1f}% Reduction in False Positives via Multi-Signal SQL Scoring",
        fontsize=13,
        fontweight="bold",
        y=1.02,
    )
    plt.tight_layout()
    fig.savefig(out_path, bbox_inches="tight", dpi=150)
    plt.close(fig)


def _plot_typology_breakdown(df_mart: pd.DataFrame, out_path: Path) -> None:
    """Chart 2: Flagged Alerts by SQL Typology Rule & Alert Priority."""
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.6), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")

    typology_counts = {
        "Structuring / Smurfing": int(df_mart["flag_structuring"].sum()),
        "Rapid Pass-Through (Mule)": int(df_mart["flag_rapid_passthrough"].sum()),
        "Velocity Anomaly": int(df_mart["flag_velocity_anomaly"].sum()),
        "High-Risk FATF Corridor": int(df_mart["flag_high_risk_corridor"].sum()),
    }
    names = list(typology_counts.keys())
    counts = list(typology_counts.values())

    colors = ["#2563EB", "#7C3AED", "#D97706", "#DC2626"]
    bars = axes[0].barh(names, counts, color=colors, height=0.55)
    axes[0].invert_yaxis()
    axes[0].set_xlabel("Flagged Accounts", fontsize=10)
    axes[0].set_title("SQL Rule Triggers by AML Typology", fontsize=11.5, fontweight="bold", pad=10)
    axes[0].grid(axis="x", linestyle="--", alpha=0.35)
    axes[0].spines["top"].set_visible(False)
    axes[0].spines["right"].set_visible(False)
    axes[0].set_xlim(0, max(counts + [1]) * 1.25)

    for bar in bars:
        w = bar.get_width()
        axes[0].text(w + 0.3, bar.get_y() + bar.get_height() / 2, f"{int(w)}", va="center", fontsize=9.5, fontweight="bold")

    # Right panel: Alert Priority distribution among flagged accounts
    alerts = df_mart[df_mart["is_aml_alert"] == 1]
    tier_order = ["CRITICAL", "HIGH", "MEDIUM"]
    tier_counts = [int((alerts["alert_priority"] == t).sum()) for t in tier_order]
    tier_colors = ["#991B1B", "#EA580C", "#CA8A04"]
    bars2 = axes[1].bar(tier_order, tier_counts, color=tier_colors, width=0.5)
    axes[1].set_ylabel("Customer Alerts", fontsize=10)
    axes[1].set_title("Alert Triage Queue by Priority Tier", fontsize=11.5, fontweight="bold", pad=10)
    axes[1].grid(axis="y", linestyle="--", alpha=0.35)
    axes[1].spines["top"].set_visible(False)
    axes[1].spines["right"].set_visible(False)
    axes[1].set_ylim(0, max(tier_counts + [1]) * 1.25)

    for bar in bars2:
        h = bar.get_height()
        axes[1].text(bar.get_x() + bar.get_width() / 2, h + 0.3, f"{int(h)}", ha="center", va="bottom", fontsize=9.5, fontweight="bold")

    plt.tight_layout()
    fig.savefig(out_path, bbox_inches="tight", dpi=150)
    plt.close(fig)


def _plot_risk_score_vs_volume(df_eval: pd.DataFrame, out_path: Path) -> None:
    """Chart 3: Total 90-Day Volume vs. Composite AML Risk Score."""
    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")

    groups = [
        ("Normal", "Normal Customer", "#94A3B8", 35, 0.55),
        ("Legitimate_HighValue", "Legitimate High-Value (Decoy)", "#0284C7", 75, 0.9),
        ("True_AML", "True AML Typology", "#DC2626", 85, 0.9),
    ]

    df_plot = df_eval.copy()
    df_plot["plot_group"] = df_plot["planted_typology"].apply(
        lambda t: t if t in ("Normal", "Legitimate_HighValue") else "True_AML"
    )

    for grp_key, label, color, size, alpha in groups:
        sub = df_plot[df_plot["plot_group"] == grp_key]
        ax.scatter(
            sub["total_volume_eur"] / 1000.0,
            sub["risk_score"],
            c=color,
            s=size,
            alpha=alpha,
            edgecolors="white",
            linewidth=0.6,
            label=f"{label} (n={len(sub)})",
        )

    ax.axhline(25, color="#B91C1C", linestyle="--", linewidth=1.3, label="Alert Threshold (Risk Score >= 25)")
    ax.set_xlabel("Total 90-Day Transaction Volume (€ Thousands)", fontsize=10.5)
    ax.set_ylabel("Composite SQL AML Risk Score", fontsize=10.5)
    ax.set_title(
        "Separating True AML Risk from Legitimate High-Value Activity",
        fontsize=12.5,
        fontweight="bold",
        pad=12,
    )
    ax.grid(True, linestyle="--", alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(frameon=True, facecolor="white", framealpha=0.9, loc="upper left", fontsize=9)

    plt.tight_layout()
    fig.savefig(out_path, bbox_inches="tight", dpi=150)
    plt.close(fig)


def run_pipeline(force_rebuild_db: bool = False) -> Tuple[pd.DataFrame, Dict]:
    """Run the full SQL + Python AML analysis pipeline and export summary charts."""
    db_path = ensure_database(force_rebuild=force_rebuild_db)
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        df_mart = run_sql_query(conn, "06_aml_risk_scoring_mart.sql")
        df_labels = pd.read_sql_query("SELECT * FROM audit_simulation_labels", conn)

    df_eval = df_mart.merge(df_labels, on="customer_id", how="left")
    metrics = compute_benchmark_metrics(df_eval)

    _plot_precision_comparison(metrics, FIGURES_DIR / "01_alert_precision_comparison.png")
    _plot_typology_breakdown(df_mart, FIGURES_DIR / "02_typology_breakdown.png")
    _plot_risk_score_vs_volume(df_eval, FIGURES_DIR / "03_risk_score_vs_volume.png")

    return df_eval, metrics


if __name__ == "__main__":
    _, summary_metrics = run_pipeline(force_rebuild_db=True)
    print(json.dumps(summary_metrics, indent=2))
