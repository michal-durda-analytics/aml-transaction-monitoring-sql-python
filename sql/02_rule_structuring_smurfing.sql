-- ============================================================================
-- 02_rule_structuring_smurfing.sql
-- Typology: Structuring / Smurfing (split deposits just below 10,000 EUR)
-- Logic:
--   1. Filter inbound transactions in the suspicious "just-below-threshold" band
--      (8,000 EUR to 9,999.99 EUR).
--   2. Use a SQLite rolling 48-hour window (RANGE BETWEEN 2.0 PRECEDING ...)
--      ordered by julianday(tx_timestamp) per account.
--   3. Flag accounts with >= 3 near-threshold deposits totaling >= 18,000 EUR
--      within any 48-hour window.
-- ============================================================================

WITH near_threshold_deposits AS (
    SELECT
        t.account_id,
        a.customer_id,
        t.tx_id,
        t.tx_timestamp,
        julianday(t.tx_timestamp) AS tx_jday,
        t.amount_eur,
        t.channel
    FROM transactions t
    JOIN accounts a ON t.account_id = a.account_id
    WHERE t.direction = 'IN'
      AND t.amount_eur BETWEEN 8000.00 AND 9999.99
),
rolling_48h_windows AS (
    SELECT
        account_id,
        customer_id,
        tx_timestamp,
        amount_eur,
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
    account_id,
    MAX(deposits_48h) AS max_near_threshold_deposits_48h,
    ROUND(MAX(volume_48h_eur), 2) AS max_48h_structuring_volume_eur,
    1 AS flag_structuring
FROM rolling_48h_windows
GROUP BY customer_id, account_id
HAVING MAX(deposits_48h) >= 3
   AND MAX(volume_48h_eur) >= 18000.00
ORDER BY max_48h_structuring_volume_eur DESC;
