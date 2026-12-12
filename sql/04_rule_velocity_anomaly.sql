-- ============================================================================
-- 04_rule_velocity_anomaly.sql
-- Typology: Behavioral Velocity Anomaly (Sudden Volume Spike vs. Baseline)
-- Logic:
--   1. Determine the dataset reference date (MAX tx_timestamp).
--   2. Compare each customer's recent 7-day volume against:
--        a) Their prior historical weekly average (days 8 to 90)
--        b) Their declared monthly income from KYC
--   3. Flag customers whose 7-day volume exceeds 4.0x their historical weekly
--      baseline AND exceeds 2.5x their declared monthly income.
--      (Using income context avoids flagging wealthy SMEs/HNWIs unfairly.)
-- ============================================================================

WITH reference_clock AS (
    SELECT MAX(julianday(tx_timestamp)) AS max_jday
    FROM transactions
),
customer_windows AS (
    SELECT
        c.customer_id,
        a.account_id,
        c.declared_monthly_income_eur,
        SUM(
            CASE
                WHEN (rc.max_jday - julianday(t.tx_timestamp)) <= 7.0 THEN t.amount_eur
                ELSE 0.0
            END
        ) AS recent_7d_volume_eur,
        SUM(
            CASE
                WHEN (rc.max_jday - julianday(t.tx_timestamp)) > 7.0 THEN t.amount_eur
                ELSE 0.0
            END
        ) AS prior_history_volume_eur
    FROM customers c
    JOIN accounts a ON c.customer_id = a.customer_id
    JOIN transactions t ON a.account_id = t.account_id
    CROSS JOIN reference_clock rc
    GROUP BY c.customer_id, a.account_id, c.declared_monthly_income_eur
),
velocity_metrics AS (
    SELECT
        customer_id,
        account_id,
        declared_monthly_income_eur,
        ROUND(recent_7d_volume_eur, 2) AS recent_7d_volume_eur,
        -- Prior ~83 days is ~11.86 weeks
        ROUND(prior_history_volume_eur / 11.86, 2) AS baseline_weekly_eur,
        ROUND(
            recent_7d_volume_eur / NULLIF(prior_history_volume_eur / 11.86, 0),
            2
        ) AS velocity_ratio_vs_baseline,
        ROUND(
            recent_7d_volume_eur / NULLIF(declared_monthly_income_eur, 0),
            2
        ) AS recent_7d_to_income_ratio
    FROM customer_windows
)
SELECT
    customer_id,
    account_id,
    recent_7d_volume_eur,
    baseline_weekly_eur,
    velocity_ratio_vs_baseline,
    recent_7d_to_income_ratio,
    1 AS flag_velocity_anomaly
FROM velocity_metrics
WHERE velocity_ratio_vs_baseline >= 4.0
  AND recent_7d_to_income_ratio >= 2.5
  AND recent_7d_volume_eur >= 10000.00
ORDER BY velocity_ratio_vs_baseline DESC;
