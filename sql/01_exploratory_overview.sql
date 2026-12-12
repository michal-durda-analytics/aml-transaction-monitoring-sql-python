-- ============================================================================
-- 01_exploratory_overview.sql
-- Purpose: Baseline portfolio statistics across channels, directions, and KYC.
-- ============================================================================

SELECT
    t.channel,
    t.direction,
    COUNT(*) AS tx_count,
    ROUND(SUM(t.amount_eur), 2) AS total_volume_eur,
    ROUND(AVG(t.amount_eur), 2) AS avg_tx_eur,
    ROUND(MAX(t.amount_eur), 2) AS max_tx_eur
FROM transactions t
GROUP BY t.channel, t.direction
ORDER BY total_volume_eur DESC;
