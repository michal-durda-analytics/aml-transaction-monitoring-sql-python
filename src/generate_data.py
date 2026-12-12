"""
Synthetic AML Transaction Dataset & SQLite Database Generator.

Generates a realistic 90-day banking transaction dataset in SQLite (`data/aml.db`)
containing:
  - Normal retail, freelancer, SME, and HNWI activity
  - Legitimate high-value edge cases (to model realistic false-positive traps)
  - Planted FATF-aligned AML typologies:
      1. Structuring / Smurfing (split deposits just under the 10,000 EUR threshold)
      2. Rapid Pass-Through / Money Mule (quick inbound -> outbound layering)
      3. Behavioral Velocity Anomaly (sudden spike vs. historical baseline & income)
      4. High-Risk Jurisdiction & PEP Exposure (corridors to FATF-monitored countries)
      5. Hybrid Multi-Signal Cases (combining multiple red flags)

Note: Ground-truth simulation labels are stored in a separate `audit_simulation_labels`
table strictly for post-hoc precision/recall evaluation in Python. None of the SQL
detection rules reference this table.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "aml.db"

FIRST_NAMES = [
    "Lukas", "Anna", "Mateusz", "Elena", "Marcus", "Sofia", "Jan", "Klara",
    "Henrik", "Nadia", "Tomasz", "Laura", "David", "Julia", "Viktor", "Marie",
    "Stefan", "Hannah", "Piotr", "Camille", "Daniel", "Olivia", "Adam", "Eva",
]
LAST_NAMES = [
    "Weber", "Kowalski", "Mueller", "Novak", "Schmidt", "Nowak", "Jensen",
    "Rossi", "Dubois", "Lindqvist", "Kaczmarek", "Becker", "Wagner", "Fischer",
    "Silva", "Hoffman", "Sokolov", "Bauer", "Meyer", "Zieliński", "Horvat", "Berg",
]

LOW_RISK_COUNTRIES = ["DE", "PL", "NL", "FR", "SE", "AT", "CZ", "ES", "IT", "BE"]
MEDIUM_RISK_COUNTRIES = ["TR", "AE", "CY", "MT", "HK", "SG"]
HIGH_RISK_COUNTRIES = [
    ("PA", "Panama", "High", "Grey List", 25),
    ("VG", "British Virgin Islands", "High", "Grey List", 25),
    ("NG", "Nigeria", "High", "Grey List", 25),
    ("MM", "Myanmar", "Critical", "Black List", 40),
    ("IR", "Iran", "Critical", "Black List", 40),
    ("KP", "North Korea", "Critical", "Black List", 40),
]


def _build_jurisdictions_df() -> pd.DataFrame:
    """Create reference table of country risk weights aligned with FATF tiers."""
    rows = []
    for code in LOW_RISK_COUNTRIES:
        rows.append((code, code, "Low", "None", 0))
    for code in MEDIUM_RISK_COUNTRIES:
        rows.append((code, code, "Medium", "Enhanced Monitoring", 10))
    for code, name, tier, fatf, weight in HIGH_RISK_COUNTRIES:
        rows.append((code, name, tier, fatf, weight))
    return pd.DataFrame(
        rows,
        columns=["country_code", "country_name", "risk_tier", "fatf_list", "risk_weight"],
    )


def _generate_customers_and_accounts(
    rng: np.random.Generator,
    n_customers: int = 300,
    end_date: datetime = datetime(2026, 11, 30, 23, 59, 59),
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Generate customer profiles, linked accounts, and simulation ground-truth labels.

    Population split (300 customers):
      - 260 Normal customers
      -  18 Legitimate High-Value / Edge-case customers (false-positive decoys)
      -  22 True AML actors across 5 typology groups
    """
    typology_assignments: List[str] = (
        ["Normal"] * 260
        + ["Legitimate_HighValue"] * 18
        + ["Structuring"] * 5
        + ["Money_Mule"] * 5
        + ["Velocity_Anomaly"] * 4
        + ["High_Risk_Corridor"] * 4
        + ["Hybrid_MultiSignal"] * 4
    )
    assert len(typology_assignments) == n_customers
    rng.shuffle(typology_assignments)

    customers_rows = []
    accounts_rows = []
    labels_rows = []

    for idx in range(1, n_customers + 1):
        cust_id = f"CUST_{idx:04d}"
        acc_id = f"ACC_{idx:04d}"
        typology = typology_assignments[idx - 1]

        full_name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        residency = str(rng.choice(LOW_RISK_COUNTRIES))

        if typology == "Legitimate_HighValue":
            segment = str(rng.choice(["SME", "HNWI", "Freelancer"], p=[0.45, 0.35, 0.20]))
            monthly_income = float(np.round(rng.uniform(12000, 32000), 2))
            is_pep = int(rng.random() < 0.10)
            kyc_risk = "Medium"
        elif typology in ("High_Risk_Corridor", "Hybrid_MultiSignal"):
            segment = str(rng.choice(["Retail", "Freelancer", "SME"], p=[0.4, 0.3, 0.3]))
            monthly_income = float(np.round(rng.uniform(2200, 6500), 2))
            is_pep = int(rng.random() < 0.65)
            kyc_risk = str(rng.choice(["Medium", "High"], p=[0.5, 0.5]))
        else:
            segment = str(rng.choice(["Retail", "Freelancer", "SME"], p=[0.70, 0.18, 0.12]))
            if segment == "Retail":
                monthly_income = float(np.round(rng.uniform(1800, 4800), 2))
            elif segment == "Freelancer":
                monthly_income = float(np.round(rng.uniform(3500, 8500), 2))
            else:
                monthly_income = float(np.round(rng.uniform(6000, 14000), 2))
            is_pep = int(rng.random() < 0.02)
            kyc_risk = "Low" if rng.random() < 0.85 else "Medium"

        days_since_open = int(rng.integers(120, 1800))
        opened_dt = (end_date - timedelta(days=days_since_open)).strftime("%Y-%m-%d")

        acc_type = "Business" if segment == "SME" else "Checking"

        customers_rows.append(
            (cust_id, full_name, residency, segment, monthly_income, is_pep, kyc_risk, opened_dt)
        )
        accounts_rows.append((acc_id, cust_id, acc_type, "EUR", opened_dt))
        is_true_aml = 0 if typology in ("Normal", "Legitimate_HighValue") else 1
        labels_rows.append((cust_id, is_true_aml, typology))

    customers_df = pd.DataFrame(
        customers_rows,
        columns=[
            "customer_id",
            "full_name",
            "residency_country",
            "customer_segment",
            "declared_monthly_income_eur",
            "is_pep",
            "kyc_risk_rating",
            "onboarding_date",
        ],
    )
    accounts_df = pd.DataFrame(
        accounts_rows,
        columns=["account_id", "customer_id", "account_type", "currency", "opened_date"],
    )
    labels_df = pd.DataFrame(
        labels_rows,
        columns=["customer_id", "is_true_aml", "planted_typology"],
    )
    return customers_df, accounts_df, labels_df


def _rand_ts(rng: np.random.Generator, start: datetime, end: datetime) -> datetime:
    """Return a random datetime between start and end."""
    delta_sec = int((end - start).total_seconds())
    return start + timedelta(seconds=int(rng.integers(0, max(delta_sec, 1))))


def _generate_baseline_transactions(
    rng: np.random.Generator,
    cust_row: pd.Series,
    acc_id: str,
    typology: str,
    start_date: datetime,
    end_date: datetime,
) -> List[Dict]:
    """Generate realistic 90-day baseline activity for a single account."""
    txs: List[Dict] = []
    income = float(cust_row["declared_monthly_income_eur"])
    residency = str(cust_row["residency_country"])

    # Monthly salary / revenue credits (3 months)
    for month_offset in range(3):
        pay_dt = start_date + timedelta(days=month_offset * 30 + int(rng.integers(1, 5)))
        pay_dt = pay_dt.replace(hour=int(rng.integers(8, 16)), minute=int(rng.integers(0, 59)))
        if pay_dt <= end_date:
            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": pay_dt,
                    "direction": "IN",
                    "amount_eur": round(income * float(rng.uniform(0.92, 1.08)), 2),
                    "channel": "SEPA_TRANSFER",
                    "counterparty_country": residency,
                    "counterparty_id": f"EMP_{cust_row['customer_id'][-4:]}",
                    "description": "Monthly salary / invoice settlement",
                }
            )

    # Routine everyday outflows (groceries, rent, utilities, retail cards)
    n_routine = int(rng.integers(22, 42))
    for _ in range(n_routine):
        dt = _rand_ts(rng, start_date, end_date)
        channel = str(
            rng.choice(
                ["CARD_PAYMENT", "SEPA_TRANSFER", "ATM_WITHDRAWAL"],
                p=[0.65, 0.25, 0.10],
            )
        )
        if channel == "CARD_PAYMENT":
            amt = round(float(rng.lognormal(mean=3.8, sigma=0.75)), 2)
            amt = min(amt, max(income * 0.25, 450.0))
            cp_country = residency if rng.random() < 0.90 else str(rng.choice(LOW_RISK_COUNTRIES))
            desc = "POS / Online merchant purchase"
        elif channel == "ATM_WITHDRAWAL":
            amt = float(rng.choice([50.0, 100.0, 150.0, 200.0, 300.0]))
            cp_country = residency
            desc = "ATM cash withdrawal"
        else:
            amt = round(float(rng.uniform(80.0, min(income * 0.42, 2400.0))), 2)
            cp_country = residency if rng.random() < 0.85 else str(rng.choice(LOW_RISK_COUNTRIES))
            desc = "Rent / utility / domestic bill"

        txs.append(
            {
                "account_id": acc_id,
                "tx_timestamp": dt,
                "direction": "OUT",
                "amount_eur": amt,
                "channel": channel,
                "counterparty_country": cp_country,
                "counterparty_id": f"MERCH_{int(rng.integers(100, 999))}",
                "description": desc,
            }
        )

    # Legitimate high-value decoys (designed to trigger naive >8.5k rules!)
    if typology == "Legitimate_HighValue":
        # One-off legitimate high-value SEPA invoice or property/vehicle payment
        event_dt = _rand_ts(rng, start_date + timedelta(days=15), end_date - timedelta(days=5))
        txs.append(
            {
                "account_id": acc_id,
                "tx_timestamp": event_dt,
                "direction": "IN",
                "amount_eur": round(float(rng.uniform(9200.0, 16500.0)), 2),
                "channel": "SEPA_TRANSFER",
                "counterparty_country": str(rng.choice(LOW_RISK_COUNTRIES)),
                "counterparty_id": f"B2B_CLIENT_{int(rng.integers(10, 99))}",
                "description": "Legitimate B2B consulting / asset sale",
            }
        )
        # Paid out 5-12 days later (NOT rapid pass-through!) to a low-risk partner
        out_dt = event_dt + timedelta(days=int(rng.integers(5, 12)))
        if out_dt <= end_date:
            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": out_dt,
                    "direction": "OUT",
                    "amount_eur": round(float(rng.uniform(8600.0, 12500.0)), 2),
                    "channel": "SEPA_TRANSFER",
                    "counterparty_country": str(rng.choice(LOW_RISK_COUNTRIES)),
                    "counterparty_id": f"VENDOR_{int(rng.integers(10, 99))}",
                    "description": "Scheduled supplier / tax payment",
                }
            )
        # ~12% of legitimate SMEs/HNWIs also have legitimate trade/remittance ties
        # to a monitored jurisdiction, creating realistic MEDIUM-priority false positives
        if int(cust_row["customer_id"][-4:]) % 8 == 0:
            for j in range(2):
                hr_dt = _rand_ts(rng, start_date + timedelta(days=20), end_date - timedelta(days=3))
                txs.append(
                    {
                        "account_id": acc_id,
                        "tx_timestamp": hr_dt,
                        "direction": "OUT",
                        "amount_eur": round(float(rng.uniform(4300.0, 6200.0)), 2),
                        "channel": "WIRE_SWIFT",
                        "counterparty_country": "PA" if j == 0 else "NG",
                        "counterparty_id": f"LEGIT_IMPORT_{int(rng.integers(10, 99))}",
                        "description": "Documented import / supplier invoice",
                    }
                )

    return txs


def _inject_typology_transactions(
    rng: np.random.Generator,
    cust_row: pd.Series,
    acc_id: str,
    typology: str,
    start_date: datetime,
    end_date: datetime,
) -> List[Dict]:
    """Inject realistic AML patterns for flagged customer archetypes."""
    txs: List[Dict] = []
    residency = str(cust_row["residency_country"])
    income = float(cust_row["declared_monthly_income_eur"])

    # Recent window (last 21 days) makes velocity comparisons crystal clear
    recent_start = end_date - timedelta(days=21)

    if typology in ("Structuring", "Hybrid_MultiSignal"):
        # 4 to 6 deposits just under the 10,000 EUR reporting limit within ~36 hours
        burst_start = _rand_ts(rng, recent_start, end_date - timedelta(days=3))
        n_splits = int(rng.integers(4, 7))
        for i in range(n_splits):
            dt = burst_start + timedelta(hours=int(i * rng.uniform(3, 8)), minutes=int(rng.integers(0, 50)))
            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": dt,
                    "direction": "IN",
                    "amount_eur": round(float(rng.uniform(8600.0, 9890.0)), 2),
                    "channel": str(rng.choice(["CASH_DEPOSIT", "SEPA_TRANSFER"], p=[0.75, 0.25])),
                    "counterparty_country": residency,
                    "counterparty_id": f"CASH_AGENT_{int(rng.integers(1, 25))}",
                    "description": "Branch cash / split deposit",
                }
            )

    if typology in ("Money_Mule", "Hybrid_MultiSignal"):
        # 3 rapid pass-through cycles: inbound funds wired out in 20 to 160 minutes
        n_cycles = 3
        for c in range(n_cycles):
            in_dt = _rand_ts(rng, recent_start, end_date - timedelta(days=2))
            in_amt = round(float(rng.uniform(3800.0, 9200.0)), 2)
            out_dt = in_dt + timedelta(minutes=int(rng.integers(20, 160)))
            out_amt = round(in_amt * float(rng.uniform(0.92, 0.99)), 2)

            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": in_dt,
                    "direction": "IN",
                    "amount_eur": in_amt,
                    "channel": "SEPA_TRANSFER",
                    "counterparty_country": str(rng.choice(LOW_RISK_COUNTRIES)),
                    "counterparty_id": f"SENDER_EXT_{c}_{int(rng.integers(100, 999))}",
                    "description": "Incoming P2P / fast transfer",
                }
            )
            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": out_dt,
                    "direction": "OUT",
                    "amount_eur": out_amt,
                    "channel": "WIRE_SWIFT",
                    "counterparty_country": str(
                        rng.choice([c[0] for c in HIGH_RISK_COUNTRIES[:3]] + MEDIUM_RISK_COUNTRIES[:3])
                    ),
                    "counterparty_id": f"OFFSHORE_BEN_{int(rng.integers(100, 999))}",
                    "description": "Immediate outbound wire transfer",
                }
            )

    if typology in ("Velocity_Anomaly", "Hybrid_MultiSignal"):
        # Sudden burst in the final 7 days exceeding 5x normal weekly spend and 3.5x monthly income
        spike_start = end_date - timedelta(days=7)
        target_total = max(income * 4.2, 22000.0)
        n_burst = int(rng.integers(6, 10))
        per_tx = target_total / n_burst
        for i in range(n_burst):
            dt = _rand_ts(rng, spike_start, end_date - timedelta(hours=2))
            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": dt,
                    "direction": str(rng.choice(["IN", "OUT"], p=[0.45, 0.55])),
                    "amount_eur": round(per_tx * float(rng.uniform(0.85, 1.15)), 2),
                    "channel": str(rng.choice(["WIRE_SWIFT", "SEPA_TRANSFER"], p=[0.5, 0.5])),
                    "counterparty_country": str(rng.choice(MEDIUM_RISK_COUNTRIES)),
                    "counterparty_id": f"SHELL_CORP_{int(rng.integers(10, 99))}",
                    "description": "Unexplained trade / consultancy transfer",
                }
            )

    if typology in ("High_Risk_Corridor", "Hybrid_MultiSignal"):
        # Repeated cross-border wires to FATF Grey/Black list jurisdictions
        hr_codes = [c[0] for c in HIGH_RISK_COUNTRIES]
        n_hr = int(rng.integers(3, 6))
        for _ in range(n_hr):
            dt = _rand_ts(rng, start_date + timedelta(days=30), end_date - timedelta(hours=6))
            txs.append(
                {
                    "account_id": acc_id,
                    "tx_timestamp": dt,
                    "direction": "OUT",
                    "amount_eur": round(float(rng.uniform(4200.0, 9600.0)), 2),
                    "channel": "WIRE_SWIFT",
                    "counterparty_country": str(rng.choice(hr_codes)),
                    "counterparty_id": f"HR_ENTITY_{int(rng.integers(100, 999))}",
                    "description": "Cross-border remittance to high-risk jurisdiction",
                }
            )

    return txs


def generate_aml_database(
    db_path: Path | str = DEFAULT_DB_PATH,
    seed: int = 42,
    n_customers: int = 300,
) -> Path:
    """Create and populate the SQLite AML database, returning its path."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    rng = np.random.default_rng(seed)
    end_date = datetime(2026, 11, 30, 23, 59, 59)
    start_date = end_date - timedelta(days=90)

    jurisdictions_df = _build_jurisdictions_df()
    customers_df, accounts_df, labels_df = _generate_customers_and_accounts(
        rng=rng, n_customers=n_customers, end_date=end_date
    )

    label_map = dict(zip(labels_df["customer_id"], labels_df["planted_typology"]))
    acc_map = dict(zip(accounts_df["customer_id"], accounts_df["account_id"]))

    all_txs: List[Dict] = []
    for _, cust_row in customers_df.iterrows():
        cid = str(cust_row["customer_id"])
        acc_id = acc_map[cid]
        typology = label_map[cid]

        all_txs.extend(
            _generate_baseline_transactions(rng, cust_row, acc_id, typology, start_date, end_date)
        )
        if typology not in ("Normal", "Legitimate_HighValue"):
            all_txs.extend(
                _inject_typology_transactions(rng, cust_row, acc_id, typology, start_date, end_date)
            )

    tx_df = pd.DataFrame(all_txs)
    tx_df = tx_df.sort_values("tx_timestamp").reset_index(drop=True)
    tx_df["tx_timestamp"] = tx_df["tx_timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
    tx_df.insert(0, "tx_id", [f"TX_{i:06d}" for i in range(1, len(tx_df) + 1)])

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(
            """
            CREATE TABLE high_risk_jurisdictions (
                country_code TEXT PRIMARY KEY,
                country_name TEXT NOT NULL,
                risk_tier TEXT NOT NULL,
                fatf_list TEXT NOT NULL,
                risk_weight INTEGER NOT NULL
            );

            CREATE TABLE customers (
                customer_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                residency_country TEXT NOT NULL,
                customer_segment TEXT NOT NULL,
                declared_monthly_income_eur REAL NOT NULL,
                is_pep INTEGER NOT NULL,
                kyc_risk_rating TEXT NOT NULL,
                onboarding_date TEXT NOT NULL
            );

            CREATE TABLE accounts (
                account_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                account_type TEXT NOT NULL,
                currency TEXT NOT NULL,
                opened_date TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
            );

            CREATE TABLE transactions (
                tx_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                tx_timestamp TEXT NOT NULL,
                direction TEXT NOT NULL,
                amount_eur REAL NOT NULL,
                channel TEXT NOT NULL,
                counterparty_country TEXT NOT NULL,
                counterparty_id TEXT NOT NULL,
                description TEXT NOT NULL,
                FOREIGN KEY (account_id) REFERENCES accounts(account_id)
            );

            CREATE TABLE audit_simulation_labels (
                customer_id TEXT PRIMARY KEY,
                is_true_aml INTEGER NOT NULL,
                planted_typology TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
            );

            CREATE INDEX idx_tx_account_time ON transactions(account_id, tx_timestamp);
            CREATE INDEX idx_tx_country ON transactions(counterparty_country);
            """
        )

        jurisdictions_df.to_sql("high_risk_jurisdictions", conn, if_exists="append", index=False)
        customers_df.to_sql("customers", conn, if_exists="append", index=False)
        accounts_df.to_sql("accounts", conn, if_exists="append", index=False)
        tx_df.to_sql("transactions", conn, if_exists="append", index=False)
        labels_df.to_sql("audit_simulation_labels", conn, if_exists="append", index=False)

    return db_path


if __name__ == "__main__":
    output_path = generate_aml_database()
    with sqlite3.connect(output_path) as conn:
        tx_count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        cust_count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    print(f"Generated AML SQLite database at {output_path} ({cust_count} customers, {tx_count} transactions).")
