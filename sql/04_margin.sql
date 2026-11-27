-- 04_margin.sql - gross margin on energy = invoiced energy revenue - wholesale energy cost.
-- Published marts keep only groups of at least 5 customers.
CREATE OR REPLACE TABLE fct_customer_month AS
SELECT f.month, s.customer_id, c.segment, c.offer, c.zone,
       sum(f.kwh) AS kwh, sum(f.kwh_metered) AS kwh_metered, sum(f.cost_eur) AS cost_eur,
       sum(f.n_reads) AS n_reads, sum(f.n_estimated) AS n_estimated, sum(f.n_suspect_zero) AS n_suspect_zero
FROM fct_sp_month f
JOIN supply_points s ON s.sp_id = f.sp_id
JOIN customers c ON c.customer_id = s.customer_id
GROUP BY ALL;

CREATE OR REPLACE TABLE fct_margin AS
SELECT m.*, i.kwh_billed, i.energy_eur AS revenue_eur, i.energy_eur - m.cost_eur AS margin_eur, i.final_invoice_flag
FROM fct_customer_month m
JOIN invoices i ON i.customer_id = m.customer_id AND i.month = m.month;

-- reconciliation: billed kWh (billing system) vs metered kWh (meter feed), by customer-month
CREATE OR REPLACE TABLE recon_billed_vs_metered AS
SELECT month, segment, count(*) AS customer_months,
       count(*) FILTER (WHERE abs(kwh_metered - kwh_billed) > 0.05 * kwh_billed) AS gap_over_5pct,
       count(*) FILTER (WHERE abs(kwh - kwh_billed) > 0.05 * kwh_billed) AS gap_over_5pct_after_imputation,
       sum(kwh_billed) AS kwh_billed, sum(kwh_metered) AS kwh_metered, sum(kwh) AS kwh_trusted
FROM fct_margin GROUP BY ALL ORDER BY month, segment;

CREATE OR REPLACE TABLE mart_margin_segment_month AS
SELECT month, segment, count(DISTINCT customer_id) AS n_customers, sum(kwh) AS kwh, sum(revenue_eur) AS revenue_eur,
       sum(cost_eur) AS cost_eur, sum(margin_eur) AS margin_eur, sum(margin_eur) / sum(kwh) AS margin_per_kwh,
       sum(margin_eur) / sum(kwh) - lag(sum(margin_eur) / sum(kwh)) OVER (PARTITION BY segment ORDER BY month) AS margin_per_kwh_mom,
       sum(kwh) / lag(sum(kwh)) OVER (PARTITION BY segment ORDER BY month) - 1 AS kwh_mom
FROM fct_margin GROUP BY month, segment HAVING count(DISTINCT customer_id) >= 5 ORDER BY segment, month;

CREATE OR REPLACE TABLE mart_margin_detail AS
SELECT month, segment, offer, zone, count(DISTINCT customer_id) AS n_customers, sum(kwh) AS kwh,
       sum(revenue_eur) AS revenue_eur, sum(cost_eur) AS cost_eur, sum(margin_eur) AS margin_eur
FROM fct_margin GROUP BY ALL HAVING count(DISTINCT customer_id) >= 5 ORDER BY ALL;

-- Simpson check: margin per kWh by year, per segment and in total, with each segment's share of kWh
CREATE OR REPLACE TABLE mart_simpson AS
WITH y AS (
    SELECT left(month, 4) AS year, segment, count(DISTINCT customer_id) AS n_customers, sum(kwh) AS kwh, sum(margin_eur) AS margin_eur
    FROM fct_margin GROUP BY ALL
    UNION ALL
    SELECT left(month, 4), 'Total', count(DISTINCT customer_id), sum(kwh), sum(margin_eur) FROM fct_margin GROUP BY 1)
SELECT year, segment, n_customers, kwh, margin_eur, margin_eur / kwh AS margin_per_kwh,
       kwh / sum(kwh) FILTER (WHERE segment <> 'Total') OVER (PARTITION BY year) AS kwh_share
FROM y ORDER BY segment, year;

-- SME Fixed price increase (1 Mar 2026): price, cost and margin per kWh, SME Fixed vs other SME offers.
-- Monthly margin moves with the wholesale price; the increase shows in revenue per kWh.
CREATE OR REPLACE TABLE mart_sme_offer_month AS
SELECT month, CASE WHEN offer = 'Fixed' THEN 'SME Fixed' ELSE 'SME other offers' END AS grp,
       count(DISTINCT customer_id) AS n_customers, sum(kwh) AS kwh, sum(revenue_eur) / sum(kwh) AS revenue_per_kwh,
       sum(cost_eur) / sum(kwh) AS cost_per_kwh, sum(margin_eur) / sum(kwh) AS margin_per_kwh
FROM fct_margin WHERE segment = 'SME' GROUP BY ALL HAVING count(DISTINCT customer_id) >= 5 ORDER BY ALL;
