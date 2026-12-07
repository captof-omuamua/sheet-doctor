"""Synthetic messy workbook with a ground-truth file of every planted issue.

Two sheets (Orders, Invoices). Each planted issue is recorded with sheet, Excel row, column,
type and the true value, so the cleaning engine can be scored honestly.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import random
from pathlib import Path

CATALOG = {
    "Electronics": [("Laptop Pro 14", 52000), ("Wireless Mouse", 750), ("Monitor 24in", 11500), ("USB-C Hub", 1800), ("Headphones", 3200)],
    "Furniture": [("Office Chair", 6800), ("Standing Desk", 18500), ("Bookshelf", 4200), ("Filing Cabinet", 5600)],
    "Stationery": [("A4 Paper Ream", 320), ("Gel Pen Box", 150), ("Notebook Pack", 480), ("Whiteboard", 1250)],
    "Appliances": [("Air Purifier", 9800), ("Water Dispenser", 7400), ("Microwave Oven", 8900)],
    "Software": [("Accounting Suite", 14000), ("Antivirus 1yr", 1200), ("Cloud Backup", 2400)],
}
CAT_W = {"Electronics": 0.30, "Furniture": 0.18, "Stationery": 0.25, "Appliances": 0.14, "Software": 0.13}
REGIONS = {"North": 0.22, "South": 0.28, "East": 0.17, "West": 0.25, "Central": 0.08}
STATUSES = {"Paid": 0.62, "Pending": 0.20, "Overdue": 0.12, "Cancelled": 0.06}
FIRST = ["Sharma", "Iyer", "Banerjee", "Kapoor", "Reddy", "Nair", "Gupta", "Verma", "Mehta", "Joshi", "Patel", "Singh"]
SUFFIX = ["Traders", "Enterprises", "Solutions", "Industries", "Associates"]
START, END = dt.date(2023, 1, 1), dt.date(2024, 12, 31)

ORDERS_HEADERS = {"id": "Order ID", "date": "Order Date", "customer": "Customer", "region": "Region",
                  "category": "Category", "product": "Product", "qty": "Qty", "price": "Unit Price", "total": "Total"}
ORDERS_MESSY = {"date": "Order Date ", "customer": " Customer", "price": "Unit  Price"}
INV_HEADERS = {"id": "Invoice No", "date": "Inv Date", "customer": "Client", "region": "Region",
               "category": "Category", "product": "Product", "qty": "Quantity", "price": "Rate",
               "total": "Amount", "status": "Status"}
INV_MESSY = {}

CELL_TYPES = ["whitespace", "number_as_text", "currency_symbol", "thousands_format", "european_number", "date_format",
              "invalid_date", "category_variant", "missing_value", "negative_qty", "total_mismatch", "outlier"]
ROW_TYPES = ["duplicate_exact", "duplicate_near", "duplicate_conflict", "junk_row"]


# ---------------------------------------------------------------- formatting helpers
def fmt_indian(x: float) -> str:
    ip, fp = f"{x:.2f}".split(".")
    if len(ip) > 3:
        head, tail, parts = ip[:-3], ip[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        parts.insert(0, head)
        ip = ",".join(parts) + "," + tail
    return f"{ip}.{fp}"


def fmt_us(x: float) -> str:
    return f"{x:,.2f}"


def date_text(d: dt.date, rng: random.Random) -> str:
    f = rng.choices(["%d/%m/%Y", "%d-%b-%Y", "%b %d, %Y", "%d %B %Y", "%d/%m/%y"], weights=[36, 24, 18, 14, 8])[0]
    return d.strftime(f)


def make_customers(rng):
    names = [f"{a} {b}" + (" Pvt Ltd" if rng.random() < 0.35 else "") for a in FIRST for b in SUFFIX]
    return names


def weighted_dates(rng, n):
    days = [START + dt.timedelta(i) for i in range((END - START).days + 1)]
    w = []
    for d in days:
        m = (d.year - 2023) * 12 + d.month - 1
        seas = 1.35 if d.month in (10, 11, 12) else (0.85 if d.month in (2, 6) else 1.0)
        w.append((1 + 0.025 * m) * seas * (0.6 if d.weekday() == 6 else 1.0))
    return rng.choices(days, weights=w, k=n)


def typo(s: str, rng) -> str | None:
    idx = [i for i in range(1, len(s) - 1) if s[i].isalpha()]
    if len(s) < 4 or not idx:
        return None
    i = rng.choice(idx)
    return s[:i] + s[i + 1:]


# ---------------------------------------------------------------- one sheet
def build_sheet(rng, n_total, headers, prefix, status=False, junk_footer=False):
    n_ex, n_near, n_conf = round(n_total * 0.018), round(n_total * 0.012), round(n_total * 0.008)
    B = n_total - n_ex - n_near - n_conf
    custs = make_customers(rng)
    dates = weighted_dates(rng, B)
    rows = []
    for i in range(B):
        cat = rng.choices(list(CAT_W), weights=list(CAT_W.values()))[0]
        prod, base = rng.choice(CATALOG[cat])
        qty = rng.randint(1, 6) if base >= 5000 else rng.randint(1, 25) if base >= 1000 else rng.randint(5, 60)
        price = round(base * rng.uniform(0.95, 1.05), 2)
        v = {"id": f"{prefix}{10001 + i}", "date": dates[i], "customer": rng.choice(custs),
             "region": rng.choices(list(REGIONS), weights=list(REGIONS.values()))[0],
             "category": cat, "product": prod, "qty": qty, "price": price, "total": round(qty * price, 2)}
        if status:
            v["status"] = rng.choices(list(STATUSES), weights=list(STATUSES.values()))[0]
        rows.append({"v": v, "t": {}, "row_issue": None, "sem": False, "dupsrc": False, "used": set()})
    for r in rng.sample(rows, round(B * 0.015)):  # legitimate bulk orders (NOT planted issues)
        if r["v"]["price"] < 1000:
            r["v"]["qty"] = rng.randint(90, 150)
            r["v"]["total"] = round(r["v"]["qty"] * r["v"]["price"], 2)
    pool = list(range(B))
    rng.shuffle(pool)
    src = pool[: n_ex + n_near + n_conf]
    for i in src:
        rows[i]["dupsrc"] = True
    elig = [i for i in pool[len(src):]]
    roles_all = [r for r in headers]

    def add(row, role, typ, truth):
        row["t"].setdefault(role, []).append((typ, truth))

    def take(k, cand):
        k = min(k, len(cand))
        return rng.sample(cand, k)

    # --- semantic issues (row level values stay internally consistent)
    for i in take(round(B * 0.010), elig):
        r = rows[i]
        r["v"]["qty"] = -r["v"]["qty"]
        r["v"]["total"] = round(-r["v"]["total"], 2)
        r["sem"] = True
        add(r, "qty", "negative_qty", None)
    free = [i for i in elig if not rows[i]["sem"]]
    for i in take(round(B * 0.008), free):
        r = rows[i]
        if rng.random() < 0.5:
            r["v"]["price"] = round(r["v"]["price"] * rng.uniform(2.2, 40), 2)
            add(r, "price", "outlier", None)
        else:
            r["v"]["qty"] = rng.randint(100, 1500)
            add(r, "qty", "outlier", None)
        r["v"]["total"] = round(r["v"]["qty"] * r["v"]["price"], 2)
        r["sem"] = True
    free = [i for i in elig if not rows[i]["sem"]]
    for i in take(round(B * 0.015), free):
        r = rows[i]
        f = rng.uniform(1.06, 1.45) if rng.random() < 0.5 else rng.uniform(0.55, 0.94)
        r["v"]["total"] = round(r["v"]["total"] * f, 2)
        r["sem"] = True
        add(r, "total", "total_mismatch", None)
    clean_pool = [i for i in elig if not rows[i]["sem"]]
    numrole = {"qty", "price", "total"}

    def cells(role, rate, pool_, typ_ok=None):
        cand = [i for i in pool_ if role not in rows[i]["used"] and (typ_ok is None or typ_ok(rows[i]))]
        got = take(round(B * rate), cand)
        for i in got:
            rows[i]["used"].add(role)
        return got

    # --- missing values
    for role, rate in [("customer", 0.012), ("region", 0.008), ("date", 0.010), ("id", 0.003),
                       ("qty", 0.012), ("price", 0.012), ("total", 0.015)]:
        pool_ = clean_pool if role in numrole else elig
        ok = (lambda r: not (r["used"] & numrole)) if role in numrole else None
        for i in cells(role, rate, pool_, ok):
            r = rows[i]
            truth = r["v"]["total"] if role == "total" else None
            add(r, role, "missing_value", truth)
            r["v"][role] = rng.choice([None, None, "", "N/A", "-", "null", "n/a", "NA"] + (["TBD", "TBD"] if role in ("customer", "region") else []))
    # --- number formats
    for role, rate in [("qty", 0.04), ("price", 0.04), ("total", 0.04)]:
        for i in cells(role, rate, clean_pool):
            r = rows[i]
            val = r["v"][role]
            add(r, role, "number_as_text", float(val))
            r["v"][role] = str(val) if role == "qty" else f"{val:.2f}"
    for role, rate in [("price", 0.035), ("total", 0.02)]:
        for i in cells(role, rate, clean_pool):
            r = rows[i]
            val = r["v"][role]
            add(r, role, "currency_symbol", float(val))
            r["v"][role] = rng.choice(["₹", "Rs. ", "INR "]) + f"{val:.2f}"
    for role, rate in [("price", 0.12), ("total", 0.05)]:
        for i in cells(role, rate, clean_pool, lambda r, role=role: r["v"][role] >= 1000):
            r = rows[i]
            val = r["v"][role]
            add(r, role, "thousands_format", float(val))
            r["v"][role] = fmt_indian(val) if rng.random() < 0.5 else fmt_us(val)
    for role, rate in [("price", 0.01), ("total", 0.006)]:
        for i in cells(role, rate, clean_pool, lambda r, role=role: r["v"][role] >= 1000):
            r = rows[i]
            val = r["v"][role]
            add(r, role, "european_number", None)
            r["v"][role] = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    # --- dates
    for i in cells("date", 0.27, elig):
        r = rows[i]
        add(r, "date", "date_format", r["v"]["date"].isoformat())
        r["v"]["date"] = date_text(r["v"]["date"], rng)
    for i in cells("date", 0.004, elig):
        r = rows[i]
        add(r, "date", "invalid_date", None)
        r["v"]["date"] = rng.choice(["31/04/2024", "30/02/2023", "29/02/2023", "31/06/2024", "31/11/2023"])
    # --- categorical variants + whitespace
    for role, rate in [("category", 0.04), ("region", 0.04), ("customer", 0.04), ("product", 0.025)] + \
                      ([("status", 0.04)] if status else []):
        for i in cells(role, rate, elig):
            r = rows[i]
            val = r["v"][role]
            kinds = ["upper", "lower", "typo"] + (["punct"] if "Pvt Ltd" in val else [])
            k = rng.choice(kinds)
            nv = {"upper": val.upper(), "lower": val.lower(), "typo": typo(val, rng),
                  "punct": val.replace("Pvt Ltd", "Pvt. Ltd.")}[k]
            if nv is None or nv == val:
                nv = val.upper()
            add(r, role, "category_variant", val)
            r["v"][role] = nv
    for role, rate in [("id", 0.02), ("customer", 0.03), ("region", 0.03), ("category", 0.03), ("product", 0.03)]:
        for i in cells(role, rate, elig):
            r = rows[i]
            val = r["v"][role]
            add(r, role, "whitespace", val)
            r["v"][role] = rng.choice([" " + val, val + " ", val + "  ", "  " + val + " ", val.replace(" ", "  ", 1) if " " in val else " " + val])

    # --- duplicates (rows copied from untouched source rows)
    ex, near, conf = src[:n_ex], src[n_ex:n_ex + n_near], src[n_ex + n_near:]
    extra = []
    for i in ex:
        extra.append((i + rng.uniform(1, 150), {"v": dict(rows[i]["v"]), "t": {}, "row_issue": "duplicate_exact"}))
    for i in near:
        r = {"v": dict(rows[i]["v"]), "t": {}, "row_issue": "duplicate_near", "used": set()}
        opts = ["customer_ws", "cat_upper", "date_text", "qty_text"]
        for o in rng.sample(opts, rng.choice([1, 2])):
            v = r["v"]
            if o == "customer_ws":
                add(r, "customer", "whitespace", v["customer"])
                v["customer"] = v["customer"] + " "
            elif o == "cat_upper":
                add(r, "category", "category_variant", v["category"])
                v["category"] = v["category"].upper()
            elif o == "date_text":
                add(r, "date", "date_format", v["date"].isoformat())
                v["date"] = date_text(v["date"], rng)
            else:
                add(r, "qty", "number_as_text", float(v["qty"]))
                v["qty"] = str(v["qty"])
        extra.append((i + rng.uniform(1, 150), r))
    for i in conf:
        v = dict(rows[i]["v"])
        v["qty"] = v["qty"] + rng.randint(1, 5)
        v["total"] = round(v["qty"] * v["price"], 2)
        extra.append((i + rng.uniform(1, 150), {"v": v, "t": {}, "row_issue": "duplicate_conflict"}))
    order = [(float(i), r) for i, r in enumerate(rows)] + extra
    order.sort(key=lambda x: x[0])
    return [r for _, r in order]


def assemble(rng, name, rows, headers, messy, title_rows, footer, blank_every):
    """Place rows on the sheet grid. Returns (grid list-of-lists, truth records, header row number)."""
    cols = list(headers)
    grid: list[list] = []
    for t in title_rows:
        grid.append([t] + [None] * (len(cols) - 1))
    if title_rows:
        grid.append([None] * len(cols))
    hdr_row = len(grid) + 1
    grid.append([messy.get(c, headers[c]) for c in cols])
    truth_cells, truth_rows = [], []
    blanks_left = blank_every
    for k, r in enumerate(rows):
        if blank_every and k and k % blank_every == 0 and blanks_left:
            grid.append([None] * len(cols))
            blanks_left -= 1
        grid.append([r["v"].get(c) for c in cols])
        rn = len(grid)
        if r["row_issue"]:
            truth_rows.append({"sheet": name, "row": rn, "type": r["row_issue"]})
        for role, lst in r["t"].items():
            for typ, truth in lst:
                truth_cells.append({"sheet": name, "row": rn, "column": headers[role], "type": typ, "truth": truth})
    if footer:
        tot = sum(abs(r["v"]["total"]) for r in rows if isinstance(r["v"].get("total"), (int, float)))
        row = [None] * len(cols)
        row[0], row[cols.index("total")] = "Grand Total", round(tot, 2)
        grid.append(row)
        truth_rows.append({"sheet": name, "row": len(grid), "type": "junk_row"})
    return grid, truth_cells, truth_rows, hdr_row


def generate(out_dir: str | Path, n_orders: int = 3300, n_invoices: int = 1700, seed: int = 42) -> dict:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    o_rows = build_sheet(rng, n_orders, ORDERS_HEADERS, "ORD-")
    i_rows = build_sheet(rng, n_invoices, INV_HEADERS, "INV-", status=True)
    g1, c1, r1, _ = assemble(rng, "Orders", o_rows, ORDERS_HEADERS, ORDERS_MESSY, [], False, 0)
    g2, c2, r2, _ = assemble(rng, "Invoices", i_rows, INV_HEADERS, INV_MESSY,
                             ["Invoice Register - FY 2023-24 (DRAFT)", "Exported from legacy billing system"],
                             True, 280)
    wb = Workbook()
    for k, (name, grid, hdr) in enumerate([("Orders", g1, 1), ("Invoices", g2, 4)]):
        ws = wb.active if k == 0 else wb.create_sheet()
        ws.title = name
        for row in grid:
            ws.append(row)
        for c in ws[hdr]:
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=hdr + 1):
            for c in row:
                if isinstance(c.value, dt.date):
                    c.number_format = "yyyy-mm-dd"
    xlsx = out / "messy_sales.xlsx"
    wb.save(xlsx)
    with open(out / "messy_orders.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        for row in g1:
            w.writerow(["" if v is None else (v.isoformat() if isinstance(v, dt.date) else v) for v in row])
    truth = {"seed": seed, "file": xlsx.name, "cells": c1 + c2, "rows": r1 + r2,
             "data_rows": {"Orders": len(o_rows), "Invoices": len(i_rows)}}
    (out / "ground_truth.json").write_text(json.dumps(truth, indent=1, default=str), encoding="utf-8")
    return truth


if __name__ == "__main__":
    import sys
    t = generate(sys.argv[1] if len(sys.argv) > 1 else "data")
    print(t["data_rows"], len(t["cells"]), len(t["rows"]))

