# Prompt library: monthly commentary

Code: `src/monthly_commentary.py` (prompt, facts, checker) and `src/llm_client.py` (optional call).
**The published commentary is the template version.** The LLM version only runs when a key is set in `.env`
(`LLM_PROVIDER`, `LLM_API_KEY`, optional `LLM_MODEL`), and it is never published without passing the check.

## 1. Facts table (input)
One row per month, built from the trusted marts, already formatted as they may appear in the text:
`total_mwh`, `total_mwh_mom`, `residential_margin_eur_kwh`, `residential_margin_mom_eur_kwh`, `sme_margin_eur_kwh`,
`sme_margin_mom_eur_kwh`, `residential_churn_rate`, `sme_churn_rate`, `residential_customers`, `sme_customers`,
`checks_failing`, `checks_total` (see `output/commentary_facts.csv`).

## 2. System prompt
> You write the monthly commentary of an internal electricity-retail KPI report. Use only the numbers given in the
> FACTS table, written exactly as given. Do not compute new numbers, do not round differently, do not give causes or
> explanations that are not in the facts, do not give advice. 3 to 5 sentences, plain English.

## 3. User prompt
```
FACTS (month {month}, simulated company EER):
- total_mwh: ...
- ...

Write the commentary for {month}: consumption and its change, margin per kWh by segment, churn, data quality.
If a figure moved, say that it moved; do not say why.
```

## 4. Rules and why
| Rule | Why |
|---|---|
| Numbers only from the facts, written as given | Makes the automatic check possible and stops silent re-rounding |
| No new computation | A model that computes a ratio may compute it wrong; the SQL layer computes, the model writes |
| No cause, no advice | The data shows what moved, not why. Causes come from people who know the business |
| 3-5 sentences, fixed topics | Comparable month to month, easy to review |
| Facts pre-formatted | The format (`+1.2%`, `0.0312`) is decided once, in code |

## 5. Automatic check
Every number in the generated text (regex `[+-]?\d+(?:,\d{3})*(?:\.\d+)?%?`) must be one of the fact values (sign
optional); month labels (YYYY-MM) are ignored. One unknown number -> the text is **rejected** and the template is kept.
The checker is self-tested on each run with a sentence carrying an invented figure ("Margin rose 12.3% thanks to
lower prices"), which must be rejected; test T16 in `sql/99_tests.sql` fails otherwise.

What the check does **not** catch: a correct number attached to the wrong label, or an invented cause written without a
number. A human reads the text before it is sent; the check removes the most common failure (invented or
re-rounded figures) before that review.

## 6. Template (fallback, published)
"In {month}, EER supplied {total_mwh} MWh ({total_mwh_mom} on the previous month). Gross margin on energy was
{residential_margin_eur_kwh} EUR/kWh for residential customers ({residential_margin_mom_eur_kwh} on the month) and
{sme_margin_eur_kwh} EUR/kWh for SMEs ({sme_margin_mom_eur_kwh}). Monthly churn was {residential_churn_rate} of
{residential_customers} residential customers and {sme_churn_rate} of {sme_customers} SME customers.
{checks_failing} of {checks_total} automated data checks are failing and are handled in the trusted layer."
