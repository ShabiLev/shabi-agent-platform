"""Regenerates the committed artifact fixtures (tiny files) and MANIFEST.json.

    python tests/fixtures/artifacts/generate.py

Engine-produced fixtures use a fixed 'created' time so DOCX/XLSX/PPTX/SVG/HTML/MD are byte-stable for identical library versions.
The PDF embeds a system TrueType font subset (Arial on Windows, DejaVu/Liberation on Linux), so its bytes are not compared across machines.
Adversarial fixtures are built by hand (not by the engine) to prove the validators catch hostile input."""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))

from shabi_platform.artifacts import create_artifact  # noqa: E402

CREATED = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

QA_EN = {"title": "QA report", "language": "en", "blocks": [
    {"type": "heading", "level": 1, "text": "Summary"}, {"type": "paragraph", "text": "All checks passed [1]."},
    {"type": "heading", "level": 1, "text": "Scope"}, {"type": "bullets", "items": ["login", "export"]},
    {"type": "heading", "level": 1, "text": "Test Results"},
    {"type": "table", "header": ["Case", "Result"], "rows": [["login", "pass"], ["export", "pass"]], "caption": "Results"},
    {"type": "heading", "level": 1, "text": "Defects"}, {"type": "paragraph", "text": "None open."},
    {"type": "heading", "level": 1, "text": "Risks"}, {"type": "paragraph", "text": "Layout was not rendered."},
    {"type": "heading", "level": 1, "text": "Not Verified"}, {"type": "paragraph", "text": "Visual rendering of DOCX."},
    {"type": "heading", "level": 1, "text": "Conclusion"}, {"type": "paragraph", "text": "Ready for review."},
    {"type": "citations", "items": [{"id": "1", "text": "Internal test log"}]}]}
QA_HE = {"title": "דוח בדיקות", "language": "he", "blocks": [
    {"type": "heading", "level": 1, "text": "תקציר"}, {"type": "paragraph", "text": "כל הבדיקות עברו [1]."},
    {"type": "heading", "level": 1, "text": "היקף"}, {"type": "bullets", "items": ["התחברות", "ייצוא"]},
    {"type": "heading", "level": 1, "text": "תוצאות בדיקה"},
    {"type": "table", "header": ["מקרה", "תוצאה"], "rows": [["התחברות", "עבר"], ["ייצוא", "עבר"]], "caption": "תוצאות"},
    {"type": "heading", "level": 1, "text": "ליקויים"}, {"type": "paragraph", "text": "אין ליקויים פתוחים."},
    {"type": "heading", "level": 1, "text": "סיכונים"}, {"type": "paragraph", "text": "הפריסה לא רונדרה."},
    {"type": "heading", "level": 1, "text": "לא אומת"}, {"type": "paragraph", "text": "רינדור חזותי של DOCX."},
    {"type": "heading", "level": 1, "text": "מסקנה"}, {"type": "paragraph", "text": "מוכן לסקירה."},
    {"type": "citations", "items": [{"id": "1", "text": "יומן בדיקות פנימי"}]}]}
DASH = {"title": "KPI dashboard", "language": "en", "blocks": [
    {"type": "kpi", "title": "Key figures", "items": [{"label": "Pass rate", "value": "98%"}, {"label": "Open defects", "value": 2}]},
    {"type": "bars", "title": "Defects by area", "items": [{"label": "UI", "value": 3}, {"label": "API", "value": 1}]},
    {"type": "table", "header": ["Area", "Count"], "rows": [["UI", 3], ["API", 1]]}]}
SHEET_HE = {"title": "תקציב", "language": "he", "sheets": [{"name": "תקציב", "header": ["סעיף", "סכום"], "rows": [["שכר", 1200.5], ["ציוד", 300.25], ["נסיעות", 99.99]], "totals": {"label": "סה\"כ", "columns": [1]}}]}
SHEET_EN = {"title": "Budget", "language": "en", "sheets": [{"name": "Budget", "header": ["Item", "Amount", "Tax"], "rows": [["Salary", 1000, {"formula": "=B2*0.17"}], ["Gear", 250.5, {"formula": "=ROUND(B3*0.17,2)"}]], "totals": {"label": "Total", "columns": [1, 2]}}]}
DECK_EN = {"title": "Status", "language": "en", "subtitle": "Weekly", "slides": [{"title": "Progress", "bullets": ["Engine done", "Validators done"], "sources": ["Test log"], "notes": "Keep it short"}, {"title": "Risks", "bullets": ["Renderer missing"]}]}
DECK_HE = {"title": "סטטוס", "language": "he", "slides": [{"title": "התקדמות", "bullets": ["המנוע מוכן", "הבדיקות מוכנות"]}]}
FLOW = {"title": "Release flow", "nodes": [{"id": "A", "label": "Build"}, {"id": "B", "label": "Test"}, {"id": "C", "label": "Ship"}], "edges": [{"from": "A", "to": "B"}, {"from": "B", "to": "C", "label": "green"}]}
MIND_HE = {"title": "מפת חשיבה", "language": "he", "root": {"label": "פרויקט", "children": [{"label": "בדיקות", "children": [{"label": "יחידה"}]}, {"label": "שחרור"}]}}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make(kind, fmt, spec, name, template=None, out=HERE):
    r = create_artifact(kind=kind, fmt=fmt, spec=spec, out_root=out, name=name, template=template, overwrite=True, created=CREATED, expect={"citations": True} if "citations" in str(spec) else None)
    if r.status != "PASS":
        raise SystemExit(f"fixture {name} did not validate: {r.message} {[f for c in r.validation['checks'] for f in c['findings'] if f['severity'] == 'error']}")
    return r


def build(out: Path = HERE) -> None:
    make("qa-report", "docx", QA_EN, "report-en.docx", "qa-report", out)
    make("qa-report", "docx", QA_HE, "report-he.docx", "qa-report", out)
    make("qa-report", "html", QA_HE, "report-he.html", "qa-report", out)
    make("qa-report", "md", QA_HE, "report-he.md", "qa-report", out)
    make("qa-report", "pdf", QA_HE, "report-he.pdf", "qa-report", out)
    make("dashboard", "html", DASH, "dashboard-en.html", None, out)
    make("spreadsheet", "xlsx", SHEET_HE, "budget-he.xlsx", None, out)
    make("spreadsheet", "xlsx", SHEET_EN, "budget-en.xlsx", None, out)
    make("presentation", "pptx", DECK_EN, "deck-en.pptx", None, out)
    make("presentation", "pptx", DECK_HE, "deck-he.pptx", None, out)
    make("diagram", "svg", FLOW, "flow.svg", None, out)
    make("mindmap", "svg", MIND_HE, "mindmap-he.svg", None, out)
    adv = out / "adversarial"
    adv.mkdir(exist_ok=True)
    (adv / "evil.html").write_text(
        '<!doctype html><html><body onload="alert(1)"><h1>x</h1><script>alert(1)</script>'
        '<a href="javascript:alert(2)">click</a><img src="http://evil.invalid/p.png" onerror="alert(3)">'
        '<iframe src="http://evil.invalid"></iframe></body></html>', encoding="utf-8")
    with zipfile.ZipFile(adv / "zipslip.docx", "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("../../evil.txt", "owned")
        z.writestr("word/document.xml", "<w:document/>")
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["name", "amount"])
    ws.append(["a", 1])
    ws["A3"] = "=cmd|' /C calc'!A0"  # openpyxl stores this as a FORMULA cell: the hostile pattern the validator must reject
    ws["B3"] = 2
    wb.save(adv / "formula-injection.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["item", "amount"])
    ws.append(["a", 10])
    ws.append(["b", 20])
    ws.append(["b", 20])
    ws.append(["Total", 99])  # wrong hard-coded total (real sum is 50) and a duplicated row
    wb.save(adv / "wrong-total-duplicates.xlsx")
    files = sorted(p for p in out.rglob("*") if "__pycache__" not in p.parts and (p.is_file() and p.suffix not in (".py", ".json") or p.name.endswith(".artifact.json")))
    manifest = {"schema": "shabi-fixture-manifest/1", "generated_by": "tests/fixtures/artifacts/generate.py", "created_fixed": CREATED.isoformat(),
                "files": {p.relative_to(out).as_posix(): sha(p) for p in files if p.name != "MANIFEST.json"}}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
    print("fixtures written to", HERE)
