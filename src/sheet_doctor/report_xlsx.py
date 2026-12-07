"""Client-ready Excel workbook: Summary, Monthly trend, Variance, Issues + cleaned sheets."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.series import DataPoint
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .clean import RULES, CleanResult, fmt_value

INK, NAVY, SLATE, SAND, EMBER, PAPER, LINE = "0B1634", "1E3C6E", "8294A8", "EBAE7F", "E76C28", "F6F3EE", "E1D8C7"
HDR_FONT = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
HDR_FILL = PatternFill("solid", fgColor=NAVY)
FLAG_FILL = PatternFill("solid", fgColor="FBD9C4")
ACTION_FILL = {"fixed": PatternFill("solid", fgColor="E8EDF4"), "flagged": PatternFill("solid", fgColor="FBD9C4"),
               "removed": PatternFill("solid", fgColor="EFE6D3")}
THIN = Border(bottom=Side(style="thin", color=LINE))


def _header(ws, row, ncols, start=1):
    for c in range(start, start + ncols):
        cell = ws.cell(row=row, column=c)
        cell.font, cell.fill = HDR_FONT, HDR_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 22


def _widths(ws, widths: dict):
    for k, w in widths.items():
        ws.column_dimensions[k].width = w


def _title(ws, text, sub=None):
    ws["A1"] = text
    ws["A1"].font = Font(name="Calibri", bold=True, size=16, color=INK)
    if sub:
        ws["A2"] = sub
        ws["A2"].font = Font(name="Calibri", size=10, color=SLATE)
    ws.sheet_view.showGridLines = False


def _axes(ch):
    ch.x_axis.delete = False
    ch.y_axis.delete = False
    ch.legend = None


def _val(v):
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if hasattr(v, "item"):
        v = v.item()
    return None if (isinstance(v, float) and pd.isna(v)) or v is pd.NA else v


def _safe_title(name: str, used: set) -> str:
    base = re.sub(r"[\[\]\*\?/\\:]", "", f"{name} (clean)")[:31]
    t, n = base, 2
    while t in used:
        t = base[:28] + f" {n}"
        n += 1
    used.add(t)
    return t


def _table(ws, top, left, headers, rows, fmts=None):
    for j, h in enumerate(headers):
        ws.cell(row=top, column=left + j, value=h)
    _header(ws, top, len(headers), left)
    for i, r in enumerate(rows, start=1):
        for j, v in enumerate(r):
            c = ws.cell(row=top + i, column=left + j, value=_val(v))
            c.border = THIN
            if fmts and fmts[j]:
                c.number_format = fmts[j]
    return top + len(rows)


def write_workbook(res: CleanResult, analysis: dict, path: str | Path) -> Path:
    path = Path(path)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    cur = analysis.get("currency", "")
    money = f'"{cur}"#,##0' if cur else "#,##0"
    s = res.summary()

    _title(ws, f"Sheet Doctor report: {res.source}", "Figures are computed from the cleaned data. Rows flagged as outlier or total mismatch are held out of these figures; see the Issues sheet.")
    top = 4
    kp_rows = [("Rows read", s["rows_in"]), ("Rows in cleaned output", s["rows_out"]),
               ("Cells fixed automatically", s["fixed"]), ("Items flagged for review", s["flagged"]),
               ("Rows removed (duplicates / footers)", s["removed"])]
    if analysis.get("available"):
        k = analysis["kpis"]
        kp_rows += [("Total revenue", k["revenue"]), ("Transactions", k["transactions"]),
                    ("Average transaction value", k["avg_value"]),
                    ("Best month", f"{k['best_month']}  ({cur}{k['best_month_revenue']:,.0f})"),
                    ("Latest month vs previous", k["last_mom_pct"]),
                    ("Rows without a usable date/amount (excluded)", k["excluded_rows"]),
                    ("Outlier / total-mismatch rows held out until reviewed", k["held_rows"])]
    ws.cell(row=top, column=1, value="Key figures")
    ws.cell(row=top, column=2, value="Value")
    _header(ws, top, 2)
    for i, (a, b) in enumerate(kp_rows, start=1):
        ws.cell(row=top + i, column=1, value=a).border = THIN
        c = ws.cell(row=top + i, column=2, value=b)
        c.border, c.alignment = THIN, Alignment(horizontal="right")
        if a == "Total revenue" or a.startswith("Average"):
            c.number_format = money
        elif a.startswith("Latest month"):
            c.number_format = "+0.0%;-0.0%"
        elif isinstance(b, (int, float)):
            c.number_format = "#,##0"
    row = top + len(kp_rows) + 3

    # issues by rule
    counts = Counter((i["rule"], i["action"]) for i in res.issues)
    rule_rows = sorted(((r, RULES.get(r, ("", ""))[1], a, n) for (r, a), n in counts.items()), key=lambda x: -x[3])
    ws.cell(row=row - 1, column=1, value="Data quality: what was found").font = Font(bold=True, size=12, color=INK)
    end = _table(ws, row, 1, ["Rule", "What it means", "Action", "Count"], rule_rows, [None, None, None, "#,##0"])
    if rule_rows:
        ch = BarChart()
        ch.type, ch.title, ch.height, ch.width = "bar", "Issues by rule", 11, 16
        ch.add_data(Reference(ws, min_col=4, min_row=row, max_row=end), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=row + 1, max_row=end))
        ch.series[0].graphicalProperties.solidFill = NAVY
        ch.y_axis.majorGridlines = None
        ch.x_axis.tickLblSkip = 1
        ch.x_axis.scaling.orientation = "maxMin"
        _axes(ch)
        ws.add_chart(ch, "F4")
    row = end + 3
    if analysis.get("available"):
        for key, title, anchor_col in [("category", "Revenue by category", "F"), ("region", "Revenue by region", "F")]:
            t = analysis["by"].get(key)
            if t is None:
                continue
            ws.cell(row=row - 1, column=1, value=title).font = Font(bold=True, size=12, color=INK)
            end = _table(ws, row, 1, [t.columns[0], "Revenue", "Share"],
                         t[[t.columns[0], "revenue", "share"]].values.tolist(), [None, money, "0.0%"])
            ch = BarChart()
            ch.type, ch.title, ch.height, ch.width = "col", title, 8, 16
            ch.add_data(Reference(ws, min_col=2, min_row=row, max_row=end), titles_from_data=True)
            ch.set_categories(Reference(ws, min_col=1, min_row=row + 1, max_row=end))
            ch.series[0].graphicalProperties.solidFill = NAVY if key == "category" else SAND
            ch.y_axis.majorGridlines = None
            _axes(ch)
            ws.add_chart(ch, f"{anchor_col}{max(row - 1, 25 if key == 'category' else 42)}")
            row = max(end + 3, row + 16)
    _widths(ws, {"A": 46, "B": 54, "C": 11, "D": 10})

    if analysis.get("available"):
        m, v = analysis["monthly"], analysis["variance"]
        # Monthly trend
        wt = wb.create_sheet("Monthly trend")
        _title(wt, "Monthly trend", "Revenue, transactions and units per calendar month; 3-month average smooths seasonality.")
        wt.append([])
        hdr = ["Month", "Revenue", "Transactions", "Units", "3-month average"]
        wt.append(hdr)
        _header(wt, 4, 5)
        for _, r in m.iterrows():
            wt.append([r["label"], float(r["revenue"]), int(r["transactions"]), float(r["units"]), float(r["avg_3m"])])
        n = len(m)
        for rr in wt.iter_rows(min_row=5, max_row=4 + n):
            rr[1].number_format, rr[2].number_format, rr[3].number_format, rr[4].number_format = money, "#,##0", "#,##0", money
            for c in rr:
                c.border = THIN
        wt.freeze_panes = "A5"
        bar = BarChart()
        bar.type, bar.title, bar.height, bar.width = "col", "Monthly revenue", 9.5, 26
        bar.add_data(Reference(wt, min_col=2, min_row=4, max_row=4 + n), titles_from_data=True)
        bar.set_categories(Reference(wt, min_col=1, min_row=5, max_row=4 + n))
        bar.series[0].graphicalProperties.solidFill = NAVY
        bar.y_axis.majorGridlines = None
        line = LineChart()
        line.add_data(Reference(wt, min_col=5, min_row=4, max_row=4 + n), titles_from_data=True)
        line.series[0].graphicalProperties.line.solidFill = EMBER
        line.series[0].graphicalProperties.line.width = 28000
        line.series[0].smooth = False
        bar += line
        bar.x_axis.delete = bar.y_axis.delete = False
        bar.legend.position = "t"
        wt.add_chart(bar, "G4")
        _widths(wt, {"A": 12, "B": 16, "C": 14, "D": 10, "E": 17})

        # Variance
        wv = wb.create_sheet("Variance vs previous month")
        _title(wv, "Variance vs previous month", "Change = this month minus previous month. First month has no comparison.")
        wv.append([])
        wv.append(["Month", "Revenue", "Previous month", "Change", "Change %"])
        _header(wv, 4, 5)
        for _, r in v.iterrows():
            wv.append([r["label"], float(r["revenue"]), _val(r["previous"]), _val(r["change"]), _val(r["change_pct"])])
        for rr in wv.iter_rows(min_row=5, max_row=4 + n):
            rr[1].number_format, rr[2].number_format, rr[3].number_format, rr[4].number_format = money, money, f'+{money};-{money}', "+0.0%;-0.0%"
            for c in rr:
                c.border = THIN
            if isinstance(rr[3].value, (int, float)):
                rr[3].font = Font(color=NAVY if rr[3].value >= 0 else EMBER)
                rr[4].font = Font(color=NAVY if rr[3].value >= 0 else EMBER)
        wv.freeze_panes = "A5"
        ch = BarChart()
        ch.type, ch.title, ch.height, ch.width = "col", "Month-on-month change %", 9.5, 26
        ch.add_data(Reference(wv, min_col=5, min_row=4, max_row=4 + n), titles_from_data=True)
        ch.set_categories(Reference(wv, min_col=1, min_row=5, max_row=4 + n))
        ch.series[0].graphicalProperties.solidFill = NAVY
        ch.series[0].invertIfNegative = False
        for idx, val in enumerate(v["change_pct"].tolist()):
            if pd.notna(val) and val < 0:
                pt = DataPoint(idx=idx, invertIfNegative=False)
                pt.graphicalProperties.solidFill = EMBER
                pt.graphicalProperties.line.solidFill = EMBER
                ch.series[0].dPt.append(pt)
        ch.y_axis.number_format = "0%"
        ch.x_axis.tickLblPos = "low"
        ch.y_axis.majorGridlines = None
        _axes(ch)
        wv.add_chart(ch, "G4")
        _widths(wv, {"A": 12, "B": 16, "C": 16, "D": 16, "E": 12})

    # Issues
    wi = wb.create_sheet("Issues")
    heads = ["Sheet", "Row", "Column", "Original value", "New value", "Rule", "Action", "Note"]
    wi.append(heads)
    _header(wi, 1, len(heads))
    for i in res.issues:
        wi.append([i["sheet"], i["row"], i["column"], fmt_value(i["original"]), fmt_value(i["new"]),
                   i["rule"], i["action"], i["note"]])
    for rr in wi.iter_rows(min_row=2):
        rr[6].fill = ACTION_FILL.get(rr[6].value, PatternFill())
    wi.freeze_panes = "A2"
    wi.auto_filter.ref = f"A1:H{max(wi.max_row, 2)}"
    _widths(wi, {"A": 14, "B": 7, "C": 16, "D": 26, "E": 26, "F": 20, "G": 10, "H": 58})

    # Cleaned data
    used = set(wb.sheetnames)
    flagged: dict[tuple, bool] = {}
    for i in res.issues:
        if i["action"] == "flagged":
            flagged[(i["sheet"], i["row"], i["column"])] = True
    for sr in res.sheets:
        w = wb.create_sheet(_safe_title(sr.name, used))
        cols = list(sr.df.columns)
        w.append(cols)
        _header(w, 1, len(cols))
        rowpos = {}
        for k, rec in enumerate(sr.df.itertuples(index=False), start=2):
            w.append([_val(x) for x in rec])
            rowpos[int(rec[-1])] = k
        for j, c in enumerate(cols, start=1):
            kind = sr.kinds.get(c)
            role = next((r for r, nm in sr.roles.items() if nm == c), None)
            fmt = "yyyy-mm-dd" if kind == "date" else "#,##0" if role == "qty" else "#,##0.00" if kind == "number" else None
            if fmt:
                for rr in range(2, w.max_row + 1):
                    w.cell(row=rr, column=j).number_format = fmt
            longest = max([len(str(c))] + [len(fmt_value(x)) for x in sr.df[c].head(300)])
            w.column_dimensions[get_column_letter(j)].width = min(max(10, longest + 3), 38)
        for (sh, rn, col), _ in flagged.items():
            if sh == sr.name and rn in rowpos and col in cols:
                w.cell(row=rowpos[rn], column=cols.index(col) + 1).fill = FLAG_FILL
        w.freeze_panes = "A2"
        w.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(w.max_row, 2)}"
        w.sheet_properties.tabColor = NAVY
    for name, color in [("Summary", EMBER), ("Monthly trend", SAND), ("Variance vs previous month", SAND), ("Issues", SLATE)]:
        if name in wb.sheetnames:
            wb[name].sheet_properties.tabColor = color
    wb.save(path)
    return path











