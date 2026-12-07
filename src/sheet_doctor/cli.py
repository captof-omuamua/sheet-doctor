"""Command line: sheet-doctor clean input.xlsx --out out/"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sheet-doctor", description="Clean a messy spreadsheet and report on it.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("clean", help="clean an .xlsx/.csv file")
    c.add_argument("input")
    c.add_argument("--out", default="out", help="output folder (default: out)")

    g = sub.add_parser("generate", help="create the synthetic messy workbook + ground truth")
    g.add_argument("--out", default="data")
    g.add_argument("--orders", type=int, default=3300)
    g.add_argument("--invoices", type=int, default=1700)
    g.add_argument("--seed", type=int, default=42)

    e = sub.add_parser("evaluate", help="clean a generated file and score it against ground truth")
    e.add_argument("input")
    e.add_argument("--truth", required=True)
    e.add_argument("--out", default="out")

    s = sub.add_parser("serve", help="start the upload page")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    a = ap.parse_args(argv)
    if a.cmd == "clean":
        from .pipeline import process

        if not Path(a.input).exists():
            print(f"error: {a.input} not found", file=sys.stderr)
            return 2
        r = process(a.input, a.out)
        s_ = r["summary"]
        print(f"{s_['rows_in']:,} rows read, {s_['rows_out']:,} kept | {s_['fixed']:,} fixed, "
              f"{s_['flagged']:,} flagged, {s_['removed']:,} removed")
        for k, p in r["paths"].items():
            print(f"  {k:10s} {p}")
    elif a.cmd == "generate":
        from .generate import generate

        t = generate(a.out, a.orders, a.invoices, a.seed)
        print(f"wrote {a.out}: {sum(t['data_rows'].values()):,} data rows, {len(t['cells']) + len(t['rows']):,} planted issues")
    elif a.cmd == "evaluate":
        from .clean import clean_file
        from .evaluate import evaluate, to_markdown

        ev = evaluate(clean_file(a.input), a.truth)
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "evaluation.json").write_text(json.dumps(ev, indent=1), encoding="utf-8")
        md = to_markdown(ev)
        (out / "evaluation.md").write_text(md, encoding="utf-8")
        print(md)
    elif a.cmd == "serve":
        import uvicorn

        uvicorn.run("sheet_doctor.app:app", host=a.host, port=a.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
