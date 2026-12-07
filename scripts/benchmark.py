"""Score the engine on freshly generated workbooks (seeds the engine was never tuned on).

usage: python scripts/benchmark.py 101 102 103 104 105
"""
import sys
import tempfile
import time
from pathlib import Path

from sheet_doctor.clean import clean_file
from sheet_doctor.evaluate import evaluate
from sheet_doctor.generate import generate

seeds = [int(s) for s in sys.argv[1:]] or [101, 102, 103, 104, 105]
agg: dict = {}
fx_ok = fx_n = rm_ok = rm_n = 0
secs = 0.0
for seed in seeds:
    with tempfile.TemporaryDirectory() as d:
        truth = generate(d, seed=seed)
        t = time.time()
        res = clean_file(Path(d) / "messy_sales.xlsx")
        secs += time.time() - t
    ev = evaluate(res, truth)
    fx_ok += ev["autofix"]["correct"]; fx_n += ev["autofix"]["applied"]
    rm_ok += ev["row_removals"]["correct"]; rm_n += ev["row_removals"]["applied"]
    for k, v in ev["per_type"].items():
        a = agg.setdefault(k, dict(planted=0, tp=0, fp=0, fn=0))
        for f in a:
            a[f] += v[{"planted": "planted", "tp": "tp", "fp": "fp", "fn": "fn"}[f]]
print(f"seeds {seeds}, {len(seeds)} x 5,000 rows, engine time {secs / len(seeds):.1f}s per file\n")
print("| Issue type | Planted | Detected | False pos. | Missed | Precision | Recall |")
print("|---|---:|---:|---:|---:|---:|---:|")
for k, a in agg.items():
    pr = a["tp"] / (a["tp"] + a["fp"]) if a["tp"] + a["fp"] else float("nan")
    rc = a["tp"] / a["planted"] if a["planted"] else float("nan")
    print(f"| {k} | {a['planted']} | {a['tp']} | {a['fp']} | {a['fn']} | {100 * pr:.1f}% | {100 * rc:.1f}% |")
tp = sum(a["tp"] for a in agg.values()); pl = sum(a["planted"] for a in agg.values())
fp = sum(a["fp"] for a in agg.values())
print(f"\nOverall: recall {100 * tp / pl:.2f}% ({tp:,}/{pl:,}), precision {100 * tp / (tp + fp):.2f}%")
print(f"Cell auto-fixes: {fx_n:,} applied, {fx_ok:,} correct ({100 * fx_ok / fx_n:.2f}%)")
print(f"Row removals: {rm_n:,} applied, {rm_ok:,} correct ({100 * rm_ok / rm_n:.2f}%)")
