"""Single-file HTML dashboard (inline CSS + hand-built SVG, no external scripts)."""
from __future__ import annotations

import datetime as dt
import html
import math

from .clean import RULES, CleanResult, fmt_value

INK, NAVY, SLATE, SAND, EMBER, PAPER, LINE = "#0B1634", "#1E3C6E", "#8294A8", "#EBAE7F", "#E76C28", "#F6F3EE", "#E1D8C7"

CSS = """
:root{--ink:#0B1634;--navy:#1E3C6E;--slate:#8294A8;--sand:#EBAE7F;--ember:#E76C28;--paper:#F6F3EE;--line:#E1D8C7}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font-family:Inter,"Segoe UI",system-ui,-apple-system,sans-serif;font-size:14px;line-height:1.5}
.wrap{max-width:1180px;margin:0 auto;padding:32px 28px 56px}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2px solid var(--ink);padding-bottom:14px;margin-bottom:24px}
h1{font-size:26px;letter-spacing:-.02em;margin:0;font-weight:700}
.sub{color:var(--slate);font-size:13px;margin-top:2px}
.tag{font-size:12px;color:var(--slate);text-align:right}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:22px}
.tile{background:#fff;border:1px solid var(--line);border-radius:6px;padding:14px 16px}
.tile .k{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--slate);font-weight:600}
.tile .v{font-size:26px;font-weight:700;letter-spacing:-.02em;margin-top:4px;font-variant-numeric:tabular-nums}
.tile .n{font-size:12px;color:var(--slate);margin-top:2px}
.up{color:var(--navy)}.down{color:var(--ember)}
.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:14px;margin-bottom:14px}
.card{background:#fff;border:1px solid var(--line);border-radius:6px;padding:16px 18px;min-width:0}
.card.wide{grid-column:1/-1}
.card h2{font-size:14px;margin:0 0 2px;font-weight:700}
.card p.d{font-size:12px;color:var(--slate);margin:0 0 10px}
svg{width:100%;height:auto;display:block}
svg text{font-family:Inter,"Segoe UI",system-ui,sans-serif;fill:var(--slate);font-size:11px}
svg text.lbl{fill:var(--ink)}
table{border-collapse:collapse;width:100%;font-size:12.5px}
th{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--slate);border-bottom:1px solid var(--ink);padding:6px 8px}
td{padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.pill{display:inline-block;font-size:11px;font-weight:600;padding:1px 8px;border-radius:99px}
.pill.fixed{background:#E8EDF4;color:var(--navy)}.pill.flagged{background:#FBD9C4;color:#A24512}.pill.removed{background:#EFE6D3;color:#6b5a3a}
.note{font-size:12px;color:var(--slate);margin-top:18px}
@media(max-width:860px){.tiles{grid-template-columns:repeat(2,1fr)}.grid{grid-template-columns:1fr}}
@media print{body{background:#fff}.wrap{padding:0}}
"""


def esc(s) -> str:
    return html.escape(str(s))


def compact(v: float, prefix: str = "") -> str:
    a = abs(v)
    for lim, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= lim:
            return f"{prefix}{v / lim:.2f}{suf}" if a < lim * 10 else f"{prefix}{v / lim:.1f}{suf}"
    return f"{prefix}{v:,.0f}"


def _nice(vmax: float) -> tuple[float, float]:
    if vmax <= 0:
        return 1, 1
    exp = 10 ** math.floor(math.log10(vmax))
    for m in (1, 2, 2.5, 5, 10):
        if vmax <= m * exp:
            return m * exp, m * exp / 4
    return 10 * exp, 2.5 * exp


def _month_label(s: str) -> str:
    y, m = s.split("-")
    return dt.date(int(y), int(m), 1).strftime("%b %y")


def revenue_chart(m, prefix) -> str:
    W, H, L, R, T, B = 1100, 300, 56, 12, 28, 34
    n = len(m)
    top, step = _nice(float(m["revenue"].max()))
    pw, ph = W - L - R, H - T - B
    bw = pw / n
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Monthly revenue">']
    t = 0.0
    while t <= top + 1e-9:
        y = T + ph - ph * t / top
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{LINE}" stroke-width="1"/>'
                   f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end">{compact(t, prefix)}</text>')
        t += step
    pts = []
    for i, r in enumerate(m.itertuples()):
        h = ph * r.revenue / top
        x = L + i * bw
        out.append(f'<rect x="{x + bw * .15:.1f}" y="{T + ph - h:.1f}" width="{bw * .7:.1f}" height="{h:.1f}" fill="{NAVY}" rx="2">'
                   f'<title>{r.label}: {prefix}{r.revenue:,.0f} ({int(r.transactions)} transactions)</title></rect>')
        pts.append(f"{x + bw / 2:.1f},{T + ph - ph * r.avg_3m / top:.1f}")
        if i % max(1, n // 12) == 0:
            out.append(f'<text x="{x + bw / 2:.1f}" y="{H - 12}" text-anchor="middle">{_month_label(r.label)}</text>')
    out.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{EMBER}" stroke-width="2.5" stroke-linejoin="round"/>')
    out.append(f'<rect x="{L}" y="0" width="10" height="10" fill="{NAVY}" rx="2"/><text x="{L + 16}" y="9">Monthly revenue</text>'
               f'<line x1="{L + 120}" x2="{L + 136}" y1="5" y2="5" stroke="{EMBER}" stroke-width="2.5"/><text x="{L + 142}" y="9">3-month average</text></svg>')
    return "".join(out)


def variance_chart(v) -> str:
    d = v.dropna(subset=["change_pct"])
    W, H, L, R, T, B = 540, 250, 44, 10, 12, 30
    if d.empty:
        return "<p class='d'>Not enough months.</p>"
    lim = max(abs(d["change_pct"]).max(), 0.05)
    top, step = _nice(lim)
    pw, ph = W - L - R, H - T - B
    zero = T + ph / 2
    bw = pw / len(d)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Month-on-month change">']
    for t in (-top, -top / 2, 0, top / 2, top):
        y = zero - (ph / 2) * t / top
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{INK if t == 0 else LINE}" stroke-width="1"/>'
                   f'<text x="{L - 6}" y="{y + 4:.1f}" text-anchor="end">{t * 100:+.0f}%</text>')
    for i, r in enumerate(d.itertuples()):
        h = (ph / 2) * abs(r.change_pct) / top
        y = zero - h if r.change_pct >= 0 else zero
        out.append(f'<rect x="{L + i * bw + bw * .15:.1f}" y="{y:.1f}" width="{bw * .7:.1f}" height="{max(h, 1):.1f}" '
                   f'fill="{NAVY if r.change_pct >= 0 else EMBER}" rx="1.5"><title>{r.label}: {r.change_pct * 100:+.1f}%</title></rect>')
        if i % max(1, len(d) // 6) == 0:
            out.append(f'<text x="{L + i * bw + bw / 2:.1f}" y="{H - 10}" text-anchor="middle">{_month_label(r.label)}</text>')
    return "".join(out) + "</svg>"


def hbars(items, prefix="", color=NAVY, value_fmt=None, colors=None) -> str:
    """items: [(label, value)]"""
    if not items:
        return "<p class='d'>No data.</p>"
    W, rowh, L = 540, 26, 150
    vmax = max(v for _, v in items) or 1
    H = rowh * len(items) + 6
    out = [f'<svg viewBox="0 0 {W} {H}">']
    for i, (lab, val) in enumerate(items):
        y = 3 + i * rowh
        w = (W - L - 118) * val / vmax
        txt = value_fmt(val) if value_fmt else compact(val, prefix)
        c = SLATE if lab == "Needs review" else (colors[i] if colors else color)
        lab_s = lab if len(lab) <= 24 else lab[:23] + "…"
        out.append(f'<text class="lbl" x="{L - 8}" y="{y + 15}" text-anchor="end">{esc(lab_s)}</text>'
                   f'<rect x="{L}" y="{y + 4}" width="{max(w, 1.5):.1f}" height="{rowh - 10}" fill="{c}" rx="2"><title>{esc(lab)}: {txt}</title></rect>'
                   f'<text x="{L + max(w, 1.5) + 6:.1f}" y="{y + 15}">{txt}</text>')
    return "".join(out) + "</svg>"


def tile(k, v, n="", cls=""):
    return f'<div class="tile"><div class="k">{esc(k)}</div><div class="v {cls}">{v}</div><div class="n">{n}</div></div>'


def render_dashboard(res: CleanResult, a: dict, source: str | None = None) -> str:
    s = res.summary()
    prefix = a.get("currency", "") if a.get("available") else ""
    tiles = []
    if a.get("available"):
        k = a["kpis"]
        mom = k["last_mom_pct"]
        tiles += [tile("Total revenue", compact(k["revenue"], prefix), f"{k['first']} to {k['last']}"),
                  tile("Transactions", f"{k['transactions']:,}", f"avg {prefix}{k['avg_value']:,.0f} each"),
                  tile("Best month", _month_label(k["best_month"]), compact(k["best_month_revenue"], prefix)),
                  tile("Latest month vs prior", "n/a" if mom is None else f"{mom * 100:+.1f}%", k["last"],
                       "" if mom is None else ("up" if mom >= 0 else "down"))]
    tiles += [tile("Rows cleaned", f"{s['rows_out']:,}", f"of {s['rows_in']:,} read"),
              tile("Fixed automatically", f"{s['fixed']:,}", "logged cell by cell"),
              tile("Flagged for review", f"{s['flagged']:,}", "not guessed, left for you", "down" if s["flagged"] else ""),
              tile("Rows removed", f"{s['removed']:,}", "duplicates and footers")]

    cards = []
    if a.get("available"):
        cards.append(f'<div class="card wide"><h2>Monthly revenue</h2><p class="d">Bars: revenue per month. Line: 3-month average.</p>{revenue_chart(a["monthly"], prefix)}</div>')
        cards.append(f'<div class="card"><h2>Month-on-month change</h2><p class="d">Navy: growth. Ember: decline.</p>{variance_chart(a["variance"])}</div>')
        by = a["by"]
        if "category" in by:
            t = by["category"]
            cards.append(f'<div class="card"><h2>Revenue by category</h2><p class="d">Share of total revenue.</p>'
                         + hbars(list(zip(t.iloc[:, 0], t["revenue"])), prefix, NAVY,
                                 lambda v, tot=t["revenue"].sum(): f"{compact(v, prefix)}  ({v / tot * 100:.0f}%)") + "</div>")
        if "region" in by:
            t = by["region"]
            cards.append(f'<div class="card"><h2>Revenue by region</h2><p class="d">Where the money comes from.</p>'
                         + hbars(list(zip(t.iloc[:, 0], t["revenue"])), prefix, SAND,
                                 lambda v, tot=t["revenue"].sum(): f"{compact(v, prefix)}  ({v / tot * 100:.0f}%)") + "</div>")
        if "customer" in by:
            t = by["customer"]
            cards.append(f'<div class="card"><h2>Top customers</h2><p class="d">Top 10 by revenue.</p>'
                         + hbars(list(zip(t.iloc[:, 0], t["revenue"])), prefix, NAVY) + "</div>")
    # data quality
    rules = sorted(s["by_rule"].items(), key=lambda x: -x[1])
    colors = [{"fixed": NAVY, "flagged": EMBER, "removed": SAND}[RULES.get(r, ("fixed",))[0]] for r, _ in rules]
    cards.append('<div class="card"><h2>What was wrong</h2><p class="d">Issues found by rule. Navy: fixed. Ember: flagged. Sand: row removed.</p>'
                 + hbars(rules, "", NAVY, lambda v: f"{v:,}", colors) + "</div>")
    tot = max(s["fixed"] + s["flagged"] + s["removed"], 1)
    segs, x = [], 0.0
    for lab, n_, col in (("Fixed", s["fixed"], NAVY), ("Flagged", s["flagged"], EMBER), ("Removed", s["removed"], SAND)):
        w_ = 500 * n_ / tot
        segs.append(f'<rect x="{x:.1f}" y="0" width="{w_:.1f}" height="22" fill="{col}"><title>{lab}: {n_:,}</title></rect>')
        x += w_
    cards.append(
        '<div class="card"><h2>How each item was handled</h2><p class="d">Every one of these is a row in the issue log.</p>'
        f'<svg viewBox="0 0 500 22" style="margin:6px 0 14px;border-radius:3px">{"".join(segs)}</svg>'
        f'<table><tr><td><span class="pill fixed">Fixed</span></td><td class="num">{s["fixed"]:,}</td><td>Only when the rule is unambiguous: text dates and numbers, digit grouping, spaces, spelling variants.</td></tr>'
        f'<tr><td><span class="pill flagged">Flagged</span></td><td class="num">{s["flagged"]:,}</td><td>Left as found and listed for review: blanks, outliers, totals that do not add up, impossible dates.</td></tr>'
        f'<tr><td><span class="pill removed">Removed</span></td><td class="num">{s["removed"]:,}</td><td>Repeated rows and footer totals. The original rows stay in the source file.</td></tr></table></div>')
    flagged = [i for i in res.issues if i["action"] == "flagged"]
    order = {"duplicate_conflict": 0, "total_mismatch": 1, "outlier": 2, "negative_qty": 3, "invalid_date": 4}
    flagged.sort(key=lambda i: (order.get(i["rule"], 9), i["sheet"], i["row"]))
    rows = "".join(
        f"<tr><td>{esc(i['sheet'])}</td><td class='num'>{i['row']}</td><td>{esc(i['column'])}</td>"
        f"<td>{esc(fmt_value(i['original']))}</td><td>{esc(i['rule'])}</td><td>{esc(i['note'])}</td></tr>"
        for i in flagged[:14])
    cards.append('<div class="card wide"><h2>Needs a human look</h2><p class="d">'
                 f'{len(flagged):,} items were flagged rather than changed. First 14 shown; the full list is on the Issues sheet of the workbook.</p>'
                 '<table><tr><th>Sheet</th><th>Row</th><th>Column</th><th>Value</th><th>Rule</th><th>Why</th></tr>'
                 + rows + "</table></div>")
    ex = a.get("excluded", 0)
    foot = (f"Revenue figures use cleaned values. Values flagged as possible spelling variants are grouped as Needs review. {a.get('held', 0):,} row(s) flagged as outlier or total mismatch are held out until reviewed, "
            f"and {ex:,} row(s) without a usable date or amount are excluded. Row numbers refer to the original spreadsheet.")
    title = esc(source or res.source)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Sheet Doctor: {title}</title>'
            '<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel="stylesheet">'
            f'<style>{CSS}</style></head><body><div class="wrap"><header><div><h1>{title}</h1>'
            f'<div class="sub">Cleaned and summarised by Sheet Doctor</div></div>'
            f'<div class="tag">Generated {dt.date.today():%d %b %Y}<br>{len(res.sheets)} sheet(s) &middot; {s["rows_in"]:,} rows read</div></header>'
            f'<div class="tiles">{"".join(tiles)}</div><div class="grid">{"".join(cards)}</div>'
            f'<p class="note">{foot}</p></div></body></html>')







