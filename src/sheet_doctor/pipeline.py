"""One call: messy file in, cleaned workbook + issue log + dashboard out."""
from __future__ import annotations

from pathlib import Path

from .analytics import build_analysis
from .clean import CleanResult, clean_file
from .dashboard import render_dashboard
from .report_xlsx import write_workbook


def process(input_path: str | Path, out_dir: str | Path) -> dict:
    inp, out = Path(input_path), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res: CleanResult = clean_file(inp)
    analysis = build_analysis(res)
    stem = inp.stem
    paths = {
        "workbook": write_workbook(res, analysis, out / f"{stem}_cleaned.xlsx"),
        "dashboard": out / f"{stem}_dashboard.html",
        "issues": out / f"{stem}_issues.csv",
    }
    paths["dashboard"].write_text(render_dashboard(res, analysis, inp.name), encoding="utf-8")
    res.issues_df().to_csv(paths["issues"], index=False, encoding="utf-8-sig")
    return {"result": res, "analysis": analysis, "paths": paths, "summary": res.summary()}
