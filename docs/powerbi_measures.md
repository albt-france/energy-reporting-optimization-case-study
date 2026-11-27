# Power BI measures

Model: `powerbi/EER_Reporting.SemanticModel` (TMDL), star schema: facts Margin, Churn, Market, Legacy KPIs;
dimensions Date, Segment, Offer, Zone. Definitions follow `docs/kpi_dictionary.md`.

| Measure | Folder | DAX |
|---|---|---|
| Consumption MWh | Energy | `DIVIDE ( SUM ( Margin[kwh] ), 1000 )` |
| Revenue EUR | Margin | `SUM ( Margin[revenue_eur] )` |
| Energy Cost EUR | Margin | `SUM ( Margin[cost_eur] )` |
| Gross Margin EUR | Margin | `[Revenue EUR] - [Energy Cost EUR]` |
| Margin per kWh | Margin | `DIVIDE ( [Gross Margin EUR], SUM ( Margin[kwh] ) )` |
| Margin per kWh MoM | Margin | `VAR i = MAX ( 'Date'[month_index] ) RETURN [Margin per kWh] - CALCULATE ( [Margin per kWh], REMOVEFILTERS ( 'Date' ), 'Date'[month_index] = i - 1 )` |
| Consumption MoM % | Energy | `VAR i = MAX ( 'Date'[month_index] ) VAR prev = CALCULATE ( [Consumption MWh], REMOVEFILTERS ( 'Date' ), 'Date'[month_index] = i - 1 ) RETURN DIVIDE ( [Consumption MWh] - prev, prev )` |
| Active Customers | Churn | `SUM ( Churn[active] )` |
| Churned Customers | Churn | `SUM ( Churn[churned] )` |
| Churn Rate | Churn | `DIVIDE ( [Churned Customers], [Active Customers] )` |
| Legacy Energy Cost EUR | Legacy | `SUM ( 'Legacy KPIs'[energy_cost_eur] )` |
| Legacy Margin per kWh | Legacy | `DIVIDE ( SUM ( 'Legacy KPIs'[gross_margin_eur] ), SUM ( 'Legacy KPIs'[kwh] ) )` |
| Legacy Cost Error % | Legacy | `DIVIDE ( [Legacy Energy Cost EUR], [Energy Cost EUR] ) - 1` |
| OMIE Average EUR MWh | Market | `AVERAGE ( Market[omie_avg_eur_mwh] )` |
| Checks Failing | Data quality | `COUNTROWS ( FILTER ( 'Quality Checks', 'Quality Checks'[status] = "FAIL" ) )` |
| Best SQL Speed-up | Data quality | `MAX ( 'SQL Benchmark'[speedup] )` |

Data: `powerbi/data/*.csv`, exported by `src/build_powerbi.py` from the published marts (groups of 5+ customers).
Set the `DataFolder` parameter to the full path of `powerbi/data/` in your clone, then refresh. No `.pbix` is stored in the repository.
