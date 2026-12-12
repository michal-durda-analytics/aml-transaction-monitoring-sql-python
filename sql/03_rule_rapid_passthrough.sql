-- ============================================================================
-- 03_rule_rapid_passthrough.sql
-- Typology: Money Mule / Rapid Pass-Through (Layering)
-- Logic:
--   1. Focus on significant transfers (>= 1,000 EUR) so routine card coffee
--      purchases do not mask layering behavior.
--   2. Pair inbound transfers with subsequent outbound transfers on the same
--      account occurring within 4 hours where 85% to 105% of the inbound
--      amount exits immediately.
--   3. Flag accounts exhibiting >= 2 rapid pass-through cycles.
-- ============================================================================

WITH significant_flows AS (
    SELECT
        t.tx_id,
        t.account_id,
        a.customer_id,
        t.tx_timestamp,
        julianday(t.tx_timestamp) AS tx_jday,
        t.direction,
        t.amount_eur,
        t.channel,
        t.counterparty_country
    FROM transactions t
    JOIN accounts a ON t.account_id = a.account_id
    WHERE t.amount_eur >= 1000.00
      AND t.channel IN ('SEPA_TRANSFER', 'WIRE_SWIFT', 'CASH_DEPOSIT')
),
matched_cycles AS (
    SELECT
        in_tx.customer_id,
        in_tx.account_id,
        in_tx.tx_id AS inbound_tx_id,
        out_tx.tx_id AS outbound_tx_id,
        in_tx.amount_eur AS inbound_eur,
        out_tx.amount_eur AS outbound_eur,
        ROUND((out_tx.tx_jday - in_tx.tx_jday) * 24.0, 2) AS hours_to_exit,
        ROUND(out_tx.amount_eur / in_tx.amount_eur, 3) AS exit_ratio
    FROM significant_flows in_tx
    JOIN significant_flows out_tx
      ON in_tx.account_id = out_tx.account_id
     AND in_tx.direction = 'IN'
     AND out_tx.direction = 'OUT'
     AND out_tx.tx_jday > in_tx.tx_jday
     AND (out_tx.tx_jday - in_tx.tx_jday) * 24.0 <= 4.0
     AND out_tx.amount_eur BETWEEN in_tx.amount_eur * 0.85 AND in_tx.amount_eur * 1.05
)
SELECT
    customer_id,
    account_id,
    COUNT(DISTINCT inbound_tx_id) AS rapid_passthrough_cycles,
    ROUND(AVG(hours_to_exit), 2) AS avg_hours_to_exit,
    ROUND(SUM(outbound_eur), 2) AS total_passthrough_eur,
    1 AS flag_rapid_passthrough
FROM matched_cycles
GROUP BY customer_id, account_id
HAVING COUNT(DISTINCT inbound_tx_id) >= 2
ORDER BY total_passthrough_eur DESC;
