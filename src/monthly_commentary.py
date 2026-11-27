"""Monthly commentary: generated text with an automatic number check (prompt-engineering demo).

    python src/monthly_commentary.py

1. builds a small facts table per month from the trusted marts (output/*.csv)
2. writes the commentary from templates (deterministic; this is the published version)
3. if an LLM key is configured (src/llm_client.py), also asks the model with the prompt of docs/prompt_library.md
4. checks every number in each text against the facts table; a text with one unknown number is rejected
   (the template is kept). The checker is self-tested on a sentence with an invented number.
Output: output/monthly_commentary.csv, output/commentary_facts.csv
"""
import json
import re

import pandas as pd

import llm_client
from run_sql import ROOT

OUT = ROOT / "output"
MONTHS = ["2026-08", "2026-09", "2026-10"]

SYSTEM = ("You write the monthly commentary of an internal electricity-retail KPI report. Use only the numbers given "
          "in the FACTS table, written exactly as given. Do not compute new numbers, do not round differently, do not "
          "give causes or explanations that are not in the facts, do not give advice. 3 to 5 sentences, plain English.")
PROMPT = """FACTS (month {month}, simulated company EER):
{facts}

Write the commentary for {month}: consumption and its change, margin per kWh by segment, churn, data quality.
If a figure moved, say that it moved; do not say why."""


def fmt_pct(x, d=1):
    return f"{x * 100:+.{d}f}%" if x is not None else "n/a"


def facts(month: str) -> dict:
    seg = pd.read_csv(OUT / "mart_margin_segment_month.csv")
    ch = pd.read_csv(OUT / "mart_churn_segment_month.csv")
    qc = pd.read_csv(OUT / "quality_checks.csv")
    f = {"month": month}
    s = seg[seg.month == month].set_index("segment")
    tot = seg[seg.month == month].kwh.sum()
    prev_m = sorted(seg.month.unique())[sorted(seg.month.unique()).index(month) - 1]
    tot_prev = seg[seg.month == prev_m].kwh.sum()
    f["total_mwh"] = f"{tot / 1000:,.0f}"
    f["total_mwh_mom"] = fmt_pct(tot / tot_prev - 1)
    for k in ("Residential", "SME"):
        f[f"{k.lower()}_margin_eur_kwh"] = f"{s.loc[k, 'margin_per_kwh']:.4f}"
        f[f"{k.lower()}_margin_mom_eur_kwh"] = f"{s.loc[k, 'margin_per_kwh_mom']:+.4f}"
        c = ch[(ch.month == month) & (ch.segment == k)].iloc[0]
        f[f"{k.lower()}_churn_rate"] = f"{c.churn_rate * 100:.1f}%"
        f[f"{k.lower()}_customers"] = f"{int(c.active):,}"
    f["checks_failing"] = str(int((qc.status == "FAIL").sum()))
    f["checks_total"] = str(len(qc))
    return f


def template(f: dict) -> str:
    return (f"In {f['month']}, EER supplied {f['total_mwh']} MWh ({f['total_mwh_mom']} on the previous month). "
            f"Gross margin on energy was {f['residential_margin_eur_kwh']} EUR/kWh for residential customers "
            f"({f['residential_margin_mom_eur_kwh']} on the month) and {f['sme_margin_eur_kwh']} EUR/kWh for SMEs "
            f"({f['sme_margin_mom_eur_kwh']}). Monthly churn was {f['residential_churn_rate']} of "
            f"{f['residential_customers']} residential customers and {f['sme_churn_rate']} of {f['sme_customers']} SME customers. "
            f"{f['checks_failing']} of {f['checks_total']} automated data checks are failing and are handled in the trusted layer.")


NUM = re.compile(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?%?")


def check(text: str, f: dict) -> tuple[bool, list]:
    """Every number in the text must be one of the facts (as written); month labels (YYYY-MM) are ignored."""
    allowed = set(f.values()) | {v.lstrip("+") for v in f.values()}
    body = re.sub(r"(?<![\d.])\d{4}-\d{2}(?![\d.])", " ", text)  # month labels (YYYY-MM) are not figures
    unknown = [n for n in NUM.findall(body) if n not in allowed and n.lstrip("+") not in allowed]
    return not unknown, unknown


def main():
    rows, table = [], []
    for m in MONTHS:
        f = facts(m)
        table.append(f)
        t = template(f)
        ok, unk = check(t, f)
        rows.append({"month": m, "source": "template (published)", "text": t, "number_check": "PASS" if ok else "FAIL", "unknown_numbers": ";".join(unk)})
        if llm_client.available():
            fx = "\n".join(f"- {k}: {v}" for k, v in f.items())
            out = llm_client.complete(SYSTEM, PROMPT.format(month=m, facts=fx))
            if out:
                ok, unk = check(out, f)
                rows.append({"month": m, "source": "LLM (not published)", "text": out, "number_check": "PASS" if ok else "REJECTED",
                             "unknown_numbers": ";".join(unk)})
    # self-test of the checker: one invented number must be caught
    bad = template(table[-1]) + " Margin rose 12.3% thanks to lower prices."
    ok, unk = check(bad, table[-1])
    rows.append({"month": MONTHS[-1], "source": "checker self-test (invented number)", "text": bad,
                 "number_check": "PASS" if ok else "REJECTED", "unknown_numbers": ";".join(unk)})
    pd.DataFrame(rows).to_csv(OUT / "monthly_commentary.csv", index=False)
    pd.DataFrame(table).to_csv(OUT / "commentary_facts.csv", index=False)
    (OUT / "commentary_prompt.json").write_text(json.dumps({"system": SYSTEM, "prompt": PROMPT}, indent=2), encoding="utf-8")
    for r in rows:
        print(r["source"], r["month"], r["number_check"], r["unknown_numbers"])


if __name__ == "__main__":
    main()
