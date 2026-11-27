# Amazon QuickSight specification (not built)

This is a **specification**: the analysis was **not** built in QuickSight (no AWS account was used). It describes
how the rebuilt reporting would be set up in QuickSight with the same marts as the Power BI project and the HTML
dashboard, so that the three tools show the same numbers.

## 1. Datasets (SPICE)

Source: the marts exported by `src/run_sql.py` (CSV in `output/`, or the same tables in S3 / Athena in production).
All in **SPICE** (import), refreshed daily after the pipeline; the marts are small (aggregates, groups of 5+ customers).

### `eer_margin_detail` (from `mart_margin_detail`)
| Column | QuickSight type | Role |
|---|---|---|
| month | Date (format `yyyy-MM`, parsed from text) | Dimension |
| segment | String | Dimension |
| offer | String | Dimension |
| zone | String | Dimension |
| n_customers | Integer | Measure (Sum not allowed across months: use Max per month) |
| kwh | Decimal | Measure |
| revenue_eur | Decimal | Measure |
| cost_eur | Decimal | Measure |
| margin_eur | Decimal | Measure |

### `eer_churn` (from `mart_churn_month`)
| Column | Type | Role |
|---|---|---|
| month | Date | Dimension |
| segment, offer | String | Dimension |
| active | Integer | Measure |
| churned | Integer | Measure |

### `eer_quality` (from `quality_checks`) and `eer_market` (from `mart_market_month`, PUBLIC DATA)
Plain tables: `check_id, check_name, value, expected, status, detail` and
`month, omie_avg_eur_mwh, omie_min_eur_mwh, omie_max_eur_mwh, n_periods, step_min`.

Row-level security: none needed (no customer-level rows). Column-level: none.

## 2. Calculated fields (QuickSight syntax)

```
margin_per_kwh          = sum({margin_eur}) / sum({kwh})
revenue_per_kwh         = sum({revenue_eur}) / sum({kwh})
cost_per_kwh            = sum({cost_eur}) / sum({kwh})
churn_rate              = sum({churned}) / sum({active})
margin_per_kwh_mom      = periodOverPeriodDifference(margin_per_kwh, {month}, MONTH, 1)
kwh_mom_pct             = periodOverPeriodPercentDifference(sum({kwh}), {month}, MONTH, 1)
segment_kwh_share       = sum({kwh}) / sumOver(sum({kwh}), [{month}], PRE_AGG)
margin_flag             = ifelse(margin_per_kwh < 0, 'Negative margin', margin_per_kwh < 0.01, 'Thin margin', 'OK')
is_after_sme_increase   = ifelse({month} >= parseDate('2026-03-01', 'yyyy-MM-dd'), 'After 1 Mar 2026', 'Before')
status_order            = ifelse({status} = 'FAIL', 1, {status} = 'WARN', 2, 3)
```

Rules: ratios are always computed as a ratio of sums (never an average of a ratio column); `n_customers` is never
summed across months.

## 3. Sheets, visuals and filters

| Sheet | Visuals | Filters / controls |
|---|---|---|
| 1. Overview | KPI: MWh, `margin_per_kwh`, `churn_rate`, checks failing; line: `margin_per_kwh` by month and segment; bar: `kwh_mom_pct` | Month range (control), segment (multi-select) |
| 2. Margin | Line: `margin_per_kwh` total vs each segment (Simpson view); stacked bar: `segment_kwh_share`; table: offer x zone with conditional format on `margin_flag` | Segment, offer, zone |
| 3. Churn | Line: `churn_rate` by segment; bar: SME Fixed vs other SME offers by `is_after_sme_increase`; cohort table (still active after 3/6/9/12 months) | Segment, offer |
| 4. Data quality & market | Table of checks sorted by `status_order`; line: OMIE monthly average with a reference line on 1 Oct 2025 (15-minute market); text box with sources | none |

Each sheet carries a text box: "SIMULATED company data (EER, fictional) · market data PUBLIC DATA (OMIE, REE)".

## 4. Refresh and governance
- SPICE refresh: daily, after `run_all.py` (or the production pipeline) has written the marts; incremental refresh
  on `month` for the detail dataset.
- Alerts: threshold alert on `margin_per_kwh` < 0 and on checks failing > 0.
- The KPI definitions are those of `docs/kpi_dictionary.md`; any change goes there first.
