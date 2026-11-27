# Decision memo: replace EER's legacy KPI report by the trusted layer

**To:** Head of finance and pricing, EER (fictional) · **From:** Data / business analyst · **Date:** 27 Nov 2026
**Data:** EER SIMULATED; Spanish market PUBLIC DATA (OMIE, REE, Eurostat)

## Decision requested
Stop publishing the legacy monthly KPI table and use the rebuilt marts from the November close. Approve the four P1
fixes and a check that blocks any refresh when the data fails.

## Why
- **The legacy report is wrong since October 2025.** OMIE moved to 15-minute prices on 1 Oct 2025 and the report
  sums the four prices of each hour. Energy cost is overstated by 2,910,309 EUR over 13 months: the report shows a
  loss of 2,453,918 EUR where the gross margin is +456,074 EUR.
- **It also miscounts time and misses bad data.** A join on local time counts the repeated hour of each 25-hour day
  twice, and 85 silent meters went unnoticed in February 2026.
- **The rebuilt numbers are checked.** They match the simulation's ground truth to 0.001% and billed kWh to 0.002%;
  16 automated tests pass, including an independent PySpark recomputation (difference 0.00).
- **They are fast.** The monthly report runs in 17 ms instead of 0.68 s (x39), from fact tables built in 2.2 s.

## What the rebuilt reporting changes for decisions
- Margin per kWh must be read **by segment**: the total rose (0.0355 to 0.0373 EUR/kWh) while each segment fell.
- The **SME Fixed price increase** (+0.015 EUR/kWh on 1 Mar 2026) is visible in revenue per kWh and in churn
  (0.69% to 1.27% a month), not in the raw margin, which moves with the wholesale price. Small counts: monitor.
- The **August SME drop** (-40% kWh per point) is seasonality: points stay supplied. No retention action needed.

## Risks and limits
EER and its figures are simulated; the methods and controls are the point. Timings are from one laptop. No tariff,
energy or investment advice.

## Next steps
P1 fixes (week 1) -> republish 13 months -> P2 items (weeks 2-4), see `docs/improvement_backlog.md`.
