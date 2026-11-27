"""Build the Power BI project (PBIP: semantic model in TMDL + report in PBIR) in powerbi/.

    python src/build_powerbi.py

1. exports the model tables to powerbi/data/*.csv (published marts only: aggregates, groups of 5+ customers)
2. writes the star-schema semantic model (monthly facts, Date / Segment / Offer / Zone dimensions, DAX measures) as TMDL
3. writes 4 report pages in PBIR
Open powerbi/EER_Reporting.pbip in Power BI Desktop, set the DataFolder parameter to the full path of powerbi/data/
in your clone (Transform data > Edit parameters) and refresh. No .pbix is stored in the repository.
Page and visual helpers are adapted from an earlier case study's PBIR generator.
"""
import json
import shutil
import uuid
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PBI = ROOT / "powerbi"
DATA = PBI / "data"
OUT = ROOT / "output"
SIM = ROOT / "data" / "simulated"
NAME = "EER_Reporting"
REPORT = PBI / f"{NAME}.Report"
MODEL = PBI / f"{NAME}.SemanticModel"
PAGES = REPORT / "definition" / "pages"
VC_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.4.0/schema.json"
PAGE_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json"
PAGES_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json"
M = "_Measures"
INK, INK2, MUTED = "#0B0B0B", "#52514E", "#898781"
BLUE, GREY, RED = "#2A78D6", "#A3A19A", "#D03B3B"
SEQ = {"100": "#CDE2FB", "250": "#86B6EF", "350": "#5598E7", "450": "#2A78D6", "650": "#104281"}
NEUTRAL, RED_TINT, BLUE_TINT = "#F0EFEC", "#F4C7C6", "#B7D3F6"
AUTHOR = "Independent case study based on public data · fictional company · not affiliated with any employer or client"
NS = uuid.UUID("8f0c1d52-7d1e-4f4e-9a59-2f3c0b6a1e11")


def tag(*parts):
    """Deterministic lineage tag, so that rebuilding the model does not create spurious diffs."""
    return str(uuid.uuid5(NS, "|".join(parts)))


# ---------- expression helpers ----------
def raw(v):
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, (int, float)):
        s = f"{v}D"
    else:
        s = "'" + str(v).replace("'", "''") + "'"
    return {"Literal": {"Value": s}}

def lit(v):
    return {"expr": raw(v)}

def color(hexv):
    return {"solid": {"color": lit(hexv)}}

def col(table, column):
    return {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": column}}

def meas(name):
    return {"Measure": {"Expression": {"SourceRef": {"Entity": M}}, "Property": name}}

def agg_sum(table, column):
    return {"Aggregation": {"Expression": col(table, column), "Function": 0}}

def qref(field):
    if "Column" in field:
        c = field["Column"]
        return f'{c["Expression"]["SourceRef"]["Entity"]}.{c["Property"]}'
    if "Measure" in field:
        return f'{M}.{field["Measure"]["Property"]}'
    c = field["Aggregation"]["Expression"]["Column"]
    return f'Sum({c["Expression"]["SourceRef"]["Entity"]}.{c["Property"]})'

def proj(field, label=None):
    p = {"field": field, "queryRef": qref(field)}
    if "Column" in field:
        p["nativeQueryRef"] = field["Column"]["Property"]
    elif "Measure" in field:
        p["nativeQueryRef"] = field["Measure"]["Property"]
    else:
        p["nativeQueryRef"] = "Sum of " + field["Aggregation"]["Expression"]["Column"]["Property"]
        p["displayName"] = field["Aggregation"]["Expression"]["Column"]["Property"]
    if label:
        p["displayName"] = label
    return p

def C(t, c): return col(t, c)
def Ms(*names): return [meas(n) for n in names]

def series_color(field, hexv):
    return {"properties": {"fill": color(hexv)}, "selector": {"metadata": qref(field)}}

def ref_line(value, label, hexv=INK2, selector_id="1"):
    v = {"expr": value} if isinstance(value, dict) else lit(value)
    return {"properties": {"show": lit(True), "value": v, "displayName": lit(label), "lineColor": color(hexv),
                           "style": lit("dashed"), "dataLabelShow": lit(True), "dataLabelColor": color(hexv)},
            "selector": {"id": selector_id}}

def bg_rule(field, lo, hi, mid=None, mid_value=None):
    """Background-colour scale (conditional formatting) on a table/matrix value column."""
    rule = {"min": {"color": raw(lo)}, "max": {"color": raw(hi)},
            "nullColoringStrategy": {"strategy": raw("asZero")}}
    key = "linearGradient2"
    if mid:
        key = "linearGradient3"
        rule["mid"] = {"color": raw(mid)}
        if mid_value is not None:
            rule["mid"]["value"] = raw(mid_value)
    return {"properties": {"backColor": {"solid": {"color": {"expr": {"FillRule": {"Input": field, "FillRule": {key: rule}}}}}}},
            "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": qref(field)}}


def table_style(extra_values=(), matrix=False):
    """Readable table: 12pt text, no misleading total row/column."""
    fs = {"properties": {"fontSize": lit(12)}}
    objs = {"values": [fs, *extra_values], "columnHeaders": [{"properties": {"fontSize": lit(12), "fontColor": color(INK2)}}]}
    if matrix:
        objs["rowHeaders"] = [fs]
        objs["subTotals"] = [{"properties": {"rowSubtotals": lit(False), "columnSubtotals": lit(False)}}]
    else:
        objs["total"] = [{"properties": {"totals": lit(False)}}]
    return objs


# ---------- page / visual builders ----------
class Page:
    def __init__(self, pid, name):
        self.pid, self.name, self.visuals, self.interactions, self.n = pid, name, [], [], 0

    def _add(self, vid, x, y, w, h, visual):
        self.n += 1
        self.visuals.append({"$schema": VC_SCHEMA, "name": vid,
                             "position": {"x": round(x), "y": round(y), "z": self.n * 1000,
                                          "height": round(h), "width": round(w), "tabOrder": self.n * 1000},
                             "visual": visual})
        return vid

    def chart(self, vid, vtype, x, y, w, h, roles, title=None, objects=None, labels=None,
              sort=None, only=None):
        labels = labels or {}
        visual = {"visualType": vtype,
                  "query": {"queryState": {r: {"projections": [proj(f, labels.get(qref(f))) for f in fs]}
                                           for r, fs in roles.items() if fs}},
                  "drillFilterOtherVisuals": True}
        if sort:
            field, direction = sort
            visual["query"]["sortDefinition"] = {"sort": [{"field": field, "direction": direction}],
                                                 "isDefaultSort": False}
        if objects:
            visual["objects"] = objects
        vco = {"subTitle": [{"properties": {"show": lit(False)}}]}
        vco["title"] = [{"properties": {"show": lit(bool(title)), **({"text": lit(title)} if title else {})}}]
        visual["visualContainerObjects"] = vco
        vid = self._add(vid, x, y, w, h, visual)
        if only:
            table, column, values, negate = only
            cond = {"In": {"Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": column}}],
                           "Values": [[raw(v)] for v in values]}}
            if negate:
                cond = {"Not": {"Expression": cond}}
            self.visuals[-1]["filterConfig"] = {"filters": [{
                "name": "visualFilter", "type": "Categorical", "field": col(table, column),
                "filter": {"Version": 2, "From": [{"Name": "t", "Entity": table, "Type": 0}],
                           "Where": [{"Condition": cond}]}}]}
        return vid

    def text(self, vid, x, y, w, h, paragraphs, boxed=False):
        """paragraphs: list of paragraphs; each paragraph = list of (text, size, colour, bold) runs."""
        paras = [{"textRuns": [{"value": t, "textStyle": {"fontSize": f"{s}pt", "color": c,
                                                         **({"fontWeight": "bold"} if b else {})}}
                               for t, s, c, b in runs]} for runs in paragraphs]
        visual = {"visualType": "textbox",
                  "objects": {"general": [{"properties": {"paragraphs": paras}}]},
                  "visualContainerObjects": {"background": [{"properties": {"show": lit(boxed)}}],
                                             "border": [{"properties": {"show": lit(boxed)}}],
                                             **({"padding": [{"properties": {"top": lit(16), "bottom": lit(16),
                                                                             "left": lit(20), "right": lit(20)}}]}
                                                if boxed else {})}}
        return self._add(vid, x, y, w, h, visual)

    def header(self, title, conclusion, tag):
        self.text("title", 32, 20, 1500, 56, [[(title, 24, INK, True)]])
        self.text("tag", 1540, 28, 348, 40, [[(tag, 10, INK2, True)]])
        self.text("conclusion", 32, 76, 1856, 64, [[(conclusion, 13, INK2, False)]])

    def footer(self, source):
        self.text("footer", 32, 1040, 1856, 32, [[(source + "   ·   " + AUTHOR, 9, MUTED, False)]])

    def slicer(self, vid, x, y, w, h, field, title, dropdown=True, single=False):
        objs = {"header": [{"properties": {"show": lit(False)}}]}
        if dropdown:
            objs["data"] = [{"properties": {"mode": lit("Dropdown")}}]
        if single:
            objs["selection"] = [{"properties": {"singleSelect": lit(True), "strictSingleSelect": lit(True)}}]
        return self.chart(vid, "slicer", x, y, w, h, {"Values": [field]}, title, objs)

    def card(self, vid, x, y, w, h, measure, title, only=None):
        return self.chart(vid, "card", x, y, w, h, {"Values": [meas(measure)]}, title,
                          {"labels": [{"properties": {"color": color(INK), "fontSize": lit(28)}}],
                           "categoryLabels": [{"properties": {"show": lit(False)}}]}, only=only)

    def no_filter(self, source, target):
        self.interactions.append({"source": source, "target": target, "type": "NoFilter"})

    def write(self):
        d = PAGES / self.pid
        if d.exists():
            shutil.rmtree(d)
        (d / "visuals").mkdir(parents=True)
        page = {"$schema": PAGE_SCHEMA, "name": self.pid, "displayName": self.name,
                "displayOption": "FitToPage", "height": 1080, "width": 1920}
        if self.interactions:
            page["visualInteractions"] = self.interactions
        (d / "page.json").write_text(json.dumps(page, indent=2, ensure_ascii=False), encoding="utf-8")
        for v in self.visuals:
            vd = d / "visuals" / v["name"]
            vd.mkdir()
            (vd / "visual.json").write_text(json.dumps(v, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------- layout grid ----------
L, R, TOP, BOT, GAP = 32, 1888, 156, 1028, 24
W = R - L

def cols(n, x0=L, x1=R):
    w = (x1 - x0 - (n - 1) * GAP) / n
    return [(x0 + i * (w + GAP), w) for i in range(n)]

def kpi_row(p, items, y=TOP, h=120, x0=L, x1=R, only=None):
    for (x, w), (m, t) in zip(cols(len(items), x0, x1), items):
        p.card("kpi_" + "".join(ch for ch in m if ch.isalnum())[:30], x, y, w, h, m, t, only=only)
    return y + h + GAP



# ============================================================== 1. data export
def export():
    DATA.mkdir(parents=True, exist_ok=True)
    md = pd.read_csv(OUT / "mart_margin_detail.csv")
    months = sorted(md.month.unique())
    date = pd.DataFrame({"month": months, "month_start": [m + "-01" for m in months], "year": [m[:4] for m in months],
                         "month_index": range(1, len(months) + 1)})
    leg = pd.read_csv(ROOT / "data" / "simulated" / "legacy_kpis.csv")
    leg = leg[["month", "segment", "kwh", "energy_cost_eur", "revenue_eur", "gross_margin_eur"]]
    tables = {
        "margin": md,
        "churn": pd.read_csv(OUT / "mart_churn_month.csv"),
        "market": pd.read_csv(OUT / "mart_market_month.csv"),
        "legacy": leg,
        "quality": pd.read_csv(OUT / "quality_checks.csv"),
        "benchmark": pd.read_csv(OUT / "sql_benchmark.csv")[["query", "legacy_median_s", "optimized_median_s", "speedup", "same_result"]],
        "backlog": pd.read_csv(OUT / "improvement_backlog.csv"),
        "date": date,
        "segment": pd.DataFrame({"segment": ["Residential", "SME"]}),
        "offer": pd.DataFrame({"offer": ["Fixed", "Indexed", "TimeOfUse"]}),
        "zone": pd.DataFrame({"zone": ["Zone N", "Zone S", "Zone E", "Zone W"]}),
    }
    for k, d in tables.items():
        d.to_csv(DATA / f"{k}.csv", index=False)
    return tables


# ============================================================== 2. semantic model (TMDL)
TABLE_NAMES = {"margin": "Margin", "churn": "Churn", "market": "Market", "legacy": "Legacy KPIs", "quality": "Quality Checks",
               "benchmark": "SQL Benchmark", "backlog": "Backlog", "date": "Date", "segment": "Segment", "offer": "Offer", "zone": "Zone"}
PCT_COLS = set()

MEASURES = [
    ("Consumption MWh", "DIVIDE ( SUM ( Margin[kwh] ), 1000 )", "#,0", "Energy"),
    ("Revenue EUR", "SUM ( Margin[revenue_eur] )", "#,0", "Margin"),
    ("Energy Cost EUR", "SUM ( Margin[cost_eur] )", "#,0", "Margin"),
    ("Gross Margin EUR", "[Revenue EUR] - [Energy Cost EUR]", "#,0", "Margin"),
    ("Margin per kWh", "DIVIDE ( [Gross Margin EUR], SUM ( Margin[kwh] ) )", "0.0000", "Margin"),
    ("Margin per kWh MoM", "VAR i = MAX ( 'Date'[month_index] ) RETURN [Margin per kWh] - CALCULATE ( [Margin per kWh], REMOVEFILTERS ( 'Date' ), 'Date'[month_index] = i - 1 )",
     "+0.0000;-0.0000;0.0000", "Margin"),
    ("Consumption MoM %", "VAR i = MAX ( 'Date'[month_index] ) VAR prev = CALCULATE ( [Consumption MWh], REMOVEFILTERS ( 'Date' ), 'Date'[month_index] = i - 1 ) "
     "RETURN DIVIDE ( [Consumption MWh] - prev, prev )", "+0.0%;-0.0%;0.0%", "Energy"),
    ("Active Customers", "SUM ( Churn[active] )", "#,0", "Churn"),
    ("Churned Customers", "SUM ( Churn[churned] )", "#,0", "Churn"),
    ("Churn Rate", "DIVIDE ( [Churned Customers], [Active Customers] )", "0.00%", "Churn"),
    ("Legacy Energy Cost EUR", "SUM ( 'Legacy KPIs'[energy_cost_eur] )", "#,0", "Legacy"),
    ("Legacy Margin per kWh", "DIVIDE ( SUM ( 'Legacy KPIs'[gross_margin_eur] ), SUM ( 'Legacy KPIs'[kwh] ) )", "0.0000", "Legacy"),
    ("Legacy Cost Error %", "DIVIDE ( [Legacy Energy Cost EUR], [Energy Cost EUR] ) - 1", "0%", "Legacy"),
    ("OMIE Average EUR MWh", "AVERAGE ( Market[omie_avg_eur_mwh] )", "0.00", "Market"),
    ("Checks Failing", "COUNTROWS ( FILTER ( 'Quality Checks', 'Quality Checks'[status] = \"FAIL\" ) )", "0", "Data quality"),
    ("Best SQL Speed-up", "MAX ( 'SQL Benchmark'[speedup] )", "0.0", "Data quality"),
]

RELS = [("Margin", "month", "Date", "month"), ("Margin", "segment", "Segment", "segment"), ("Margin", "offer", "Offer", "offer"),
        ("Margin", "zone", "Zone", "zone"), ("Churn", "month", "Date", "month"), ("Churn", "segment", "Segment", "segment"),
        ("Churn", "offer", "Offer", "offer"), ("Market", "month", "Date", "month"), ("Legacy KPIs", "month", "Date", "month"),
        ("Legacy KPIs", "segment", "Segment", "segment")]

def dtype(s):
    if pd.api.types.is_bool_dtype(s):
        return "boolean", "type logical"
    if pd.api.types.is_integer_dtype(s):
        return "int64", "Int64.Type"
    if pd.api.types.is_float_dtype(s):
        return "double", "type number"
    return "string", "type text"


def table_tmdl(key, df):
    t = TABLE_NAMES[key]
    q = f"'{t}'" if " " in t else t
    lines = [f"table {q}", f"\tlineageTag: {tag('t', t)}", ""]
    types = []
    for c in df.columns:
        dt, mt = dtype(df[c])
        if c in ("month_start",):
            dt, mt = "dateTime", "type date"
        fmt = "0.0%" if c in PCT_COLS else ("#,0" if dt == "int64" else ("#,0.00" if dt == "double" else None))
        lines += [f"\tcolumn {c}", f"\t\tdataType: {dt}"]
        if fmt and dt != "dateTime":
            lines.append(f"\t\tformatString: {fmt}")
        if dt == "dateTime":
            lines.append("\t\tformatString: dd mmm yyyy")
        lines += [f"\t\tlineageTag: {tag('c', t, c)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: {c}", ""]
        types.append(f'{{"{c}", {mt}}}')
    lines += [f"\tpartition {q} = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
              f'\t\t\t\t\tSource = Csv.Document(File.Contents(DataFolder & "{key}.csv"), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
              "\t\t\t\t\tPromoted = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),",
              f'\t\t\t\t\tTyped = Table.TransformColumnTypes(Promoted, {{{", ".join(types)}}}, "en-US")',
              "\t\t\t\tin", "\t\t\t\t\tTyped", ""]
    return "\n".join(lines)


def measures_tmdl():
    lines = [f"table {M}", f"\tlineageTag: {tag('t', M)}", ""]
    for name, expr, fmt, folder in MEASURES:
        n = f"'{name}'" if any(ch in name for ch in " %") else name
        lines += [f"\tmeasure {n} = {expr}", f"\t\tformatString: {fmt}", f"\t\tdisplayFolder: {folder}",
                  f"\t\tlineageTag: {tag('m', name)}", ""]
    lines += ["\tcolumn _", "\t\tdataType: string", "\t\tisHidden", f"\t\tlineageTag: {tag('c', M, '_')}", "\t\tsummarizeBy: none",
              "\t\tsourceColumn: _", "", f"\tpartition {M} = m", "\t\tmode: import", "\t\tsource = #table(type table [_ = text], {})", ""]
    return "\n".join(lines)


def write_model(tables):
    if MODEL.exists():
        shutil.rmtree(MODEL)
    d = MODEL / "definition" / "tables"
    d.mkdir(parents=True)
    (MODEL / "definition.pbism").write_text(json.dumps({"version": "4.2", "settings": {}}, indent=2), encoding="utf-8")
    (MODEL / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME}, "config": {"version": "2.0", "logicalId": tag("model")}}, indent=2), encoding="utf-8")
    (MODEL / "definition" / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1606\n\n", encoding="utf-8")
    names = [TABLE_NAMES[k] for k in tables] + [M]
    refs = "\n".join(f"ref table {repr(n) if ' ' in n else n}".replace('"', "'") for n in names)
    (MODEL / "definition" / "model.tmdl").write_text(
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n\tsourceQueryCulture: en-US\n"
        "\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
        "annotation __PBI_TimeIntelligenceEnabled = 0\n\n" + refs + "\n", encoding="utf-8")
    (MODEL / "definition" / "expressions.tmdl").write_text(
        'expression DataFolder = "C:\\energy-reporting-optimization-case-study\\powerbi\\data\\" '
        'meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {tag('e', 'DataFolder')}\n\n\tannotation PBI_ResultType = Text\n\n", encoding="utf-8")
    for k, df in tables.items():
        (d / f"{TABLE_NAMES[k]}.tmdl").write_text(table_tmdl(k, df), encoding="utf-8")
    (d / f"{M}.tmdl").write_text(measures_tmdl(), encoding="utf-8")
    rel = []
    for i, (ft, fc, tt, tc) in enumerate(RELS, 1):
        q = lambda t: f"'{t}'" if " " in t else t
        rel += [f"relationship rel_{i:02d}", f"\tfromColumn: {q(ft)}.{fc}", f"\ttoColumn: {q(tt)}.{tc}", ""]
    (MODEL / "definition" / "relationships.tmdl").write_text("\n".join(rel), encoding="utf-8")


# ============================================================== 3. report (PBIR)
def write_report_shell():
    # report.json (theme settings) and StaticResources (theme files) are versioned in the repository
    for need in [REPORT / "definition" / "report.json", REPORT / "StaticResources"]:
        if not need.exists():
            raise FileNotFoundError(f"{need} is missing: restore it from the repository")
    (REPORT / "definition" / "version.json").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0"}, indent=2), encoding="utf-8")
    (REPORT / "definition.pbir").write_text(json.dumps({"version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2), encoding="utf-8")
    (REPORT / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME}, "config": {"version": "2.0", "logicalId": tag("report")}}, indent=2), encoding="utf-8")
    (PBI / f"{NAME}.pbip").write_text(json.dumps({"version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
                                                  "settings": {"enableAutoRecovery": True}}, indent=2), encoding="utf-8")


SRC = "Company data SIMULATED (EER, fictional) · market data PUBLIC DATA (OMIE, REE)"


def pages(f):
    out = []
    sp, pi = f["simpson"], f["price_increase"]
    # ---- 1 Overview
    p = Page("e1000000000000000001", "1 · Overview")
    p.header("Rebuilt numbers: the legacy report overstated energy cost x4 from Oct 2025 and showed a loss that did not exist",
             "Trusted layer (UTC joins, averaged quarter-hour prices, silent meters imputed) vs the legacy KPI table.", "SIMULATED · PUBLIC DATA")
    y = kpi_row(p, [("Consumption MWh", "Consumption (MWh)"), ("Margin per kWh", "Margin per kWh (EUR)"), ("Churn Rate", "Monthly churn rate"),
                    ("Checks Failing", "Data checks failing")])
    p.slicer("slicer_segment", L, y, 400, 60, C("Segment", "segment"), "Segment")
    y += 60 + GAP
    (xa, wa), (xb, wb) = cols(2)
    p.chart("marginTrusted", "lineChart", xa, y, wa, BOT - y, {"Category": [C("Date", "month")], "Y": Ms("Margin per kWh", "Legacy Margin per kWh")},
            "Margin per kWh: trusted vs legacy", {"dataPoint": [series_color(meas("Margin per kWh"), INK), series_color(meas("Legacy Margin per kWh"), RED)]})
    p.chart("costCompare", "clusteredColumnChart", xb, y, wb, BOT - y, {"Category": [C("Date", "month")], "Y": Ms("Energy Cost EUR", "Legacy Energy Cost EUR")},
            "Energy cost: trusted vs legacy (EUR)", {"dataPoint": [series_color(meas("Energy Cost EUR"), BLUE), series_color(meas("Legacy Energy Cost EUR"), RED)]})
    p.footer(SRC)
    out.append(p)
    # ---- 2 Margin & Simpson
    p = Page("e1000000000000000002", "2 · Margin")
    p.header(f"Margin per kWh rose in total ({sp['Total|2025']['margin_per_kwh']:.4f} to {sp['Total|2026']['margin_per_kwh']:.4f} EUR) but fell in each segment: read it by segment",
             "Simpson's paradox: the mix moved towards SMEs, who earn more per kWh. Detail by offer and zone below (groups of 5+ customers).", "SIMULATED")
    (xa, wa), (xb, wb) = cols(2)
    yh = TOP + (BOT - TOP) // 2
    p.chart("marginBySegment", "lineChart", xa, TOP, wa, yh - TOP - GAP / 2,
            {"Category": [C("Date", "month")], "Y": Ms("Margin per kWh"), "Series": [C("Segment", "segment")]}, "Margin per kWh by segment")
    p.chart("kwhBySegment", "clusteredColumnChart", xb, TOP, wb, yh - TOP - GAP / 2,
            {"Category": [C("Date", "year")], "Y": Ms("Consumption MWh"), "Series": [C("Segment", "segment")]}, "Consumption by year and segment (MWh)")
    p.chart("detailMatrix", "pivotTable", L, yh + GAP / 2, W, BOT - yh - GAP / 2,
            {"Rows": [C("Offer", "offer")], "Columns": [C("Zone", "zone")], "Values": Ms("Margin per kWh")}, "Margin per kWh, offer x zone",
            table_style([bg_rule(meas("Margin per kWh"), "#FCFCFB", SEQ["450"])], matrix=True))
    p.footer(SRC)
    out.append(p)
    # ---- 3 Churn
    p = Page("e1000000000000000003", "3 · Churn")
    p.header(f"SME Fixed churn rose from {pi['churn_before']:.2%} to {pi['churn_after']:.2%} a month after the 1 Mar 2026 price increase; the August drop is not churn",
             "Churn = contracts ending in the month / customers active in the month. Consumption dips (August, holidays) are seasonality.", "SIMULATED")
    y = kpi_row(p, [("Churn Rate", "Monthly churn rate"), ("Churned Customers", "Churned customers"), ("Active Customers", "Customer-months active")])
    (xa, wa), (xb, wb) = cols(2)
    p.chart("churnBySegment", "lineChart", xa, y, wa, BOT - y,
            {"Category": [C("Date", "month")], "Y": Ms("Churn Rate"), "Series": [C("Segment", "segment")]}, "Monthly churn rate by segment")
    p.chart("churnByOffer", "clusteredColumnChart", xb, y, wb, BOT - y,
            {"Category": [C("Offer", "offer")], "Y": Ms("Churn Rate"), "Series": [C("Date", "year")]}, "Churn rate by offer and year")
    p.footer(SRC)
    out.append(p)
    # ---- 4 Data quality & SQL
    p = Page("e1000000000000000004", "4 · Data quality & SQL")
    p.header(f"{f['checks']['fail']} of {f['checks']['total']} checks fail (silent meters, handled); the rebuilt monthly report runs "
             f"x{f['bench']['q1_monthly_report']['speedup']} faster with the same result",
             "Checks from sql/02_quality_checks.sql; benchmark = median of 5 runs (src/benchmark_sql.py); OMIE monthly average price (PUBLIC DATA).",
             "SIMULATED · PUBLIC DATA")
    (xa, wa), (xb, wb), (xc, wc) = cols(3)
    p.chart("checks", "tableEx", xa, TOP, wa, BOT - TOP, {"Values": [C("Quality Checks", c) for c in ["check_id", "status", "check_name", "value"]]},
            "Automated checks", table_style())
    p.chart("bench", "tableEx", xb, TOP, wb, BOT - TOP, {"Values": [C("SQL Benchmark", c) for c in ["query", "legacy_median_s", "optimized_median_s", "speedup"]]},
            "SQL: legacy vs rebuilt (seconds)", table_style())
    p.chart("omie", "lineChart", xc, TOP, wc, BOT - TOP, {"Category": [C("Date", "month")], "Y": Ms("OMIE Average EUR MWh")},
            "OMIE day-ahead price, monthly average (EUR/MWh)", {"dataPoint": [{"properties": {"fill": color(BLUE)}}]})
    p.footer("Market: OMIE (PUBLIC DATA, as published) · company: SIMULATED")
    out.append(p)
    return out


def write_pages(f):
    if PAGES.exists():
        shutil.rmtree(PAGES)
    PAGES.mkdir(parents=True)
    ps = pages(f)
    for pg in ps:
        pg.write()
    meta = {"$schema": PAGES_SCHEMA, "pageOrder": [pg.pid for pg in ps], "activePageName": ps[0].pid}
    (PAGES / "pages.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return ps


def measures_doc():
    lines = ["# Power BI measures", "", f"Model: `powerbi/{NAME}.SemanticModel` (TMDL), star schema: facts Margin, Churn, Market, Legacy KPIs;",
             "dimensions Date, Segment, Offer, Zone. Definitions follow `docs/kpi_dictionary.md`.", "",
             "| Measure | Folder | DAX |", "|---|---|---|"]
    for name, expr, fmt, folder in MEASURES:
        lines.append(f"| {name} | {folder} | `{expr.replace('|', '¦')}` |")
    lines += ["", "Data: `powerbi/data/*.csv`, exported by `src/build_powerbi.py` from the published marts (groups of 5+ customers).",
              "Set the `DataFolder` parameter to the full path of `powerbi/data/` in your clone, then refresh. No `.pbix` is stored in the repository."]
    (ROOT / "docs" / "powerbi_measures.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    f = json.loads((OUT / "findings.json").read_text(encoding="utf-8"))
    t = export()
    write_model(t)
    write_report_shell()
    ps = write_pages(f)
    measures_doc()
    print("Power BI project:", f"{len(t)} tables, {len(MEASURES)} measures, pages", [(p.name, len(p.visuals)) for p in ps])


if __name__ == "__main__":
    main()
