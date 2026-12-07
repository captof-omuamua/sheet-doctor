"""Summary / trend / variance tables computed from the cleaned data."""
from __future__ import annotations

import pandas as pd

from .clean import CleanResult

DIMS = {"category": "Category", "region": "Region", "customer": "Customer", "product": "Product"}


REVIEW = "Needs review"
HOLD_RULES = {"outlier", "total_mismatch"}


def stack(res: CleanResult) -> tuple[pd.DataFrame, int, int]:
    """Stack every sheet that has a date and an amount column.

    Returns (frame, rows without a usable date/amount, rows held out because flagged as outlier or
    total mismatch; a wrong amount there would distort the totals, so they wait for review).
    """
    held_keys = {(i["sheet"], i["row"]) for i in res.issues if i["rule"] in HOLD_RULES}
    amb = {(i["sheet"], i["row"], i["column"]) for i in res.issues if i["rule"] == "category_ambiguous"}
    parts, excluded, held = [], 0, 0
    for s in res.sheets:
        r = s.roles
        if "date" not in r or "total" not in r:
            continue
        d = pd.DataFrame({"date": s.df[r["date"]], "amount": pd.to_numeric(s.df[r["total"]], errors="coerce"),
                          "source": s.name})
        d["qty"] = pd.to_numeric(s.df[r["qty"]], errors="coerce") if "qty" in r else float("nan")
        for k in DIMS:
            if k in r:
                flag = pd.Series([(s.name, int(rw), r[k]) in amb for rw in s.df["Source Row"]], index=d.index)
                d[k] = s.df[r[k]].where(~flag, REVIEW)
            else:
                d[k] = None
        ok = d["date"].notna() & d["amount"].notna()
        hold = pd.Series([(s.name, int(r)) in held_keys for r in s.df["Source Row"]], index=d.index)
        excluded += int((~ok).sum())
        held += int((ok & hold).sum())
        parts.append(d[ok & ~hold])
    if not parts:
        return pd.DataFrame(), excluded, held
    return pd.concat(parts, ignore_index=True), excluded, held


def currency_prefix(res: CleanResult) -> str:
    syms = [i["original"] for i in res.issues if i["rule"] == "currency_symbol"]
    inr = sum(1 for s in syms if any(t in str(s).lower() for t in ("₹", "rs", "inr")))
    usd = sum(1 for s in syms if "$" in str(s))
    return "$" if usd > inr else "₹" if inr else ""


def build_analysis(res: CleanResult) -> dict:
    d, excluded, held = stack(res)
    if d.empty:
        return {"available": False, "excluded": excluded, "held": held}
    d["month"] = d["date"].dt.to_period("M")
    m = d.groupby("month").agg(revenue=("amount", "sum"), transactions=("amount", "size"),
                               units=("qty", "sum")).reset_index()
    full = pd.period_range(m["month"].min(), m["month"].max(), freq="M")
    m = m.set_index("month").reindex(full).fillna(0).rename_axis("month").reset_index()
    m["avg_3m"] = m["revenue"].rolling(3, min_periods=1).mean()
    m["label"] = m["month"].astype(str)
    v = m[["label", "revenue"]].copy()
    v["previous"] = v["revenue"].shift(1)
    v["change"] = v["revenue"] - v["previous"]
    v["change_pct"] = (v["change"] / v["previous"]).where(v["previous"] > 0)
    by = {}
    for k, label in DIMS.items():
        if d[k].notna().any():
            g = d.groupby(k)["amount"].sum().sort_values(ascending=False)
            t = g.reset_index().rename(columns={k: label, "amount": "revenue"})
            t["share"] = t["revenue"] / t["revenue"].sum()
            by[k] = t.head(10 if k in ("customer", "product") else 20)
    by["source"] = d.groupby("source")["amount"].agg(["sum", "size"]).reset_index().rename(
        columns={"source": "Sheet", "sum": "revenue", "size": "transactions"})
    best = m.loc[m["revenue"].idxmax()]
    last = v.iloc[-1]
    kp = {
        "revenue": float(d["amount"].sum()), "transactions": int(len(d)),
        "avg_value": float(d["amount"].mean()), "units": float(d["qty"].sum()) if d["qty"].notna().any() else None,
        "customers": int(d["customer"].nunique()) if d["customer"].notna().any() else None,
        "months": int(len(m)), "first": str(m["label"].iloc[0]), "last": str(m["label"].iloc[-1]),
        "best_month": str(best["label"]), "best_month_revenue": float(best["revenue"]),
        "last_mom_pct": None if pd.isna(last["change_pct"]) else float(last["change_pct"]),
        "excluded_rows": excluded, "held_rows": held,
    }
    return {"available": True, "kpis": kp, "monthly": m, "variance": v, "by": by, "excluded": excluded, "held": held,
            "currency": currency_prefix(res)}








