-- ============================================================================
-- 06_aml_risk_scoring_mart.sql
-- Purpose: Consolidate all 4 SQL typology rules into a unified AML Alert Triage
--          table (`aml_risk_mart`) with composite Risk Score & Priority Tier.
--
-- Scoring Weights (0 - 100+):
--   - Structuring / Smurfing:        +35 pts
--   - Rapid Pass-Through (Mule):     +35 pts
--   - Behavioral Velocity Anomaly:   +30 pts
--   - High-Risk FATF Corridor:       +25 pts
--   - Politically Exposed Person:    +15 pts
--   - High KYC Risk Rating:          +10 pts
--
-- Alert Threshold: risk_score >= 30 triggers an AML alert for analyst review.
-- (Single-rule hits = MEDIUM/HIGH; multi-signal hits = CRITICAL priority.)
-- ============================================================================

WITH tx_summary AS (
    SELECT
        a.customer_id,
        a.account_id,
        COUNT(*) AS total_tx_count,
        ROUND(SUM(t.amount_eur), 2) AS total_volume_eur,
        ROUND(MAX(t.amount_eur), 2) AS max_single_tx_eur,
        SUM(CASE WHEN t.amount_eur >= 8500.0 THEN 1 ELSE 0 END) AS naive_large_tx_count
    FROM transactions t
    JOIN accounts a ON t.account_id = a.account_id
    GROUP BY a.customer_id, a.account_id
),
rule_structuring AS (
    WITH near_threshold_deposits AS (
        SELECT
            t.account_id,
            a.customer_id,
            julianday(t.tx_timestamp) AS tx_jday,
            t.amount_eur
        FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id
        WHERE t.direction = 'IN'
          AND t.amount_eur BETWEEN 8000.00 AND 9999.99
    ),
    rolling_48h AS (
        SELECT
            customer_id,
            COUNT(*) OVER (
                PARTITION BY account_id
                ORDER BY tx_jday
                RANGE BETWEEN 2.0 PRECEDING AND CURRENT ROW
            ) AS deposits_48h,
            SUM(amount_eur) OVER (
                PARTITION BY account_id
                ORDER BY tx_jday
                RANGE BETWEEN 2.0 PRECEDING AND CURRENT ROW
            ) AS volume_48h_eur
        FROM near_threshold_deposits
    )
    SELECT
        customer_id,
        1 AS flag_structuring,
        ROUND(MAX(volume_48h_eur), 2) AS structuring_48h_eur
    FROM rolling_48h
    GROUP BY customer_id
    HAVING MAX(deposits_48h) >= 3 AND MAX(volume_48h_eur) >= 18000.00
),
rule_passthrough AS (
    WITH sig AS (
        SELECT
            t.tx_id,
            t.account_id,
            a.customer_id,
            julianday(t.tx_timestamp) AS tx_jday,
            t.direction,
            t.amount_eur
        FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id
        WHERE t.amount_eur >= 1000.00
          AND t.channel IN ('SEPA_TRANSFER', 'WIRE_SWIFT', 'CASH_DEPOSIT')
    ),
    cycles AS (
        SELECT
            in_tx.customer_id,
            in_tx.tx_id AS inbound_tx_id,
            out_tx.amount_eur AS outbound_eur
        FROM sig in_tx
        JOIN sig out_tx
          ON in_tx.account_id = out_tx.account_id
         AND in_tx.direction = 'IN'
         AND out_tx.direction = 'OUT'
         AND out_tx.tx_jday > in_tx.tx_jday
         AND (out_tx.tx_jday - in_tx.tx_jday) * 24.0 <= 4.0
         AND out_tx.amount_eur BETWEEN in_tx.amount_eur * 0.85 AND in_tx.amount_eur * 1.05
    )
    SELECT
        customer_id,
        1 AS flag_rapid_passthrough,
        COUNT(DISTINCT inbound_tx_id) AS passthrough_cycles
    FROM cycles
    GROUP BY customer_id
    HAVING COUNT(DISTINCT inbound_tx_id) >= 2
),
rule_velocity AS (
    WITH rc AS (
        SELECT MAX(julianday(tx_timestamp)) AS max_jday FROM transactions
    ),
    cw AS (
        SELECT
            c.customer_id,
            c.declared_monthly_income_eur,
            SUM(CASE WHEN (rc.max_jday - julianday(t.tx_timestamp)) <= 7.0 THEN t.amount_eur ELSE 0.0 END) AS recent_7d,
            SUM(CASE WHEN (rc.max_jday - julianday(t.tx_timestamp)) > 7.0 THEN t.amount_eur ELSE 0.0 END) AS prior_vol
        FROM customers c
        JOIN accounts a ON c.customer_id = a.customer_id
        JOIN transactions t ON a.account_id = t.account_id
        CROSS JOIN rc
        GROUP BY c.customer_id, c.declared_monthly_income_eur
    )
    SELECT
        customer_id,
        1 AS flag_velocity_anomaly,
        ROUND(recent_7d / NULLIF(prior_vol / 11.86, 0), 2) AS velocity_ratio
    FROM cw
    WHERE (recent_7d / NULLIF(prior_vol / 11.86, 0)) >= 4.0
      AND (recent_7d / NULLIF(declared_monthly_income_eur, 0)) >= 2.5
      AND recent_7d >= 10000.00
),
rule_high_risk AS (
    SELECT
        c.customer_id,
        1 AS flag_high_risk_corridor,
        ROUND(SUM(t.amount_eur), 2) AS high_risk_volume_eur,
        GROUP_CONCAT(DISTINCT hr.country_name) AS high_risk_countries
    FROM transactions t
    JOIN accounts a ON t.account_id = a.account_id
    JOIN customers c ON a.customer_id = c.customer_id
    JOIN high_risk_jurisdictions hr ON t.counterparty_country = hr.country_code
    WHERE hr.risk_weight >= 25
    GROUP BY c.customer_id, c.is_pep
    HAVING (COUNT(*) >= 2 AND SUM(t.amount_eur) >= 8000.00)
        OR (c.is_pep = 1 AND SUM(t.amount_eur) >= 4000.00)
),
scored AS (
    SELECT
        c.customer_id,
        ts.account_id,
        c.full_name,
        c.residency_country,
        c.customer_segment,
        c.declared_monthly_income_eur,
        c.is_pep,
        c.kyc_risk_rating,
        ts.total_tx_count,
        ts.total_volume_eur,
        ts.max_single_tx_eur,
        ts.naive_large_tx_count,
        COALESCE(rs.flag_structuring, 0) AS flag_structuring,
        COALESCE(rs.structuring_48h_eur, 0.0) AS structuring_48h_eur,
        COALESCE(rp.flag_rapid_passthrough, 0) AS flag_rapid_passthrough,
        COALESCE(rp.passthrough_cycles, 0) AS passthrough_cycles,
        COALESCE(rv.flag_velocity_anomaly, 0) AS flag_velocity_anomaly,
        COALESCE(rv.velocity_ratio, 0.0) AS velocity_ratio,
        COALESCE(rh.flag_high_risk_corridor, 0) AS flag_high_risk_corridor,
        COALESCE(rh.high_risk_volume_eur, 0.0) AS high_risk_volume_eur,
        COALESCE(rh.high_risk_countries, '') AS high_risk_countries,
        (
            COALESCE(rs.flag_structuring, 0) * 35
            + COALESCE(rp.flag_rapid_passthrough, 0) * 35
            + COALESCE(rv.flag_velocity_anomaly, 0) * 30
            + COALESCE(rh.flag_high_risk_corridor, 0) * 25
            + c.is_pep * 15
            + CASE WHEN c.kyc_risk_rating = 'High' THEN 10 ELSE 0 END
        ) AS risk_score,
        (
            COALESCE(rs.flag_structuring, 0)
            + COALESCE(rp.flag_rapid_passthrough, 0)
            + COALESCE(rv.flag_velocity_anomaly, 0)
            + COALESCE(rh.flag_high_risk_corridor, 0)
        ) AS active_typology_count
    FROM customers c
    JOIN tx_summary ts ON c.customer_id = ts.customer_id
    LEFT JOIN rule_structuring rs ON c.customer_id = rs.customer_id
    LEFT JOIN rule_passthrough rp ON c.customer_id = rp.customer_id
    LEFT JOIN rule_velocity rv ON c.customer_id = rv.customer_id
    LEFT JOIN rule_high_risk rh ON c.customer_id = rh.customer_id
)
SELECT
    *,
    CASE
        WHEN risk_score >= 70 OR active_typology_count >= 2 THEN 'CRITICAL'
        WHEN risk_score >= 35 THEN 'HIGH'
        WHEN risk_score >= 25 THEN 'MEDIUM'
        ELSE 'LOW'
    END AS alert_priority,
    CASE WHEN risk_score >= 25 AND active_typology_count >= 1 THEN 1 ELSE 0 END AS is_aml_alert
FROM scored
ORDER BY risk_score DESC, total_volume_eur DESC;
