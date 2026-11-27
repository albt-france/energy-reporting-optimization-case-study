# KPI dictionary

One definition per KPI, used the same way in SQL (`sql/`), Power BI (`powerbi/`), the QuickSight specification
(`docs/quicksight_spec.md`) and the HTML dashboard. Grain: month = **local** calendar month (Europe/Madrid);
every join between readings and prices is on the **UTC** hour.

| KPI | Definition | Formula (SQL) | Grain / filters | Owner | Notes and traps |
|---|---|---|---|---|---|
| Consumption (kWh) | Energy delivered to EER's supply points | `sum(kwh)` from `fct_sp_day` (silent-meter hours imputed) | point, day, month, segment, offer, zone | Data team | Metered kWh (`kwh_metered`) is kept next to the trusted figure. Never join on local time: 25-hour days repeat 02:00 |
| Energy cost (EUR) | Wholesale cost of that energy on the day-ahead market | `sum(kwh * price_eur_mwh) / 1000`, price = average of the OMIE periods in the UTC hour | same | Data team | Since 1 Oct 2025, 4 prices per hour: **average**, never sum. Excludes losses, ancillary services, capacity payments |
| Energy revenue (EUR) | Invoiced energy term | `sum(invoices.energy_eur)` | customer, month | Billing | Excludes network tolls, power term and taxes (pass-through) |
| Gross margin (EUR) | Energy revenue - energy cost | `revenue - cost` | customer, month and above | Finance | |
| Gross margin per kWh (EUR/kWh) | Margin earned on each kWh supplied | `sum(margin) / sum(kwh)` | any aggregate | Finance | A ratio of sums, never an average of ratios. Read it by segment too: the total can move the other way (Simpson) |
| Month-on-month change | Change against the previous month of the same series | `x - lag(x) over (partition by series order by month)` | segment, month | Finance | Percent change for volumes, point change for ratios |
| Churn rate (monthly) | Customers whose contract ends in the month / customers active at some point in the month | `churned / active` | segment, offer, month | Customer ops | Consumption drops (August, holidays) are not churn. Groups under 5 customers are not published |
| Cohort survival | Share of a quarterly entry cohort still supplied N months after entry | `avg(end_date > entry_date + N months)` | cohort, segment | Customer ops | Only cohorts with 5+ customers |
| Share of estimated reads | Hours flagged E by the meter-data system / all hours | `avg(estimated)` | month, zone | Data team | Silent meters (0 kWh, not flagged) are counted separately |
| Silent meter hours | Hours in a run of 2+ days at exactly 0 kWh, not flagged as estimated | `count(*) filter (where suspect_zero)` | point, month | Data team | Imputed from the same point's profile (same month, local hour, day type) |
| Billed vs metered gap | Customer-months where metered kWh differs from billed kWh by more than 5% | from `recon_billed_vs_metered` | month, segment | Data team + billing | Main control between the two systems |

Formats: kWh `#,0`; MWh `#,0`; EUR `#,0`; EUR/kWh `0.0000`; rates `0.0%`.
