-- ============================================================================
-- 05_rule_high_risk_corridor.sql
-- Typology: High-Risk Jurisdiction & PEP Exposure
-- Logic:
--   1. Join transactions with FATF-aligned `high_risk_jurisdictions` reference
--      table and customer KYC `is_pep` flag.
--   2. Measure total volume and count of transfers to High/Critical risk
--      jurisdictions (risk_weight >= 25).
--   3. Flag customers with >= 2 high-risk cross-border transfers totaling
--      >= 8,000 EUR, OR any high-risk transfer combined with PEP status.
-- ============================================================================

SELECT
    c.customer_id,
    a.account_id,
    c.is_pep,
    COUNT(*) AS high_risk_tx_count,
    ROUND(SUM(t.amount_eur), 2) AS high_risk_volume_eur,
    MAX(hr.risk_weight) AS max_jurisdiction_weight,
    GROUP_CONCAT(DISTINCT hr.country_name) AS high_risk_countries,
    1 AS flag_high_risk_corridor
FROM transactions t
JOIN accounts a ON t.account_id = a.account_id
JOIN customers c ON a.customer_id = c.customer_id
JOIN high_risk_jurisdictions hr ON t.counterparty_country = hr.country_code
WHERE hr.risk_weight >= 25
GROUP BY c.customer_id, a.account_id, c.is_pep
HAVING (COUNT(*) >= 2 AND SUM(t.amount_eur) >= 8000.00)
    OR (c.is_pep = 1 AND SUM(t.amount_eur) >= 4000.00)
ORDER BY high_risk_volume_eur DESC;
