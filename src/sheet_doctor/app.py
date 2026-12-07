"""Small FastAPI page: upload a spreadsheet, download the results."""
from __future__ import annotations

import re
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
import json

from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from .dashboard import CSS as DASH_CSS, esc
from .pipeline import process

app = FastAPI(title="Sheet Doctor")
ROOT = Path(tempfile.gettempdir()) / "sheet_doctor_jobs"
ROOT.mkdir(exist_ok=True)
MAX_BYTES = 25 * 1024 * 1024
ALLOWED = {".xlsx", ".csv"}

PAGE_CSS = DASH_CSS + """
.hero{max-width:720px;margin:0 auto;padding:56px 24px}
.hero h1{font-size:34px;line-height:1.15}
.lead{font-size:16px;color:var(--navy);margin:10px 0 28px}
.drop{background:#fff;border:1.5px dashed var(--slate);border-radius:8px;padding:30px;text-align:center}
.drop input{margin:12px 0}
button,.btn{background:var(--ember);color:#fff;border:0;border-radius:5px;padding:10px 18px;font:600 14px Inter,"Segoe UI",sans-serif;cursor:pointer;text-decoration:none;display:inline-block}
button.ghost,.btn.ghost{background:transparent;color:var(--navy);border:1.5px solid var(--navy)}
.row{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:8px}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-top:30px;font-size:13px}
.steps div{border-top:2px solid var(--ink);padding-top:8px}
.steps b{display:block;margin-bottom:2px}
.err{background:#FBD9C4;border-radius:6px;padding:10px 14px;margin-bottom:16px;color:#7a2f06}
.dl{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0 22px}
iframe{width:100%;height:760px;border:1px solid var(--line);border-radius:6px;background:#fff}
"""


def _page(body: str, wide: bool = False) -> HTMLResponse:
    cls = "wrap" if wide else "hero"
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Sheet Doctor</title><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel="stylesheet">'
        f'<style>{PAGE_CSS}</style></head><body><div class="{cls}">{body}</div></body></html>')


def _index(error: str = "") -> HTMLResponse:
    err = f'<div class="err">{esc(error)}</div>' if error else ""
    return _page(f"""
<h1>Sheet Doctor</h1>
<p class="lead">Upload a messy spreadsheet. Get back a cleaned workbook, a log of every change, and a dashboard you can send to a client.</p>
{err}
<form class="drop" action="/clean" method="post" enctype="multipart/form-data">
  <div><b>Choose an .xlsx or .csv file</b> (up to 25 MB)</div>
  <input type="file" name="file" accept=".xlsx,.csv" required>
  <div class="row"><button type="submit">Clean it</button></div>
</form>
<form action="/sample" method="post"><div class="row"><button class="ghost" type="submit">Try it on a sample messy file (5,000 rows)</button></div></form>
<div class="steps">
<div><b>1. Fix what is safe</b>Dates, text numbers, Indian and US digit grouping, stray spaces, spelling variants, duplicates.</div>
<div><b>2. Flag what is not</b>Negative quantities, totals that do not add up, outliers, blanks. Never guessed.</div>
<div><b>3. Report</b>Summary, monthly trend and variance sheets with charts, plus an HTML dashboard.</div>
</div>""")


@app.get("/", response_class=HTMLResponse)
def index():
    return _index()


def _run(src: Path, name: str):
    job = uuid.uuid4().hex[:12]
    out = ROOT / job
    try:
        r = process(src, out)
    except Exception as exc:  # unreadable file etc.
        shutil.rmtree(out, ignore_errors=True)
        return _index(f"Could not read that file: {exc}")
    (out / "job.json").write_text(json.dumps({"name": name, "summary": r["summary"], "files": {k: p.name for k, p in r["paths"].items()}}), encoding="utf-8")
    return RedirectResponse(f"/job/{job}", status_code=303)


@app.get("/job/{job}", response_class=HTMLResponse)
def job_page(job: str):
    if not re.fullmatch(r"[0-9a-f]{12}", job) or not (ROOT / job / "job.json").is_file():
        raise HTTPException(404)
    j = json.loads((ROOT / job / "job.json").read_text(encoding="utf-8"))
    name, s, f = j["name"], j["summary"], j["files"]
    links = "".join(f'<a class="btn{" ghost" if k != "workbook" else ""}" href="/files/{job}/{f[k]}">{label}</a>'
                    for k, label in [("workbook", "Download cleaned .xlsx"), ("dashboard", "Download dashboard .html"),
                                     ("issues", "Download issue log .csv")])
    return _page(f"""
<h1>{esc(name)}</h1>
<div class="sub">{s['rows_in']:,} rows read &middot; {s['rows_out']:,} kept &middot; {s['fixed']:,} fixed &middot; {s['flagged']:,} flagged &middot; {s['removed']:,} removed</div>
<div class="dl">{links}<a class="btn ghost" href="/">Clean another</a></div>
<iframe src="/files/{job}/{f['dashboard']}?inline=1" title="Dashboard"></iframe>""", wide=True)


@app.post("/clean", response_class=HTMLResponse)
async def clean(file: UploadFile = File(...)):
    name = Path(file.filename or "upload").name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        return _index("Please upload an .xlsx or .csv file.")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return _index("That file is over 25 MB.")
    tmp = ROOT / ("up_" + uuid.uuid4().hex[:8])
    tmp.mkdir()
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    src = tmp / safe
    src.write_bytes(data)
    try:
        return _run(src, name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.post("/sample", response_class=HTMLResponse)
def sample():
    from .generate import generate

    tmp = ROOT / ("up_" + uuid.uuid4().hex[:8])
    try:
        generate(tmp)
        return _run(tmp / "messy_sales.xlsx", "messy_sales.xlsx (sample)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.get("/files/{job}/{name}")
def files(job: str, name: str, inline: int = 0):
    if not re.fullmatch(r"[0-9a-f]{12}", job) or "/" in name or "\\" in name:
        raise HTTPException(404)
    p = ROOT / job / name
    if not p.is_file():
        raise HTTPException(404)
    if inline and p.suffix == ".html":
        return HTMLResponse(p.read_text(encoding="utf-8"))
    return FileResponse(p, filename=name)





