"""One or more tests per cleaning rule."""
import datetime as dt

import pytest

from sheet_doctor.clean import build_canon_map, clean_grid, parse_date_text, parse_number

HDR = ["Order ID", "Order Date", "Customer", "Region", "Product", "Qty", "Unit Price", "Total"]


def grid(rows, header=HDR, start=1):
    out = [(start, list(header))]
    out += [(start + 1 + i, list(r)) for i, r in enumerate(rows)]
    return out


def row(i=1, date=dt.datetime(2024, 3, 12), cust="Acme", region="North", prod="Pen", qty=2, price=10.0, total=None):
    return [f"O-{i}", date, cust, region, prod, qty, price, total if total is not None else (qty * price if isinstance(qty, (int, float)) and isinstance(price, (int, float)) else None)]


def run(rows, **kw):
    res, iss = clean_grid("T", grid(rows, **kw))
    return res, iss


def by_rule(iss, rule):
    return [i for i in iss if i["rule"] == rule]


# ---- parse_number: Indian / US grouping, symbols, accounting negatives
@pytest.mark.parametrize("s,val,rule", [
    ("12", 12, "number_as_text"), ("12.50", 12.5, "number_as_text"),
    ("1,00,000", 100000, "thousands_format"), ("12,34,567.50", 1234567.5, "thousands_format"),
    ("100,000", 100000, "thousands_format"), ("1,234,567.89", 1234567.89, "thousands_format"),
    ("₹850.00", 850, "currency_symbol"), ("Rs. 1,00,000", 100000, "currency_symbol"),
    ("INR 500", 500, "currency_symbol"), ("$ 99.5", 99.5, "currency_symbol"),
    ("(500)", -500, "number_as_text"), ("-12", -12, "number_as_text"),
])
def test_parse_number_ok(s, val, rule):
    v, r, _ = parse_number(s)
    assert v == pytest.approx(val) and r == rule


@pytest.mark.parametrize("s", ["1.234,50", "12,34", "1,2,3", "abc", "12 apples", "1,00,00", ""])
def test_parse_number_refuses_to_guess(s):
    assert parse_number(s)[0] is None


def test_indian_vs_us_note():
    assert "Indian" in parse_number("1,00,000")[2]
    assert "US" in parse_number("100,000")[2]


# ---- rule: whitespace
def test_whitespace_trimmed_and_logged():
    res, iss = run([row(cust="  Acme   Traders "), row(2)])
    w = by_rule(iss, "whitespace")
    assert len(w) == 1 and w[0]["column"] == "Customer" and w[0]["row"] == 2
    assert w[0]["original"] == "  Acme   Traders " and w[0]["new"] == "Acme Traders"
    assert res.df["Customer"].iloc[0] == "Acme Traders"


# ---- rules: number_as_text / currency_symbol / thousands_format end to end
def test_text_numbers_converted_in_frame():
    res, iss = run([row(qty="3", price="₹1,250.00", total="3,750.00")])
    assert res.df["Qty"].iloc[0] == 3 and res.df["Unit Price"].iloc[0] == 1250 and res.df["Total"].iloc[0] == 3750
    assert {i["rule"] for i in iss} == {"number_as_text", "currency_symbol", "thousands_format"}


def test_unparseable_number_is_flagged_not_guessed():
    res, iss = run([row(price="1.234,50", total=0)])
    u = by_rule(iss, "unparseable_number")
    assert len(u) == 1 and u[0]["action"] == "flagged"
    assert res.df["Unit Price"].isna().iloc[0]


# ---- rule: date_format / invalid_date / date_ambiguous
def test_parse_date_formats():
    for s in ["12/03/2024", "12-Mar-2024", "Mar 12, 2024", "12 March 2024", "2024-03-12"]:
        assert parse_date_text(s, True) == (dt.date(2024, 3, 12), "ok"), s


def test_dayfirst_inferred_from_column_evidence():
    rows = [row(1, date="25/03/2024"), row(2, date="04/05/2024")]
    res, iss = run(rows)
    assert res.df["Order Date"].iloc[1] == dt.datetime(2024, 5, 4)
    assert len(by_rule(iss, "date_format")) == 2


def test_monthfirst_inferred_when_evidence_says_so():
    res, _ = run([row(1, date="03/25/2024"), row(2, date="04/05/2024")])
    assert res.df["Order Date"].iloc[1] == dt.datetime(2024, 4, 5)


def test_ambiguous_dates_are_flagged_when_no_evidence():
    res, iss = run([row(1, date="04/05/2024"), row(2, date="06/07/2024")])
    assert len(by_rule(iss, "date_ambiguous")) == 2 and res.df["Order Date"].isna().all()


@pytest.mark.parametrize("bad", ["31/04/2024", "30/02/2023", "not a date", "45/45/2024"])
def test_invalid_date_flagged(bad):
    res, iss = run([row(1, date=bad), row(2, date="25/03/2024")])
    assert len(by_rule(iss, "invalid_date")) == 1 and res.df["Order Date"].isna().iloc[0]


def test_excel_serial_date():
    res, iss = run([row(date=45000)])
    assert res.df["Order Date"].iloc[0] == dt.datetime(2023, 3, 15)
    assert by_rule(iss, "date_format")[0]["note"] == "Excel serial number"


def test_real_dates_not_logged():
    _, iss = run([row()])
    assert not by_rule(iss, "date_format")


# ---- rule: missing_value
@pytest.mark.parametrize("tok", [None, "", "  ", "N/A", "null", "-", "n/a"])
def test_missing_tokens_flagged(tok):
    res, iss = run([row(cust=tok)])
    m = by_rule(iss, "missing_value")
    assert len(m) == 1 and m[0]["action"] == "flagged" and m[0]["column"] == "Customer"
    assert res.df["Customer"].isna().iloc[0]


def test_missing_total_rederived_from_qty_x_price():
    r = row(qty=4, price=2.5)
    r[7] = "N/A"
    res, iss = run([r])
    m = by_rule(iss, "missing_value")[0]
    assert m["action"] == "fixed" and m["new"] == 10.0 and res.df["Total"].iloc[0] == 10.0


def test_missing_qty_not_guessed_from_total():
    r = row(qty=None, price=5.0, total=50.0)
    res, iss = run([r])
    assert by_rule(iss, "missing_value")[0]["action"] == "flagged" and res.df["Qty"].isna().iloc[0]


# ---- rule: category_variant / category_ambiguous
def _regional(n=60):
    return [row(i, region="North") for i in range(n)]


def test_case_variant_merged():
    rows = _regional() + [row(100, region="NORTH"), row(101, region="north")]
    res, iss = run(rows)
    assert set(res.df["Region"]) == {"North"} and len(by_rule(iss, "category_variant")) == 2


def test_typo_variant_merged_when_rare():
    rows = [row(i, region="Electronics") for i in range(60)] + [row(100, region="Electonics")]
    res, iss = run(rows)
    assert set(res.df["Region"]) == {"Electronics"}
    assert by_rule(iss, "category_variant")[0]["note"] == "spelling"


def test_similar_but_distinct_products_not_merged():
    rows = [row(i, region="Laptop Pro 14") for i in range(30)] + [row(50 + i, region="Laptop Pro 15") for i in range(30)]
    res, iss = run(rows)
    assert set(res.df["Region"]) == {"Laptop Pro 14", "Laptop Pro 15"}
    assert not by_rule(iss, "category_variant") and not by_rule(iss, "category_ambiguous")


def test_rare_lookalike_that_is_not_dominated_is_flagged():
    counts = {"Mumbai Central": 4, "Mumbai Centrel": 3}
    from collections import Counter
    m, _, amb = build_canon_map(Counter(counts))
    assert "Mumbai Centrel" in amb and m["Mumbai Centrel"] == "Mumbai Centrel"


# ---- rules: duplicates
def test_exact_duplicate_removed():
    rows = [row(1), row(2), row(1)]
    res, iss = run(rows)
    d = by_rule(iss, "duplicate_exact")
    assert len(d) == 1 and d[0]["row"] == 4 and len(res.df) == 2


def test_near_duplicate_removed_after_cleaning():
    a = row(1)
    b = row(1, cust="Acme ", qty="2")
    res, iss = run([a, b])
    assert len(by_rule(iss, "duplicate_near")) == 1 and len(res.df) == 1
    assert not by_rule(iss, "duplicate_exact")


def test_same_id_different_values_flagged_not_removed():
    res, iss = run([row(1), row(1, qty=9)])
    c = by_rule(iss, "duplicate_conflict")
    assert len(c) == 1 and c[0]["action"] == "flagged" and len(res.df) == 2


# ---- rules: negative_qty / total_mismatch / outlier
def test_negative_qty_flagged_and_kept():
    res, iss = run([row(qty=-3, price=10.0, total=-30.0)])
    n = by_rule(iss, "negative_qty")
    assert len(n) == 1 and res.df["Qty"].iloc[0] == -3 and not by_rule(iss, "total_mismatch")


def test_total_mismatch_flagged_with_expected_value():
    res, iss = run([row(qty=3, price=10.0, total=45.0)])
    t = by_rule(iss, "total_mismatch")
    assert len(t) == 1 and "30.00" in t[0]["note"] and res.df["Total"].iloc[0] == 45.0


def test_total_within_tolerance_not_flagged():
    _, iss = run([row(qty=3, price=3.333, total=10.0)])
    assert not by_rule(iss, "total_mismatch")


def test_outlier_flagged_inside_product_group():
    rows = [row(i, qty=2 + i % 5, price=100.0 + i % 4) for i in range(40)]
    rows.append(row(99, qty=3, price=900.0))
    _, iss = run(rows)
    o = by_rule(iss, "outlier")
    assert len(o) == 1 and o[0]["column"] == "Unit Price" and o[0]["original"] == 900.0


def test_normal_spread_not_flagged_as_outlier():
    rows = [row(i, qty=1 + i % 9, price=100.0 + (i % 7) * 3) for i in range(60)]
    _, iss = run(rows)
    assert not by_rule(iss, "outlier")


# ---- structure: header detection, junk rows, blank rows, header cleanup
def test_title_rows_blank_rows_and_footer_handled():
    rows = [(1, ["Report FY24", None, None, None, None, None, None, None]),
            (2, [None] * 8),
            (3, list(HDR))]
    rows += [(4, row(1)), (5, [None] * 8), (6, row(2))]
    rows += [(7, ["Grand Total", None, None, None, None, None, None, 99.0])]
    res, iss = clean_grid("T", rows)
    assert res.header_row == 3 and len(res.df) == 2
    assert list(res.df["Source Row"]) == [4, 6]
    assert by_rule(iss, "junk_row")[0]["row"] == 7


def test_header_whitespace_cleaned_and_logged():
    h = list(HDR)
    h[6] = " Unit   Price "
    res, iss = clean_grid("T", grid([row()], header=h))
    assert "Unit Price" in res.df.columns and by_rule(iss, "header_clean")


def test_issue_log_has_required_fields():
    _, iss = run([row(cust=" x ", qty="3")])
    for i in iss:
        assert set(i) >= {"sheet", "row", "column", "original", "new", "rule", "action", "note"}


def test_clean_data_produces_no_issues():
    _, iss = run([row(i, qty=1 + i % 6, price=10.0 + i % 3) for i in range(30)])
    assert iss == []


def test_typo_equally_close_to_two_values_is_not_guessed():
    from collections import Counter
    m, _, amb = build_canon_map(Counter({"East": 400, "West": 450, "Est": 2}))
    assert "Est" in amb and m["Est"] == "Est"
    assert m["East"] == "East" and m["West"] == "West"
