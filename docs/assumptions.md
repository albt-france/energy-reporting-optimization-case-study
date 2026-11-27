# Assumptions

Example Energy Retail (EER) is a **fictional** Spanish electricity retailer. Everything about EER is **SIMULATED**
(`src/simulate_eer.py`, seed 42). The Spanish market data is **PUBLIC DATA**, used as published.
The energy sector is a choice of this study (rich, large and well documented public data); it says nothing about
any real employer or client.

## Real (PUBLIC DATA)
| Input | Source | Use |
|---|---|---|
| Day-ahead marginal price, Spain, 1 Jan 2025 - 31 Oct 2026 | OMIE `marginalpdbc` daily files | Wholesale energy cost of EER, at the published step (60 min, then 15 min from 1 Oct 2025) |
| National electricity demand, daily | REE REData `demanda/evolucion` | Season pattern of the simulated load (monthly average, normalised) |
| PVPC and spot price, hourly / quarter-hourly | REE REData `precios-mercados-tiempo-real` | Market view; fallback for any day OMIE does not serve |
| Household electricity price, Spain, 2,500-4,999 kWh, all taxes | Eurostat `nrg_pc_204` | Calibrates the simulated residential all-in price |
| National public holidays 2025-2026 | Nager.Date API | Calendar of the simulated load |

## Simulated (SIMULATED)
| Item | Assumption |
|---|---|
| Book | 3,000 supply points: 2,600 residential (1 point per customer) and 400 SME points (customers with 1-3 points). 4 fictional zones (Zone N/S/E/W), 3 offers (Fixed, Indexed, TimeOfUse) |
| Identifiers | `SP000001`... (supply points), `CU00001`... (customers), `CT...`, `IN...`. No CUPS code, address, account number or person name |
| Growth | 96% of residential customers predate 2025; 70% of SME customers join between June 2025 and April 2026 (mix shift towards SMEs) |
| Consumption | Lognormal annual volume (residential median about 3,000 kWh, SME about 13,400 kWh). Hour-of-day shapes are standard simplified profiles (REData does not serve national demand at hourly grain); season from REE; SMEs work weekdays, slow down on Saturdays, Sundays, national holidays, Christmas and August (x0.66) |
| Energy cost | Hourly kWh x OMIE price of the same UTC hour; since 1 Oct 2025 the average of the 4 quarter-hour prices (hourly meters give no sub-hour profile). No losses, ancillary services or capacity payments |
| Prices | Fixed and TimeOfUse prices = profile-weighted average cost of the segment x offer x year + a target margin; Indexed = OMIE + a fee. Target margin (EUR/kWh): residential 0.028 (2025), 0.024 (2026); SME 0.066 (2025), 0.054 (2026); SME Fixed +0.015 from 1 Mar 2026 |
| Pass-through | Network tolls and charges per kWh calibrated so that the residential all-in price of 2025 equals the Eurostat average of 2025-S1 and 2025-S2; power term 13.8 EUR (residential) and 36 EUR (SME) per point and month; electricity tax 5.11% and VAT 21% for both segments (simplified) |
| Gross margin | Invoiced energy revenue - wholesale energy cost. Pass-through items are excluded |
| Churn | Monthly hazard: 0.85% residential, 0.60% SME; x1.25 Indexed; x1.4 in the first 6 months; SME Fixed x4 (Mar-May 2026) then x2 after the price increase. **No seasonal effect** |
| Billing | Invoices use the true consumption (billing received corrected reads); the analytics feed did not |
| Meter export | One gzip CSV per month, local time with UTC offset, quality code R (real) / E (estimated, 0.6% of hours) |

## Planted events (checked by `sql/99_tests.sql`)
1. 25-hour days (26 Oct 2025, 25 Oct 2026): the legacy report joins on local time, so the repeated 02:00 is counted twice.
2. Quarter-hour market (from 1 Oct 2025): the legacy report sums the 4 prices of each hour.
3. 85 silent meters (Zone E, mostly SMEs) send 0 kWh from 9 to 20 Feb 2026 without an estimate flag.
4. SME Fixed price increase on 1 Mar 2026, then higher churn.
5. Simpson's paradox on margin per kWh (mix shift to SMEs).
6. Leakage: `invoices.final_invoice_flag` is written at termination.
7. Slow legacy query (full history scan, correlated subqueries).
8. False signal: the August SME drop and national holidays are seasonality, not churn.
Plus export defects: one day re-sent for 300 points (duplicate rows), 40 points with 6-hour communication gaps.

## Not modelled
Regulated PVPC customers, self-consumption, reactive energy, social bonus, payment defaults, regional holidays,
real network tariffs by access tariff (2.0TD / 3.0TD) and periods (P1-P6). No tariff, energy or investment advice.
