"""End-to-end: generator, evaluation, workbook, dashboard, CLI, API."""
import json

import pytest
from openpyxl import load_workbook

from sheet_doctor.cli import main
from sheet_doctor.clean import clean_file
from sheet_doctor.evaluate import evaluate
from sheet_doctor.generate import generate
from sheet_doctor.pipeline import process


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    d = tmp_path_factory.mktemp("gen")
    truth = generate(d, n_orders=700, n_invoices=400, seed=7)
    return d, truth


def test_generator_plants_every_type(small):
    _, t = small
    types = {c["type"] for c in t["cells"]} | {r["type"] for r in t["rows"]}
    assert {"whitespace", "number_as_text", "currency_symbol", "thousands_format", "date_format", "invalid_date",
            "category_variant", "missing_value", "negative_qty", "total_mismatch", "outlier", "duplicate_exact",
            "duplicate_near", "duplicate_conflict", "junk_row", "european_number"} <= types


def test_engine_scores_well_on_ground_truth(small):
    d, t = small
    ev = evaluate(clean_file(d / "messy_sales.xlsx"), t)
    assert ev["overall"]["recall"] > 0.95
    assert ev["autofix"]["accuracy"] > 0.99
    assert ev["row_removals"]["accuracy"] > 0.99
    for typ in ("date_format", "thousands_format", "total_mismatch", "duplicate_exact"):
        assert ev["per_type"][typ]["precision"] > 0.95 and ev["per_type"][typ]["recall"] > 0.95


def test_csv_input(small):
    d, _ = small
    res = clean_file(d / "messy_orders.csv")
    assert len(res.sheets) == 1 and len(res.sheets[0].df) > 500


def test_outputs_workbook_dashboard_issues(small, tmp_path):
    d, _ = small
    r = process(d / "messy_sales.xlsx", tmp_path)
    wb = load_workbook(r["paths"]["workbook"])
    assert wb.sheetnames[:4] == ["Summary", "Monthly trend", "Variance vs previous month", "Issues"]
    assert "Orders (clean)" in wb.sheetnames
    ws = wb["Orders (clean)"]
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref and ws["A1"].fill.fgColor.rgb.endswith("1E3C6E")
    assert wb["Issues"].max_row == len(r["result"].issues) + 1
    assert len(wb["Monthly trend"]._charts) == 1 and len(wb["Variance vs previous month"]._charts) == 1
    assert len(wb["Summary"]._charts) >= 2
    html = r["paths"]["dashboard"].read_text(encoding="utf-8")
    assert html.count("<svg") >= 5 and "Total revenue" in html and "<script" not in html
    assert r["paths"]["issues"].read_text(encoding="utf-8-sig").splitlines()[0].startswith("sheet,row,column")


def test_cli_clean(small, tmp_path, capsys):
    d, _ = small
    assert main(["clean", str(d / "messy_orders.csv"), "--out", str(tmp_path)]) == 0
    assert "rows read" in capsys.readouterr().out
    assert (tmp_path / "messy_orders_cleaned.xlsx").exists()
    assert main(["clean", str(tmp_path / "nope.xlsx")]) == 2


def test_api_upload_and_download(small, tmp_path):
    from fastapi.testclient import TestClient

    from sheet_doctor.app import app

    c = TestClient(app)
    assert "Sheet Doctor" in c.get("/").text
    d, _ = small
    with open(d / "messy_orders.csv", "rb") as f:
        r = c.post("/clean", files={"file": ("orders.csv", f, "text/csv")})
    assert r.status_code == 200 and "Download cleaned .xlsx" in r.text
    link = [p for p in r.text.split('"') if p.startswith("/files/") and p.endswith("_cleaned.xlsx")][0]
    dl = c.get(link)
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    assert c.get("/files/../x/y").status_code in (404, 422)
    bad = c.post("/clean", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert "Please upload" in bad.text
