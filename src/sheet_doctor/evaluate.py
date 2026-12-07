"""Score the cleaning engine against the planted ground truth."""
from __future__ import annotations

import json
from pathlib import Path

from .clean import CleanResult
from .generate import CELL_TYPES, ROW_TYPES

# engine rule -> ground-truth issue type it counts as a detection of
RULE_TO_TYPE = {"category_ambiguous": "category_variant", "unparseable_number": "european_number"}
ROW_RULES = set(ROW_TYPES)
FIXABLE = {"whitespace", "number_as_text", "currency_symbol", "thousands_format", "date_format",
           "category_variant", "missing_value"}


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) < 0.006
    except (TypeError, ValueError):
        return str(a) == str(b)


def _norm_new(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


def evaluate(result: CleanResult, truth: dict | str | Path) -> dict:
    if not isinstance(truth, dict):
        truth = json.loads(Path(truth).read_text(encoding="utf-8"))
    types = CELL_TYPES + ROW_TYPES
    gt_cell = {(t["sheet"], t["row"], t["column"], t["type"]): t["truth"] for t in truth["cells"]}
    gt_row = {(t["sheet"], t["row"], t["type"]) for t in truth["rows"]}

    pred_cell: dict = {}
    pred_row: set = set()
    for i in result.issues:
        typ = RULE_TO_TYPE.get(i["rule"], i["rule"])
        if typ in ROW_RULES:
            pred_row.add((i["sheet"], i["row"], typ))
        elif typ in CELL_TYPES:
            pred_cell[(i["sheet"], i["row"], i["column"], typ)] = i

    per = {}
    for typ in types:
        if typ in ROW_RULES:
            truth_set = {k for k in gt_row if k[2] == typ}
            pred_set = {k for k in pred_row if k[2] == typ}
        else:
            truth_set = {k for k in gt_cell if k[3] == typ}
            pred_set = {k for k in pred_cell if k[3] == typ}
        tp = len(truth_set & pred_set)
        fp, fn = len(pred_set - truth_set), len(truth_set - pred_set)
        per[typ] = {"planted": len(truth_set), "flagged_or_fixed": len(pred_set), "tp": tp, "fp": fp, "fn": fn,
                    "precision": tp / len(pred_set) if pred_set else None,
                    "recall": tp / len(truth_set) if truth_set else None}

    # auto-fix correctness (cell fixes only; rows removed are scored as detection above)
    fix_total = fix_ok = 0
    by_type: dict = {}
    for key, i in pred_cell.items():
        if i["action"] != "fixed" or key[3] not in FIXABLE:
            continue
        truth_val = gt_cell.get(key, "__none__")
        ok = key in gt_cell and _same(_norm_new(i["new"]), truth_val)
        d = by_type.setdefault(key[3], [0, 0])
        d[0] += 1
        d[1] += ok
        fix_total += 1
        fix_ok += ok
    # row removals: correct when the removed row really was a planted duplicate/junk row
    rm = [k for k in pred_row if k[2] != "duplicate_conflict"]
    rm_ok = sum(1 for k in rm if k in gt_row)
    tot_cells, tot_tp = len(gt_cell) + len(gt_row), sum(v["tp"] for v in per.values())
    return {
        "per_type": per,
        "autofix": {"applied": fix_total, "correct": fix_ok,
                    "accuracy": fix_ok / fix_total if fix_total else None,
                    "by_type": {k: {"applied": a, "correct": b} for k, (a, b) in by_type.items()}},
        "row_removals": {"applied": len(rm), "correct": rm_ok, "accuracy": rm_ok / len(rm) if rm else None},
        "overall": {"planted": tot_cells, "detected": tot_tp, "recall": tot_tp / tot_cells if tot_cells else None},
        "rows": {"input_data_rows": sum(truth["data_rows"].values()),
                 "planted_issues": tot_cells},
    }


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def to_markdown(ev: dict) -> str:
    lines = ["| Issue type | Planted | Detected (TP) | False pos. | Missed | Precision | Recall |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for typ, v in ev["per_type"].items():
        lines.append(f"| {typ} | {v['planted']} | {v['tp']} | {v['fp']} | {v['fn']} | {_pct(v['precision'])} | {_pct(v['recall'])} |")
    a, r, o = ev["autofix"], ev["row_removals"], ev["overall"]
    lines += ["",
              f"Auto-fixes applied to cells: {a['applied']}, correct: {a['correct']} ({_pct(a['accuracy'])}).",
              f"Rows auto-removed: {r['applied']}, correct: {r['correct']} ({_pct(r['accuracy'])}).",
              f"Overall detection recall: {o['detected']} of {o['planted']} planted issues ({_pct(o['recall'])})."]
    return "\n".join(lines)

