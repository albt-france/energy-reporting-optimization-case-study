# Improvement backlog (M6)

Improvements to EER's existing reporting (SIMULATED company), ranked by impact and effort. Built with the
evidence by `src/findings.py` (`output/improvement_backlog.csv`); the evidence column quotes this study's results.

Priority rule: **P1** = high impact, low effort (do now); **P2** = high impact with medium effort, or medium impact
with low effort (next); **P3** = the rest (plan).

| Priority | Id | Improvement | Theme | Impact | Effort | Evidence from this study |
|---|---|---|---|---|---|---|
| P1 | B01 | Join readings and prices on UTC time, never on local time | Correctness | High | Low | Removes the double count of the repeated 02:00 on 25-hour days (2,222 kWh over 2 days) |
| P1 | B02 | Average the 4 quarter-hour prices of each hour (or meter at 15 min) | Correctness | High | Low | Energy cost was overstated x4.0-4.013 since Oct 2025 (2,910,309 EUR over 13 months); legacy margin turned negative |
| P1 | B03 | Automated data checks before every refresh (DST days, price steps, duplicates, gaps, silent meters) | Trust | High | Low | 9 checks in sql/02; a failed check blocks the refresh instead of a wrong report |
| P1 | B05 | Partition-aware SQL and a monthly fact table built once | Speed | High | Low | Monthly report x39.2 faster (0.68 s to 17 ms), same result |
| P2 | B04 | Silent-meter detection, imputation and billed-vs-metered reconciliation | Trust | High | Medium | 85 points, 24,480 hours, 31,587 kWh restored in Feb 2026 |
| P2 | B06 | Report margin per kWh by segment next to the total (Simpson) | Decisions | Medium | Low | The total rose while every segment fell: the mix moved to SMEs |
| P2 | B08 | Feature review for the churn model: as-of features only | Decisions | Medium | Low | final_invoice_flag removed: AUC 1.00 was a leak, 0.51 is the honest figure |
| P2 | B09 | Price-change monitor: price, margin vs the old price and churn of the offer, before / after | Decisions | Medium | Low | SME Fixed churn x1.8 after the 1 Mar 2026 increase |
| P3 | B07 | Seasonality-aware alerts (same month last year, working-day calendar) | Decisions | Medium | Medium | Stops the August SME drop and holidays being read as churn |
| P3 | B10 | Monthly commentary from templates, LLM draft only behind a number check | Efficiency | Low | Low | Every figure in the text is checked against the facts table |

## Sequencing
1. **Week 1 (P1):** B01, B02 and B03 together (they change the same queries), then B05; republish the last 13 months.
2. **Weeks 2-4 (P2):** B04 with the meter operator; B06 and B09 on the dashboards; B08 before any churn score is used.
3. **Next quarter (P3):** B07 alerts, B10 commentary.

## Definition of done (each item)
A test in `sql/99_tests.sql`, the KPI definition in `docs/kpi_dictionary.md` updated, the same number in Power BI,
QuickSight and the HTML dashboard.
