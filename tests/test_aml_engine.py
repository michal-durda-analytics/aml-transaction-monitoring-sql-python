"""Automated tests for the AML SQL detection rules and Python pipeline."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.generate_data import generate_aml_database
from src.run_analysis import compute_benchmark_metrics, run_sql_query


@pytest.fixture(scope="module")
def aml_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Create a fresh temporary SQLite AML database for isolated tests."""
    tmp_dir = tmp_path_factory.mktemp("aml_data")
    return generate_aml_database(db_path=tmp_dir / "test_aml.db", seed=42, n_customers=300)


def test_database_schema_and_counts(aml_db: Path) -> None:
    with sqlite3.connect(aml_db) as conn:
        cust_count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        acc_count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        tx_count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        true_aml_count = conn.execute(
            "SELECT COUNT(*) FROM audit_simulation_labels WHERE is_true_aml = 1"
        ).fetchone()[0]

    assert cust_count == 300
    assert acc_count == 300
    assert tx_count > 9000
    assert true_aml_count == 22


def test_individual_sql_rules_execute_and_flag_patterns(aml_db: Path) -> None:
    sql_rules = [
        ("01_exploratory_overview.sql", 5),
        ("02_rule_structuring_smurfing.sql", 5),
        ("03_rule_rapid_passthrough.sql", 5),
        ("04_rule_velocity_anomaly.sql", 4),
        ("05_rule_high_risk_corridor.sql", 4),
    ]
    with sqlite3.connect(aml_db) as conn:
        for filename, min_rows in sql_rules:
            df = run_sql_query(conn, filename)
            assert len(df) >= min_rows, f"{filename} returned fewer rows than expected"


def test_scoring_mart_reduces_false_positives(aml_db: Path) -> None:
    with sqlite3.connect(aml_db) as conn:
        df_mart = run_sql_query(conn, "06_aml_risk_scoring_mart.sql")
        df_labels = run_sql_query(conn, "01_exploratory_overview.sql")  # sanity check
        assert not df_labels.empty
        labels_df = conn.execute(
            "SELECT customer_id, is_true_aml, planted_typology FROM audit_simulation_labels"
        ).fetchall()

    import pandas as pd

    df_labels_full = pd.DataFrame(
        labels_df, columns=["customer_id", "is_true_aml", "planted_typology"]
    )
    df_eval = df_mart.merge(df_labels_full, on="customer_id", how="inner")
    metrics = compute_benchmark_metrics(df_eval)

    naive = metrics["naive_threshold_rule"]
    engine = metrics["multi_signal_sql_engine"]

    assert engine["precision_pct"] > naive["precision_pct"]
    assert engine["recall_pct"] >= 90.0
    assert metrics["summary"]["false_positive_reduction_pct"] >= 90.0
    assert set(df_mart["alert_priority"].unique()).issubset({"CRITICAL", "HIGH", "MEDIUM", "LOW"})
