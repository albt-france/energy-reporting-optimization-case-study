# Data issues log

Format of the earlier data-quality case study: one row per issue, with the rule that found it, its severity, the
decision taken and the status. Company data is SIMULATED (EER, fictional); market data is PUBLIC DATA.
Opened on 2026-11-27; owner names are roles, not people.

| issue_id | rule_id | table | dimension | severity | description | decision | status | owner | source_label |
|---|---|---|---|---|---|---|---|---|---|
| I001 | Q06 / T06 | readings x dim_time | validity | high | Local timestamps 2025-10-26 02:00 and 2026-10-25 02:00 map to two UTC hours; the legacy join on local time counts them twice (+1,076 and +1,146 kWh) | Join on `ts_utc` everywhere; local time for display only | Fixed in trusted layer | Data team | SIMULATED |
| I002 | Q07 / T07 | market_prices | consistency | critical | From 2025-10-01 OMIE publishes 96 quarter-hour prices a day; legacy SUM per hour multiplies cost by 4 | Hourly price = AVG of the periods of the UTC hour | Fixed in trusted layer | Data team | PUBLIC DATA |
| I003 | Q03 / T08 | readings | completeness | high | 85 points (Zone E, 60 SME) send 0 kWh from 2026-02-09 to 2026-02-20 with quality code R (not estimated) | Flag `suspect_zero`; impute from the point's profile (same month, hour, day type); raise with the meter operator | Mitigated; root cause with meter operator | Data team + metering | SIMULATED |
| I004 | pipeline | meter export 2026-05 | uniqueness | medium | 7,200 rows re-sent for 2026-05-14 (300 points), exact duplicates | Drop exact duplicates in the pipeline; fail if a key repeats with a different value | Fixed in pipeline | Data team | SIMULATED |
| I005 | Q02 | readings | completeness | low | 462 missing hours (40 points, 6-hour gaps in Apr 2025 and Jul 2026) | Report; not filled (0.001% of hours) | Accepted - flagged | Data team | SIMULATED |
| I006 | Q04 | readings | accuracy | low | 0.60% of hours are estimated (code E) | Report the share as a KPI by month and zone | Accepted - monitored | Data team | SIMULATED |
| I007 | Q08 | market_prices | completeness | low | 4 DST days with 23/25 or 92/100 periods | Expected; tested so that any change is seen | Accepted | Data team | PUBLIC DATA |
| I008 | fetch | OMIE files | completeness | low | OMIE returned 404 for 2025-10-30 and 2025-11-27 | Use the REE real-time spot price for these 2 days (same market, same 15-minute step); source column says so | Accepted - flagged | Data team | PUBLIC DATA |
| I009 | fetch | REE demand | availability | low | REData does not serve national demand at hourly grain (HTTP 400) | Season from daily demand; standard hour-of-day profiles | Accepted - documented | Data team | PUBLIC DATA |
| I010 | model review | invoices | leakage | high | `final_invoice_flag` is written at termination; a churn model using it scores AUC 1.00 | Excluded from features; as-of features only | Fixed | Analytics | SIMULATED |
| I011 | recon | invoices vs readings | consistency | medium | 64 customer-months in Feb 2026 differ from billed kWh by more than 5% (the silent meters) | Monthly billed-vs-metered reconciliation; 0 after imputation | Control in place | Data team + billing | SIMULATED |
