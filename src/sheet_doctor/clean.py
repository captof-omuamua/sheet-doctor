"""Cleaning engine.

Principle: fix only what is unambiguous, flag everything else, log both.
Every touched cell becomes one record in the issue log:
    sheet, row (original spreadsheet row), column, original, new, rule, action, note
"""
from __future__ import annotations

import csv
import datetime as dt
import difflib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------- rules
# rule -> (default action, description)
RULES: dict[str, tuple[str, str]] = {
    "whitespace": ("fixed", "Leading, trailing or repeated spaces removed"),
    "number_as_text": ("fixed", "Number stored as text converted to a real number"),
    "currency_symbol": ("fixed", "Currency symbol or code stripped from an amount"),
    "thousands_format": ("fixed", "Indian (1,00,000) or US (100,000) digit grouping parsed"),
    "date_format": ("fixed", "Text date converted to a real date"),
    "category_variant": ("fixed", "Casing / spelling variant mapped to the dominant spelling"),
    "missing_value": ("flagged", "Blank or placeholder (N/A, -, null) value; total re-derived when qty x price exist"),
    "invalid_date": ("flagged", "Date that does not exist or cannot be read"),
    "date_ambiguous": ("flagged", "dd/mm vs mm/dd cannot be decided from the column"),
    "unparseable_number": ("flagged", "Value in a numeric column that is not a number"),
    "category_ambiguous": ("flagged", "Possible spelling variant, not frequent enough to merge safely"),
    "negative_qty": ("flagged", "Negative quantity (return or sign error?)"),
    "total_mismatch": ("flagged", "Total differs from quantity x unit price"),
    "outlier": ("flagged", "Value far outside the normal range for its product/category"),
    "duplicate_exact": ("removed", "Row identical to an earlier row"),
    "duplicate_near": ("removed", "Row identical to an earlier row after cleaning"),
    "duplicate_conflict": ("flagged", "Same ID as an earlier row but different values"),
    "junk_row": ("removed", "Footer / total row that is not a record"),
    "header_clean": ("fixed", "Header text tidied"),
}

NUMERIC_ROLES = {"qty", "price", "total"}
DIM_ROLES = {"customer", "region", "category", "product", "status"}
_NULLS = {"n/a", "na", "null", "none", "nil", "-", "--", "nan", "#n/a", "missing", "?", "not available", "tbd", "unknown", "not specified"}
_WS = re.compile(r"\s+")


# --------------------------------------------------------------------------- helpers
def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, float) and math.isnan(v))


def fmt_value(v) -> str:
    """Display form of a cell value for logs/exports."""
    if v is None:
        return ""
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        if (v.hour, v.minute, v.second) == (0, 0, 0):
            return v.strftime("%Y-%m-%d")
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, (float, np.floating)):
        if math.isnan(v):
            return ""
        return str(int(v)) if float(v).is_integer() else f"{v:.2f}"
    return str(v)


def norm_key(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(header).lower()).strip("_")


def role_by_name(key: str) -> str | None:
    if re.search(r"(^|_)(id|no|num|number|ref|code)$", key):
        return "id"
    if "date" in key:
        return "date"
    if key in {"qty", "quantity", "units", "nos", "pcs", "qty_ordered", "quantity_ordered"}:
        return "qty"
    if re.search(r"price|rate|mrp", key):
        return "price"
    if re.search(r"(^|_)(total|amount|amt|revenue|value|sales)($|_)", key):
        return "total"
    if re.search(r"customer|client|cust|buyer", key):
        return "customer"
    if re.search(r"region|zone|territory", key):
        return "region"
    if re.search(r"category|segment|department", key):
        return "category"
    if re.search(r"product|item|sku", key):
        return "product"
    if key == "status":
        return "status"
    return None


# --------------------------------------------------------------------------- numbers
_SYM = r"(?:₹|\$|€|£|rs\.?|inr|usd|eur)"
_SYM_EDGE = re.compile(rf"^\s*{_SYM}\s*|\s*{_SYM}\s*$", re.I)
_PLAIN = re.compile(r"^\d+(\.\d+)?$|^\.\d+$")
_US = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")
_IN = re.compile(r"^\d{1,2}(,\d{2})+,\d{3}(\.\d+)?$")


def parse_number(s: str):
    """Parse a text number. Returns (value, rule, note); value None when not a number."""
    t = s.strip()
    neg = False
    if len(t) > 2 and t[0] == "(" and t[-1] == ")":
        neg, t = True, t[1:-1].strip()
    stripped = _SYM_EDGE.sub("", t)
    had_symbol = stripped != t
    t = stripped.strip()
    if t and t[0] in "+-":
        neg ^= t[0] == "-"
        t = t[1:].strip()
    note = ""
    if _PLAIN.match(t):
        val = float(t)
    elif _US.match(t):
        val, note = float(t.replace(",", "")), "US digit grouping (100,000)"
    elif _IN.match(t):
        val, note = float(t.replace(",", "")), "Indian digit grouping (1,00,000)"
    else:
        return None, None, ""
    if neg:
        val = -val
    if had_symbol:
        sym = re.search(_SYM, s, re.I)
        return val, "currency_symbol", f"symbol '{sym.group(0).strip()}' removed" + (f"; {note}" if note else "")
    if note:
        return val, "thousands_format", note
    return val, "number_as_text", "text -> number"


# --------------------------------------------------------------------------- dates
_DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
                 "%d-%B-%Y", "%b %d %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d-%b-%y", "%d %b %y"]
_NUMDATE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$")


def parse_date_text(s: str, dayfirst: bool | None):
    """Returns (date|None, status) with status in ok / ambiguous / invalid."""
    t = s.strip()
    m = _NUMDATE.match(t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if a > 12 and b > 12:
            return None, "invalid"
        if a > 12:
            d, mo = a, b
        elif b > 12:
            mo, d = a, b
        elif a == b or dayfirst is True:
            d, mo = a, b
        elif dayfirst is False:
            mo, d = a, b
        else:
            return None, "ambiguous"
        try:
            return dt.date(y, mo, d), "ok"
        except ValueError:
            return None, "invalid"
    for f in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(t, f).date(), "ok"
        except ValueError:
            continue
    # a well-formed shape with impossible values (e.g. 2024-02-30) is invalid, anything else too
    return None, "invalid"


def _looks_date(s: str) -> bool:
    return parse_date_text(s, None)[1] in ("ok", "ambiguous") and bool(re.search(r"\D", s.strip()))


def _excel_serial(v) -> dt.date | None:
    if 20000 <= v <= 80000:
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(v))
    return None


# --------------------------------------------------------------------------- categories
def _ckey(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def build_canon_map(counts: Counter, min_len: int = 3, ratio: float = 0.85, dominance: float = 0.05):
    """Map raw category strings to a canonical spelling.

    Returns (mapping raw->canonical, kinds raw->'case'|'spelling', ambiguous raw->nearest canonical)
    - same letters ignoring case/punctuation  -> always merged to the most common form
    - near-identical spelling (ratio >= 0.85, same digits) -> merged only when the variant is
      <= 5% as frequent as the canonical value; otherwise left alone (flagged if it is rare).
    """
    groups: dict[str, list[tuple[str, int]]] = {}
    for v, c in counts.items():
        groups.setdefault(_ckey(v), []).append((v, c))
    best: dict[str, str] = {}
    total: dict[str, int] = {}
    for k, forms in groups.items():
        forms.sort(key=lambda x: (-x[1], x[0] == x[0].upper() or x[0] == x[0].lower(), x[0]))
        best[k] = forms[0][0]
        total[k] = sum(c for _, c in forms)
    mapping: dict[str, str] = {}
    kinds: dict[str, str] = {}
    ambiguous: dict[str, str] = {}
    canon_keys: list[str] = []
    for k in sorted(groups, key=lambda x: (-total[x], x)):
        target = k
        if len(k) >= min_len:
            cands = []
            for ck in canon_keys:
                if re.sub(r"\D", "", ck) != re.sub(r"\D", "", k):
                    continue
                r = difflib.SequenceMatcher(None, k, ck).ratio()
                if r >= ratio:
                    cands.append((r, ck))
            if cands:
                cands.sort(reverse=True)
                ck = cands[0][1]
                tie = len(cands) > 1 and cands[0][0] - cands[1][0] < 0.03   # equally close to two values: do not guess
                if tie:
                    if total[k] < 5:
                        for raw, _ in groups[k]:
                            ambiguous[raw] = best[ck]
                elif total[k] <= dominance * total[ck]:
                    target = ck
                elif total[k] < 5:
                    for raw, _ in groups[k]:
                        ambiguous[raw] = best[ck]
        if target == k:
            canon_keys.append(k)
        for raw, _ in groups[k]:
            mapping[raw] = best[target]
            if raw != best[target]:
                kinds[raw] = "spelling" if target != k else "case/punctuation"
    for raw in ambiguous:  # ambiguous values stay untouched
        mapping[raw] = raw
        kinds.pop(raw, None)
    return mapping, kinds, ambiguous


# --------------------------------------------------------------------------- reading
def read_workbook_rows(path: str | Path) -> dict[str, list[tuple[int, list]]]:
    """Return {sheet: [(excel_row_number, [cell values])]} for .xlsx or .csv."""
    path = Path(path)
    if path.suffix.lower() in (".csv", ".txt", ".tsv"):
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        delim = "\t" if path.suffix.lower() == ".tsv" else (csv.Sniffer().sniff(text[:4096], ",;\t|").delimiter
                                                            if text else ",")
        rows = [(i + 1, [c if c != "" else None for c in r]) for i, r in enumerate(csv.reader(text.splitlines(), delimiter=delim))]
        return {path.stem: rows}
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    out = {}
    for ws in wb.worksheets:
        out[ws.title] = [(i, list(r)) for i, r in enumerate(ws.iter_rows(values_only=True), start=1)]
    wb.close()
    return out


# --------------------------------------------------------------------------- result types
@dataclass
class SheetResult:
    name: str
    df: pd.DataFrame
    roles: dict[str, str]
    kinds: dict[str, str]
    header_row: int
    rows_in: int
    rows_out: int


@dataclass
class CleanResult:
    source: str
    sheets: list[SheetResult] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)

    def issues_df(self) -> pd.DataFrame:
        cols = ["sheet", "row", "column", "original", "new", "rule", "action", "note"]
        df = pd.DataFrame(self.issues, columns=cols)
        if not df.empty:
            df["new"] = df["new"].map(fmt_value)
            df["original"] = df["original"].map(fmt_value)
        return df

    def summary(self) -> dict:
        c = Counter(i["action"] for i in self.issues)
        return {
            "rows_in": sum(s.rows_in for s in self.sheets),
            "rows_out": sum(s.rows_out for s in self.sheets),
            "issues": len(self.issues),
            "fixed": c["fixed"], "flagged": c["flagged"], "removed": c["removed"],
            "by_rule": dict(Counter(i["rule"] for i in self.issues).most_common()),
        }


# --------------------------------------------------------------------------- engine
def find_header(rows: list[tuple[int, list]]) -> int:
    for i, (_, cells) in enumerate(rows[:25]):
        vals = [c for c in cells if not _blank(c)]
        if len(vals) >= 3 and all(isinstance(c, str) for c in vals):
            nxt = rows[i + 1][1] if i + 1 < len(rows) else []
            if sum(1 for c in nxt if not _blank(c)) >= 2:
                return i
    return 0


_JUNK = re.compile(r"^\s*(grand\s+|sub\s*)?totals?\s*:?\s*$", re.I)


def clean_grid(name: str, rows: list[tuple[int, list]], tolerance: float = 0.01):
    """Clean one sheet given as [(row_number, cells)]. Returns (SheetResult, issues)."""
    issues: list[dict] = []

    def log(row, col, orig, new, rule, action=None, note=""):
        issues.append({"sheet": name, "row": row, "column": col, "original": orig, "new": new,
                       "rule": rule, "action": action or RULES[rule][0], "note": note})

    rows = [r for r in rows]
    h = find_header(rows)
    header_rn, header_cells = rows[h]
    names: list[str] = []
    for j, c in enumerate(header_cells):
        raw = "" if c is None else str(c)
        nm = _WS.sub(" ", raw).strip()
        if nm != raw and raw:
            log(header_rn, raw, raw, nm, "header_clean")
        names.append(nm or f"Column {j + 1}")
    seen: Counter = Counter()
    for j, nm in enumerate(names):
        seen[nm] += 1
        if seen[nm] > 1:
            names[j] = f"{nm} ({seen[nm]})"
    ncol = len(names)

    body = []
    for rn, cells in rows[h + 1:]:
        cells = list(cells[:ncol]) + [None] * (ncol - len(cells))
        if all(_blank(c) for c in cells):
            continue
        first = next((c for c in cells if not _blank(c)), None)
        if isinstance(first, str) and _JUNK.match(first):
            log(rn, "(row)", first, None, "junk_row", note="footer/total row removed")
            continue
        body.append((rn, cells))
    # drop columns that are entirely empty and have no real header
    keep = [j for j in range(ncol) if any(not _blank(c[1][j]) for c in body) or not names[j].startswith("Column ")]
    names = [names[j] for j in keep]
    rowno = [rn for rn, _ in body]
    n = len(body)
    raw_cols = {nm: [body[i][1][keep[k]] for i in range(n)] for k, nm in enumerate(names)}
    cur = {nm: list(v) for nm, v in raw_cols.items()}
    keys = {nm: norm_key(nm) for nm in names}

    # 1. whitespace + null tokens
    missing: dict[tuple[int, str], object] = {}
    for nm in names:
        for i, v in enumerate(cur[nm]):
            if isinstance(v, str):
                t = _WS.sub(" ", v.replace(" ", " ")).strip()
                if t == "" or t.lower() in _NULLS:
                    cur[nm][i] = None
                    missing[(i, nm)] = v
                else:
                    if t != v:
                        log(rowno[i], nm, v, t, "whitespace")
                    cur[nm][i] = t
            elif v is None or (isinstance(v, float) and math.isnan(v)):
                cur[nm][i] = None
                missing[(i, nm)] = None

    # 2. roles / kinds
    roles: dict[str, str] = {}
    colrole: dict[str, str | None] = {}
    for nm in names:
        r = role_by_name(keys[nm])
        colrole[nm] = r
        if r and r not in roles:
            roles[r] = nm
    kinds: dict[str, str] = {}
    for nm in names:
        r, vals = colrole[nm], [v for v in cur[nm] if v is not None]
        if r == "id":
            kinds[nm] = "id"
        elif r == "date":
            kinds[nm] = "date"
        elif r in NUMERIC_ROLES:
            kinds[nm] = "number"
        elif not vals:
            kinds[nm] = "category" if r in DIM_ROLES else "text"
        else:
            m = len(vals)
            numlike = sum(1 for v in vals if (isinstance(v, (int, float)) and not isinstance(v, bool)) or
                          (isinstance(v, str) and parse_number(v)[0] is not None and not re.match(r"^0\d", v)))
            datelike = sum(1 for v in vals if isinstance(v, (dt.date, dt.datetime)) or
                           (isinstance(v, str) and _looks_date(v)))
            uniq = len({str(v) for v in vals})
            if r in DIM_ROLES and numlike / m < 0.5:
                kinds[nm] = "category"
            elif numlike / m >= 0.85:
                kinds[nm] = "number"
            elif datelike / m >= 0.85:
                kinds[nm] = "date"
            elif numlike / m < 0.3 and uniq <= 500 and uniq / m <= 0.25 and m >= 20:
                kinds[nm] = "category"
            else:
                kinds[nm] = "text"

    # 3. numbers
    for nm in names:
        if kinds[nm] != "number":
            continue
        is_qty = colrole[nm] == "qty"
        for i, v in enumerate(cur[nm]):
            if v is None:
                continue
            if isinstance(v, str):
                val, rule, note = parse_number(v)
                if val is None:
                    log(rowno[i], nm, v, None, "unparseable_number", note="not a number; left blank")
                    cur[nm][i] = None
                    continue
                if is_qty and float(val).is_integer():
                    val = int(val)
                cur[nm][i] = val
                log(rowno[i], nm, v, val, rule, note=note)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cur[nm][i] = v
            else:
                log(rowno[i], nm, v, None, "unparseable_number", note="not a number; left blank")
                cur[nm][i] = None

    # 4. dates
    for nm in names:
        if kinds[nm] != "date":
            continue
        vals = cur[nm]
        df_ev = mf_ev = 0
        for v in vals:
            if isinstance(v, str):
                m = _NUMDATE.match(v)
                if m:
                    a, b = int(m.group(1)), int(m.group(2))
                    if a > 12 >= b:
                        df_ev += 1
                    elif b > 12 >= a:
                        mf_ev += 1
        dayfirst = True if df_ev and not mf_ev else (False if mf_ev and not df_ev else None)
        for i, v in enumerate(vals):
            if v is None:
                continue
            if isinstance(v, (dt.datetime, pd.Timestamp)):
                cur[nm][i] = v.date() if hasattr(v, "date") else v
            elif isinstance(v, dt.date):
                pass
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                d = _excel_serial(v)
                if d:
                    cur[nm][i] = d
                    log(rowno[i], nm, v, d, "date_format", note="Excel serial number")
                else:
                    log(rowno[i], nm, v, None, "invalid_date", note="number is not a date serial")
                    cur[nm][i] = None
            else:
                d, st = parse_date_text(str(v), dayfirst)
                if st == "ok":
                    cur[nm][i] = d
                    log(rowno[i], nm, v, d, "date_format", note="text date -> date")
                elif st == "ambiguous":
                    log(rowno[i], nm, v, None, "date_ambiguous", note="dd/mm or mm/dd cannot be inferred from this column")
                    cur[nm][i] = None
                else:
                    log(rowno[i], nm, v, None, "invalid_date", note="not a real calendar date; left blank")
                    cur[nm][i] = None

    # 5. categories
    for nm in names:
        if kinds[nm] != "category":
            continue
        counts = Counter(str(v) for v in cur[nm] if v is not None)
        mapping, ckind, amb = build_canon_map(counts)
        for i, v in enumerate(cur[nm]):
            if v is None:
                continue
            v = str(v)
            if v in amb:
                log(rowno[i], nm, v, v, "category_ambiguous",
                    note=f"looks like '{amb[v]}' but is too rare to merge safely")
            elif mapping.get(v, v) != v:
                cur[nm][i] = mapping[v]
                log(rowno[i], nm, v, mapping[v], "category_variant", note=ckind[v])
            else:
                cur[nm][i] = v

    # 6. missing values (re-derive total when qty x price are both present)
    q, p, t = roles.get("qty"), roles.get("price"), roles.get("total")
    for (i, nm), orig in sorted(missing.items(), key=lambda x: x[0][0]):
        if kinds[nm] == "text":
            continue
        if nm == t and q and p and cur[q][i] is not None and cur[p][i] is not None and \
                isinstance(cur[q][i], (int, float)) and isinstance(cur[p][i], (int, float)):
            val = round(float(cur[q][i]) * float(cur[p][i]), 2)
            cur[nm][i] = val
            log(rowno[i], nm, orig, val, "missing_value", "fixed", "re-derived as qty x unit price")
        else:
            log(rowno[i], nm, orig, None, "missing_value", "flagged", "blank / placeholder; not guessed")

    # 7. duplicates
    idc = roles.get("id")

    def raw_sig(i):
        return tuple((type(raw_cols[c][i]).__name__, fmt_value(raw_cols[c][i])) for c in names)

    def clean_sig(i):
        out = []
        for c in names:
            v = cur[c][i]
            out.append(round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else
                       (fmt_value(v) if v is not None else None))
        return tuple(out)

    seen_raw: dict = {}
    seen_clean: dict = {}
    seen_id: dict = {}
    removed: set[int] = set()
    for i in range(n):
        rs = raw_sig(i)
        if rs in seen_raw:
            log(rowno[i], "(row)", None, None, "duplicate_exact", note=f"identical to row {rowno[seen_raw[rs]]}")
            removed.add(i)
            continue
        cs = clean_sig(i)
        if idc and cur[idc][i] is not None and cs in seen_clean:
            log(rowno[i], "(row)", None, None, "duplicate_near",
                note=f"same as row {rowno[seen_clean[cs]]} after cleaning")
            removed.add(i)
            continue
        seen_raw[rs] = i
        seen_clean.setdefault(cs, i)
        if idc and cur[idc][i] is not None:
            key = str(cur[idc][i])
            if key in seen_id:
                log(rowno[i], idc, cur[idc][i], None, "duplicate_conflict",
                    note=f"same ID as row {rowno[seen_id[key]]} but other values differ")
            else:
                seen_id[key] = i
    live = [i for i in range(n) if i not in removed]

    def num(c, i):
        v = cur[c][i] if c else None
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    # 8. checks on surviving rows
    if q:
        for i in live:
            v = num(q, i)
            if v is not None and v < 0:
                log(rowno[i], q, v, None, "negative_qty", note="kept as-is; confirm whether this is a return")
    if q and p and t:
        for i in live:
            a, b, c = num(q, i), num(p, i), num(t, i)
            if None in (a, b, c):
                continue
            exp = a * b
            if abs(c - exp) > max(0.02, tolerance * abs(exp)):
                log(rowno[i], t, c, None, "total_mismatch", note=f"qty x price = {exp:,.2f}; difference {c - exp:+,.2f}")
    grp_col = roles.get("product") or roles.get("category")
    out_cols = [c for c in (q, p) if c] or ([t] if t else [])
    for c in out_cols:
        vals = {i: abs(num(c, i)) for i in live if num(c, i) is not None}
        glob = np.array(list(vals.values()))
        groups: dict = {}
        for i in vals:
            groups.setdefault(cur[grp_col][i] if grp_col else None, []).append(i)
        for g, idx in groups.items():
            arr = np.array([vals[i] for i in idx])
            if len(arr) < 20:
                if len(glob) < 20:
                    continue
                arr = glob
                label = "all rows"
            else:
                label = str(g) if g is not None else "all rows"
            med = float(np.median(arr))
            mad = float(np.median(np.abs(arr - med)))
            scale = max(1.4826 * mad, 0.02 * abs(med), 1e-9)
            for i in idx:
                x = vals[i]
                if abs(x - med) / scale > 6 and (x > 3 * med or x < med / 3):
                    log(rowno[i], c, num(c, i), None, "outlier",
                        note=f"typical for {label}: ~{med:,.2f}; robust z = {abs(x - med) / scale:.0f}")

    # build cleaned frame
    data = {}
    for nm in names:
        col = [cur[nm][i] for i in live]
        k = kinds[nm]
        if k == "date":
            data[nm] = pd.to_datetime(pd.Series([c if isinstance(c, dt.date) else None for c in col], dtype="object"))
        elif k == "number":
            s = pd.to_numeric(pd.Series(col, dtype="object"), errors="coerce")
            if colrole[nm] == "qty" and (s.dropna() % 1 == 0).all():
                s = s.astype("Int64")
            data[nm] = s
        else:
            data[nm] = pd.Series([None if c is None else str(c) if not isinstance(c, str) else c for c in col], dtype="object")
    df = pd.DataFrame(data)
    df["Source Row"] = [rowno[i] for i in live]
    res = SheetResult(name, df, roles, kinds, header_rn, n + sum(1 for x in issues if x["rule"] == "junk_row"), len(live))
    issues.sort(key=lambda x: (x["row"], x["column"]))
    return res, issues


def clean_file(path: str | Path) -> CleanResult:
    path = Path(path)
    out = CleanResult(source=path.name)
    for name, rows in read_workbook_rows(path).items():
        if sum(1 for _, r in rows if any(not _blank(c) for c in r)) < 2:
            continue
        res, iss = clean_grid(name, rows)
        out.sheets.append(res)
        out.issues.extend(iss)
    return out








