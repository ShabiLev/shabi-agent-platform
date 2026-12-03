"""Per-format validators returning structured findings. A validator only reports what it actually checked:
layout/visual checks that need a renderer are reported as NOT_VERIFIED, never PASS."""
from __future__ import annotations

import posixpath
import re
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from .config import load_config
from .formula import Budget, Unsupported, evaluate, is_supported, split_ref
from .types import ERROR, INFO, NOT_AVAILABLE, WARNING, Finding, ValidationReport, has_hebrew, lib_version
from .validate_web import citation_findings, text_checks, validate_html, validate_md, validate_mermaid, validate_svg

REQUIRED_PARTS = {
    "docx": ["[Content_Types].xml", "_rels/.rels", "word/document.xml"],
    "pptx": ["[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml"],
    "xlsx": ["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml"],
}
MAIN_CT = {"docx": "wordprocessingml.document.main", "pptx": "presentationml.presentation.main", "xlsx": "spreadsheetml.sheet.main"}
EXT_BY_FORMAT = {".docx": "docx", ".pdf": "pdf", ".xlsx": "xlsx", ".pptx": "pptx", ".md": "md", ".html": "html", ".htm": "html", ".svg": "svg", ".mmd": "mmd"}
UNSAFE_REL = re.compile(r"(oleObject|attachedTemplate|externalLink|vbaProject|frame|subDocument|control)", re.I)
DANGEROUS_FUNCS = re.compile(r"\b(HYPERLINK|WEBSERVICE|CMD|EXEC|CALL|REGISTER|INDIRECT|DDE|SHELL|IMPORTXML|FILTERXML|RTD|MSEXCEL)\b", re.I)


def detect_format(path: Path) -> str | None:
    return EXT_BY_FORMAT.get(path.suffix.lower())


# ------------------------------------------------------------------ OOXML container
def _parse_rels(data: bytes, part: str, findings: list[Finding]) -> list[dict[str, str]]:
    """Parse an OOXML ``.rels`` part with a hardened XML parser (no entities/DTD/network) and return one dict of
    LOWER-CASED attribute local-names per ``Relationship`` element (any namespace prefix). An unparseable rels part fails closed."""
    from lxml import etree
    if len(data) > 5_000_000:
        findings.append(Finding("RELS_TOO_LARGE", f"relationships part {part} is too large to inspect", ERROR, part))
        return []
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False, remove_comments=True,
                             remove_pis=True)
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        findings.append(Finding("RELS_UNPARSEABLE", f"relationships part {part} is not well-formed XML ({str(exc)[:80]}); cannot prove it has no external targets", ERROR, part))
        return []
    if b"<!DOCTYPE" in data[:4096].upper() or b"<!ENTITY" in data[:4096].upper():
        findings.append(Finding("RELS_DOCTYPE", f"relationships part {part} declares a DOCTYPE/ENTITY", ERROR, part))
    out = []
    for el in root.iter():
        if not isinstance(el.tag, str) or etree.QName(el).localname.lower() != "relationship":
            continue
        out.append({etree.QName(k).localname.lower(): str(v) for k, v in el.attrib.items()})
    return out


def check_zip(path: Path, fmt: str, limits: dict) -> list[Finding]:
    f: list[Finding] = []
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        return [Finding("ZIP_CORRUPT", f"not a valid zip container: {exc}")]
    with z:
        infos = z.infolist()
        if len(infos) > limits["max_zip_entries"]:
            f.append(Finding("ZIP_TOO_MANY_ENTRIES", f"{len(infos)} entries > {limits['max_zip_entries']}"))
        total = sum(i.file_size for i in infos)
        if total > limits["max_zip_uncompressed_bytes"]:
            f.append(Finding("ZIP_BOMB", f"uncompressed size {total} exceeds limit"))
        comp_total = sum(i.compress_size for i in infos)
        if total > 100_000 and total / max(1, comp_total) > limits["max_zip_ratio"]:
            f.append(Finding("ZIP_BOMB", f"declared uncompressed total {total} vs compressed {comp_total}: ratio too high", ERROR))
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            f.append(Finding("ZIP_DUPLICATE_ENTRY", "duplicate entry names (ambiguous content)"))
        for i in infos:
            n = i.filename
            if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/") or re.match(r"^[A-Za-z]:", n) or "\\" in n:
                f.append(Finding("ZIP_SLIP", f"unsafe entry name {n!r} (path traversal on extract)", ERROR, n))
            if i.file_size > limits.get("max_zip_entry_bytes", 50_000_000):
                f.append(Finding("ZIP_BOMB", f"entry {n!r} declares {i.file_size} uncompressed bytes (> per-entry cap)", ERROR, n))
            elif i.file_size > 100_000 and i.file_size / max(1, i.compress_size) > limits["max_zip_ratio"]:
                f.append(Finding("ZIP_BOMB", f"entry {n!r} compression ratio too high", ERROR, n))
            if n.lower().endswith("vbaproject.bin") or "/macros/" in n.lower():
                f.append(Finding("MACROS", f"macro payload present: {n}", ERROR, n))
            if n.startswith("xl/externalLinks/"):
                f.append(Finding("EXTERNAL_LINK_PART", "workbook contains external links", ERROR, n))
            if n.endswith("/oleObject1.bin") or "/embeddings/" in n:
                f.append(Finding("EMBEDDED_OBJECT", f"embedded object {n}", ERROR, n))
        if f and any(x.code in ("ZIP_SLIP", "ZIP_BOMB") for x in f):
            return f  # do not parse further
        try:
            bad = z.testzip()
        except Exception as exc:  # corrupted compressed stream
            bad = str(exc)
        if bad:
            f.append(Finding("ZIP_CRC", f"corrupt zip member: {bad}"))
        for part in REQUIRED_PARTS[fmt]:
            if part not in names:
                f.append(Finding("REQUIRED_PART_MISSING", f"required part missing: {part}", ERROR, part))
        if "[Content_Types].xml" in names:
            ct = z.read("[Content_Types].xml").decode("utf-8", "replace")
            if MAIN_CT[fmt] not in ct:
                f.append(Finding("CONTENT_TYPE", f"main part content type for {fmt} not declared in [Content_Types].xml"))
        for n in names:
            if n.endswith(".rels"):
                for rel_attrs in _parse_rels(z.read(n), n, f):
                    ext = rel_attrs.get("targetmode", "").strip().lower() == "external"
                    t = rel_attrs.get("type", "")
                    tg = rel_attrs.get("target", "")
                    if ext and (UNSAFE_REL.search(t) or re.match(r"^(file:|\\\\|[A-Za-z]:)", tg) or tg.lower().startswith(("javascript:", "vbscript:"))):
                        f.append(Finding("EXTERNAL_RELATIONSHIP", f"unsafe external relationship {t.rsplit('/', 1)[-1]} -> {tg[:60]}", ERROR, n))
                    elif ext and "hyperlink" not in t.lower():
                        f.append(Finding("EXTERNAL_RELATIONSHIP", f"external resource relationship {t.rsplit('/', 1)[-1]} -> {tg[:60]}", ERROR, n))
    return f


def _rtl_expected(expect: dict, lang_hint: str | None = None) -> bool:
    return expect.get("direction") == "rtl" or expect.get("language") == "he"


# ------------------------------------------------------------------ DOCX
def validate_docx(path: Path, rep: ValidationReport, expect: dict, cfg: dict) -> None:
    rep.add("container", check_zip(path, "docx", cfg["limits"]))
    if any(x.code in ("ZIP_CORRUPT", "ZIP_SLIP", "ZIP_BOMB") for x in rep.errors):
        return
    from docx import Document
    from docx.oxml.ns import qn
    try:
        d = Document(str(path))
    except Exception as exc:
        rep.add("open_parse", [Finding("DOCX_UNREADABLE", f"python-docx could not open the file: {type(exc).__name__}: {str(exc)[:150]}")])
        return
    rep.add("open_parse", paragraphs=len(d.paragraphs), tables=len(d.tables))
    texts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                texts.append(c.text)
    for s in d.sections:
        texts += [p.text for p in s.header.paragraphs] + [p.text for p in s.footer.paragraphs]
    full = "\n".join(texts)
    text_checks(rep, full, expect, cfg)
    heads = [(p.style.name, p.text) for p in d.paragraphs if p.style is not None and p.style.name.startswith(("Heading", "Title"))]
    hf = [Finding("EMPTY_HEADING", "empty heading paragraph", ERROR) for _, t in heads if not t.strip()]
    rep.add("headings", hf, count=len(heads))
    if not full.strip():
        rep.add("non_empty", [Finding("EMPTY_DOCUMENT", "document has no text")])
    exp_dims = expect.get("page_size_mm")
    s0 = d.sections[0]
    w_mm, h_mm = round((s0.page_width or 0) / 36000, 1), round((s0.page_height or 0) / 36000, 1)
    if exp_dims:
        ok = abs(w_mm - exp_dims[0]) <= 1.0 and abs(h_mm - exp_dims[1]) <= 1.0
        rep.add("page_dimensions", [] if ok else [Finding("PAGE_SIZE", f"declared page size {w_mm}x{h_mm}mm, expected {exp_dims[0]}x{exp_dims[1]}mm")], declared_mm=[w_mm, h_mm])
    else:
        rep.add("page_dimensions", declared_mm=[w_mm, h_mm])
    # RTL: attributes, not rendering
    rtl_exp = _rtl_expected(expect) or (d.core_properties.language or "").lower().startswith("he")
    rf: list[Finding] = []
    heb_paras = 0
    body = d.element.body
    for p in body.iter(qn("w:p")):
        ptxt = "".join(t.text or "" for t in p.iter(qn("w:t")))
        if not has_hebrew(ptxt):
            continue
        heb_paras += 1
        pPr = p.find(qn("w:pPr"))
        if pPr is None or pPr.find(qn("w:bidi")) is None:
            rf.append(Finding("RTL_PARAGRAPH", "Hebrew paragraph without w:bidi", ERROR if rtl_exp else WARNING, ptxt[:30]))
        for r in p.iter(qn("w:r")):
            rt = "".join(t.text or "" for t in r.iter(qn("w:t")))
            if has_hebrew(rt):
                rPr = r.find(qn("w:rPr"))
                if rPr is None or rPr.find(qn("w:rtl")) is None:
                    rf.append(Finding("RTL_RUN", "Hebrew run without w:rtl", ERROR if rtl_exp else WARNING, rt[:30]))
                    break
    for tbl in body.iter(qn("w:tbl")):
        if has_hebrew("".join(t.text or "" for t in tbl.iter(qn("w:t")))):
            tp = tbl.find(qn("w:tblPr"))
            if tp is None or tp.find(qn("w:bidiVisual")) is None:
                rf.append(Finding("RTL_TABLE", "table with Hebrew text lacks w:bidiVisual", ERROR if rtl_exp else WARNING))
    if rtl_exp and s0._sectPr.find(qn("w:bidi")) is None:
        rf.append(Finding("RTL_SECTION", "RTL document section lacks w:bidi", ERROR))
    rep.add("rtl_attributes", rf, hebrew_paragraphs=heb_paras, expected=rtl_exp)
    ia = [Finding("IMAGE_ALT", "inline image without alt text", WARNING) for sh in d.inline_shapes if not (sh._inline.docPr.get("descr") or "").strip()]
    rep.add("image_alt_text", ia)
    rep.not_verified("page_count_and_layout", "no DOCX layout engine is installed (LibreOffice/Word not used): page count, pagination and visual layout were not verified")


# ------------------------------------------------------------------ PPTX
def validate_pptx(path: Path, rep: ValidationReport, expect: dict, cfg: dict) -> None:
    rep.add("container", check_zip(path, "pptx", cfg["limits"]))
    if any(x.code in ("ZIP_CORRUPT", "ZIP_SLIP", "ZIP_BOMB") for x in rep.errors):
        return
    from pptx import Presentation
    from pptx.util import Emu
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        rep.add("open_parse", [Finding("PPTX_UNREADABLE", f"python-pptx could not open the file: {type(exc).__name__}: {str(exc)[:150]}")])
        return
    n = len(prs.slides)
    sw, sh = prs.slide_width, prs.slide_height
    rep.add("open_parse", slides=n)
    cnt = expect.get("slide_count")
    if cnt is not None:
        lo, hi = (cnt, cnt) if isinstance(cnt, int) else (cnt.get("min", 0), cnt.get("max", 10**6))
        rep.add("slide_count", [] if lo <= n <= hi else [Finding("SLIDE_COUNT", f"{n} slides, expected {lo}..{hi}")], count=n)
    else:
        rep.add("slide_count", [] if n else [Finding("NO_SLIDES", "presentation has no slides")], count=n)
    dims = expect.get("slide_size_in")
    w_in, h_in = round(Emu(sw).inches, 3), round(Emu(sh).inches, 3)
    if dims:
        ok = abs(w_in - dims[0]) < 0.02 and abs(h_in - dims[1]) < 0.02
        rep.add("slide_dimensions", [] if ok else [Finding("SLIDE_SIZE", f"{w_in}x{h_in}in, expected {dims[0]}x{dims[1]}in")], size_in=[w_in, h_in])
    else:
        rep.add("slide_dimensions", size_in=[w_in, h_in])
    empty, notitle, ph, bounds, rtlf = [], [], [], [], []
    alltext: list[str] = []
    rtl_exp = _rtl_expected(expect) or (prs.core_properties.language or "").lower().startswith("he")
    for i, s in enumerate(prs.slides, 1):
        slide_text = []
        for shp in s.shapes:
            if shp.has_text_frame:
                t = shp.text_frame.text
                slide_text.append(t)
                if shp.is_placeholder and not t.strip():
                    ph.append(Finding("EMPTY_PLACEHOLDER", f"slide {i}: empty placeholder '{shp.name}'", ERROR, f"slide {i}"))
                for p in shp.text_frame.paragraphs:
                    ptxt = "".join(r.text for r in p.runs)
                    if has_hebrew(ptxt) and (p._p.pPr is None or p._p.pPr.get("rtl") != "1"):
                        rtlf.append(Finding("RTL_PARAGRAPH", f"slide {i}: Hebrew paragraph without rtl=1", ERROR if rtl_exp else WARNING, f"slide {i}"))
            if shp.left is not None and shp.width is not None and (shp.left < 0 or shp.top < 0 or shp.left + shp.width > sw or shp.top + shp.height > sh):
                bounds.append(Finding("SHAPE_OUT_OF_BOUNDS", f"slide {i}: shape '{shp.name}' extends outside the slide", ERROR, f"slide {i}"))
        joined = "\n".join(slide_text)
        alltext.append(joined)
        if not joined.strip():
            empty.append(Finding("EMPTY_SLIDE", f"slide {i} has no text", ERROR, f"slide {i}"))
        tt = s.shapes.title
        if tt is None or not tt.text_frame.text.strip():
            notitle.append(Finding("NO_TITLE", f"slide {i} has no title", WARNING, f"slide {i}"))
    rep.add("empty_slides", empty)
    rep.add("titles", notitle)
    rep.add("placeholders_filled", ph)
    rep.add("shape_bounds", bounds, note="geometric bounds only; text overflow inside shapes is not measured")
    rep.add("rtl_attributes", rtlf, expected=rtl_exp)
    text_checks(rep, "\n".join(alltext), expect, cfg)
    rep.not_verified("visual_layout", "no PPTX renderer is installed: visual layout/text overflow/rendering were not verified")


# ------------------------------------------------------------------ XLSX
def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _decimals(v: float) -> int:
    e = Decimal(repr(float(v))).as_tuple().exponent
    return max(0, -e) if isinstance(e, int) else 0


def validate_xlsx(path: Path, rep: ValidationReport, expect: dict, cfg: dict) -> None:
    rep.add("container", check_zip(path, "xlsx", cfg["limits"]))
    if any(x.code in ("ZIP_CORRUPT", "ZIP_SLIP", "ZIP_BOMB") for x in rep.errors):
        return
    import openpyxl
    try:
        wf = openpyxl.load_workbook(str(path), data_only=False)
        wv = openpyxl.load_workbook(str(path), data_only=True)
    except Exception as exc:
        rep.add("open_parse", [Finding("XLSX_UNREADABLE", f"openpyxl could not open the file: {type(exc).__name__}: {str(exc)[:150]}")])
        return
    rep.add("open_parse", sheets=wf.sheetnames)
    exp_sheets = expect.get("sheets", {})
    miss = [s for s in exp_sheets if s not in wf.sheetnames]
    rep.add("expected_sheets", [Finding("SHEET_MISSING", f"expected sheet {s!r} not found") for s in miss])
    inj, ftypes, fcalc, dups, types, totals, rounding, rtlf, links = ([] for _ in range(9))
    formulas_checked = formulas_unverifiable = 0
    budget = Budget()  # shared across every formula of the workbook: fail closed on cell-visit explosions
    for ws in wf.worksheets:
        wsv = wv[ws.title]
        ex = exp_sheets.get(ws.title, {})
        rows = [list(r) for r in ws.iter_rows()]
        if not rows:
            continue
        grid = {(c.column - 1, c.row - 1): c for r in rows for c in r}
        memo: dict[tuple[int, int], Any] = {}

        def lookup(c: int, r: int, _g=grid, _m=memo):
            cell = _g.get((c, r))
            if cell is None or cell.value is None:
                return None
            if cell.data_type == "f":
                if (c, r) in _m:
                    return _m[(c, r)]
                _m[(c, r)] = None
                try:
                    _m[(c, r)] = evaluate(str(cell.value), lookup, budget)
                except (Unsupported, ZeroDivisionError, ArithmeticError, RecursionError):
                    _m[(c, r)] = None  # unverifiable/erroring formula: reported by the formula checks, not evaluated here
                return _m[(c, r)]
            return cell.value
        summary_rows: set[int] = set()
        for r in rows:
            for cell in r:
                v = cell.value
                loc = f"{ws.title}!{cell.coordinate}"
                if cell.data_type == "f":
                    f = str(v)
                    if DANGEROUS_FUNCS.search(f) or re.search(r"[\[!|'\"]|\\\\|https?:", f):
                        ftypes.append(Finding("FORMULA_UNSAFE", f"unsafe formula (external reference/command/DDE pattern): {f[:60]!r}", ERROR, loc))
                        continue
                    if not is_supported(f):
                        formulas_unverifiable += 1
                        ftypes.append(Finding("FORMULA_UNVERIFIABLE", f"formula outside the verifiable subset, not recomputed: {f[:50]!r}", WARNING, loc))
                        continue
                    if re.search(r"(SUM|AVERAGE|MIN|MAX|COUNT)\([A-Z]+\d+:[A-Z]+\d+\)", f):
                        summary_rows.add(cell.row - 1)
                    cached = wsv[cell.coordinate].value
                    try:
                        calc = evaluate(f, lookup, budget)
                    except ZeroDivisionError:
                        fcalc.append(Finding("FORMULA_ERROR", f"formula divides by zero: {f}", ERROR, loc))
                        continue
                    except Unsupported as exc:
                        formulas_unverifiable += 1
                        fcalc.append(Finding("FORMULA_UNVERIFIABLE", f"cannot recompute {f}: {exc}", WARNING, loc))
                        continue
                    formulas_checked += 1
                    if isinstance(cached, str) and cached.startswith("#"):
                        fcalc.append(Finding("FORMULA_ERROR", f"cached error value {cached} for {f}", ERROR, loc))
                    elif cached is None:
                        fcalc.append(Finding("FORMULA_NO_CACHE", f"no cached value stored for {f}; recomputed value is {calc}", WARNING, loc))
                    elif not _num(cached) or abs(float(cached) - calc) > max(1e-6, abs(calc) * 1e-9, 0.5 * 10 ** -(ex.get("decimals", 2) + 1)):
                        fcalc.append(Finding("FORMULA_MISMATCH", f"cached value {cached} != recomputed {calc} for {f}", ERROR, loc))
                elif cell.data_type in ("s", "inlineStr") and isinstance(v, str):
                    if v.startswith(("=", "@", "\t", "\r")) or (v.startswith(("+", "-")) and not re.fullmatch(r"[+-]?\d+(\.\d+)?", v)):
                        inj.append(Finding("FORMULA_INJECTION", f"text cell starts with a formula-trigger character: {v[:40]!r}", ERROR, loc))
                if cell.hyperlink is not None and cell.hyperlink.target and urlsplit_scheme(cell.hyperlink.target) not in ("http", "https", "mailto"):
                    links.append(Finding("HYPERLINK_SCHEME", f"hyperlink with scheme {urlsplit_scheme(cell.hyperlink.target)!r}", ERROR, loc))
        header = [c.value for c in rows[0]]
        data_idx = [i for i in range(1, len(rows)) if i not in summary_rows]
        # auto-detect a labelled hard-coded total row (last row, first cell says total)
        last = rows[-1] if len(rows) > 1 else None
        if last is not None and isinstance(last[0].value, str) and re.match(r"\s*(grand\s+total|sub\s*total|total|sum|סה.?כ|סך\s*הכל)(?![A-Za-z])", last[0].value, re.I) and (len(rows) - 1) not in summary_rows:
            for c in last[1:]:
                if c.data_type == "n" and _num(c.value):
                    s = sum(float(lookup(c.column - 1, r)) for r in range(1, len(rows) - 1) if _num(lookup(c.column - 1, r)))
                    if abs(s - float(c.value)) > 0.005:
                        totals.append(Finding("TOTAL_MISMATCH", f"hard-coded total {c.value} != column sum {round(s, 6)}", ERROR, f"{ws.title}!{c.coordinate}"))
            data_idx = [i for i in data_idx if i != len(rows) - 1]
        # duplicates
        seen: dict[tuple, int] = {}
        for i in data_idx:
            key = tuple(lookup(c, i) for c in range(len(header)))
            if all(k is None for k in key):
                continue
            if key in seen and not ex.get("allow_duplicates"):
                dups.append(Finding("DUPLICATE_ROW", f"row {i + 1} duplicates row {seen[key] + 1}", ERROR, f"{ws.title}!A{i + 1}"))
            seen.setdefault(key, i)
        for ucols in ex.get("unique", []) and [ex["unique"]]:
            seen_k: dict[tuple, int] = {}
            for i in data_idx:
                key = tuple(lookup(c, i) for c in ucols)
                if key in seen_k:
                    dups.append(Finding("DUPLICATE_KEY", f"row {i + 1} repeats key {key} of row {seen_k[key] + 1}", ERROR, f"{ws.title}!A{i + 1}"))
                seen_k.setdefault(key, i)
        # types per column
        want = {int(k): v for k, v in (ex.get("types") or {}).items()}
        for c in range(len(header)):
            vals = [lookup(c, i) for i in data_idx if lookup(c, i) is not None]
            kinds = {"number" if _num(v) else "string" for v in vals}
            as_text_num = [v for v in vals if isinstance(v, str) and re.fullmatch(r"[+-]?\d+([.,]\d+)?", v.strip())]
            if as_text_num and "number" in kinds:
                types.append(Finding("MIXED_TYPES", f"column {c + 1} mixes numbers and numeric text", WARNING, f"{ws.title}!col{c + 1}"))
            if c in want:
                w = want[c]
                bad = [v for v in vals if ("number" if _num(v) else "string") != w]
                if bad:
                    types.append(Finding("TYPE_MISMATCH", f"column {c + 1} expected {w}, found {len(bad)} cell(s) of another type (e.g. {bad[0]!r})", ERROR, f"{ws.title}!col{c + 1}"))
        # expected totals
        for k, expv in (ex.get("totals") or {}).items():
            c = int(k)
            s = sum(float(lookup(c, i)) for i in data_idx if _num(lookup(c, i)))
            if abs(s - float(expv)) > 0.005:
                totals.append(Finding("TOTAL_MISMATCH", f"column {c + 1} sums to {round(s, 6)}, expected {expv}", ERROR, f"{ws.title}!col{c + 1}"))
        if "row_count" in ex and len(data_idx) != ex["row_count"]:
            totals.append(Finding("ROW_COUNT", f"{len(data_idx)} data rows, expected {ex['row_count']}", ERROR, ws.title))
        if "columns" in ex and [str(h) for h in header] != ex["columns"]:
            totals.append(Finding("COLUMNS", f"header {header} != expected {ex['columns']}", ERROR, ws.title))
        dec = ex.get("decimals", expect.get("decimals"))
        for i in data_idx:
            for c in range(len(header)):
                v = lookup(c, i)
                if _num(v) and isinstance(v, float) and dec is not None and _decimals(v) > dec:
                    rounding.append(Finding("ROUNDING", f"{v!r} has more than {dec} decimals", ERROR, f"{ws.title}!{grid[(c, i)].coordinate}"))
        if (_rtl_expected(expect) or ex.get("rtl")) and not ws.sheet_view.rightToLeft:
            rtlf.append(Finding("RTL_SHEET", f"sheet {ws.title!r} is not right-to-left", ERROR))
    rep.add("formula_safety", ftypes)
    rep.add("formula_injection", inj)
    rep.add("formula_recalculation", fcalc, checked=formulas_checked, unverifiable=formulas_unverifiable)
    rep.add("duplicate_rows", dups)
    rep.add("data_types", types)
    rep.add("totals_and_shape", totals)
    rep.add("rounding", rounding, checked=(None if not any(isinstance(s.get("decimals"), int) for s in exp_sheets.values()) and expect.get("decimals") is None else "expected"))
    rep.add("hyperlinks", links)
    if _rtl_expected(expect):
        rep.add("rtl_attributes", rtlf)
    text = " ".join(str(c.value) for ws in wf.worksheets for r in ws.iter_rows() for c in r if c.value is not None and c.data_type != "f")
    text_checks(rep, text, expect, cfg, citations_check=False)
    rep.not_verified("visual_layout", "no spreadsheet renderer is installed: column widths/appearance were not verified; formulas were recomputed in Python (not by Excel)")


def urlsplit_scheme(u: str) -> str:
    from urllib.parse import urlsplit
    return urlsplit(u.strip()).scheme.lower()


# ------------------------------------------------------------------ PDF
PDF_ACTIVE_KEYS = {"/JS", "/JavaScript", "/Launch", "/URI", "/EmbeddedFile", "/EmbeddedFiles", "/XFA", "/RichMedia", "/SubmitForm", "/ImportData",
                   "/GoToR", "/GoToE", "/Movie", "/Sound", "/Rendition", "/FileAttachment", "/EF"}
_PDF_NAME_ESC = re.compile(rb"#([0-9A-Fa-f]{2})")
_PDF_RAW_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFiles?|XFA|RichMedia|SubmitForm|ImportData|GoToR|GoToE)(?![A-Za-z0-9])")
MAX_PDF_OBJECTS = 50_000
MAX_PDF_STREAM_BYTES = 50_000_000   # per-stream inflate cap (decompression-bomb guard)
MAX_PDF_TOTAL_BYTES = 200_000_000   # total inflated bytes across all streams
MAX_PDF_PAGES = 5000


def _pdf_active_content(rd, raw: bytes) -> list[Finding]:
    """Walk the whole reachable object graph (catalog, /OpenAction, /AA, /Names, page annotations, /A actions, embedded files, XFA)
    with pypdf, so compressed object streams and hex-escaped names (``/J#61vaScript``) are seen; also scan the raw bytes after
    normalising ``#xx`` name escapes. Any hit is an ERROR."""
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject
    found: dict[str, str] = {}
    seen: set[int] = set()
    budget = [MAX_PDF_OBJECTS]
    truncated = False

    def visit(obj, path: str, depth: int) -> None:
        nonlocal truncated
        if budget[0] <= 0 or depth > 60:
            truncated = True
            return
        budget[0] -= 1
        if isinstance(obj, IndirectObject):
            if obj.idnum in seen:
                return
            seen.add(obj.idnum)
            try:
                obj = obj.get_object()
            except Exception:
                return
        if isinstance(obj, DictionaryObject):  # StreamObject is a DictionaryObject
            for k, v in obj.items():
                ks = str(k)
                if ks in PDF_ACTIVE_KEYS:
                    found.setdefault(ks, path)
                if ks == "/S" and str(v) in PDF_ACTIVE_KEYS:
                    found.setdefault(str(v), path)
                visit(v, f"{path}{ks}", depth + 1)
        elif isinstance(obj, ArrayObject):
            for v in obj:
                visit(v, path, depth + 1)

    try:
        for k, v in rd.trailer.items():
            if str(k) != "/Prev":
                visit(v, str(k), 0)
        for i, pg in enumerate(rd.pages):
            visit(pg, f"/Page{i + 1}", 0)
    except Exception as exc:  # a structure we cannot walk is not proven clean
        return [Finding("PDF_ACTIVE_CONTENT", f"could not fully inspect PDF objects for active content ({type(exc).__name__}); treated as unsafe", ERROR)]
    out = [Finding("PDF_ACTIVE_CONTENT", f"PDF object graph carries {k} (JavaScript/Launch/URI/embedded-file/XFA action) at {where[:60]}", ERROR)
           for k, where in sorted(found.items())]
    norm = _PDF_NAME_ESC.sub(lambda m: bytes([int(m.group(1), 16)]), raw)
    m = _PDF_RAW_ACTIVE.search(norm)
    if m and not out:
        out.append(Finding("PDF_ACTIVE_CONTENT", f"file contains /{m.group(1).decode()} objects", ERROR))
    if truncated and not out:
        out.append(Finding("PDF_ACTIVE_CONTENT", "PDF object graph too large to inspect fully for active content", ERROR))
    return out


class PdfBudgetError(ValueError):
    """A PDF exceeded a decompression / size budget (treated as an integrity ERROR, never silently truncated)."""


def _strict_stream_decode(obj, budget: list[int] | None = None) -> None:
    """pypdf's ASCII85/Flate decoders are lenient (partial data for corrupt input); decode the filter chain strictly so corruption is detected."""
    import base64
    import zlib
    flt = obj.get("/Filter")
    flt = [flt] if isinstance(flt, str) else [str(x) for x in (flt.get_object() if hasattr(flt, "get_object") else flt or [])]
    data = obj._data
    for name in flt:
        if name in ("/ASCII85Decode", "/A85"):
            body = data.rstrip()
            if not body.endswith(b"~>"):
                raise ValueError("ASCII85 stream has no ~> terminator")
            data = base64.a85decode(body[:-2])  # raises ValueError on any non-Ascii85 byte
        elif name in ("/FlateDecode", "/Fl"):
            d = zlib.decompressobj()
            cap = MAX_PDF_STREAM_BYTES if budget is None else min(MAX_PDF_STREAM_BYTES, budget[0])
            data = d.decompress(data, cap + 1)
            if len(data) > cap or d.unconsumed_tail:
                raise PdfBudgetError(f"flate stream inflates beyond the {cap}-byte budget (decompression bomb)")
            if budget is not None:
                budget[0] -= len(data)
            if not d.eof or d.unused_data.strip():
                raise ValueError("flate stream is truncated or has trailing garbage")
        else:
            return  # other filters (images etc.) are decoded by pypdf only


def _pdf_integrity(rd) -> tuple[list[Finding], dict]:
    """Deep structural integrity: the catalog loads, every page is walked, every page's text extracts and every stream in the file decodes.
    Any failure is an ERROR (a PDF with a mangled /Root or corrupted stream bytes must never PASS)."""
    from pypdf.generic import DictionaryObject, IndirectObject, StreamObject
    f: list[Finding] = []
    detail = {"streams_decoded": 0, "pages_walked": 0, "objects_checked": 0}
    try:
        root = rd.trailer["/Root"].get_object()
    except Exception as exc:
        return [Finding("PDF_ROOT", f"/Root could not be loaded: {type(exc).__name__}")], detail
    if not isinstance(root, DictionaryObject) or root.get("/Type") != "/Catalog":
        return [Finding("PDF_CATALOG", "/Root does not point to a /Catalog dictionary")], detail
    try:
        pages = root["/Pages"].get_object()
        if pages.get("/Type") != "/Pages" or not isinstance(pages.get("/Kids"), list) and not hasattr(pages.get("/Kids"), "get_object"):
            f.append(Finding("PDF_PAGE_TREE", "catalog /Pages is not a valid /Pages node with /Kids"))
    except Exception as exc:
        return [Finding("PDF_PAGE_TREE", f"catalog /Pages could not be loaded: {type(exc).__name__}")], detail
    try:
        if len(rd.pages) > MAX_PDF_PAGES:
            return f + [Finding("PDF_BUDGET", f"{len(rd.pages)} pages exceeds the {MAX_PDF_PAGES}-page inspection budget")], detail
        for i, pg in enumerate(rd.pages, 1):
            detail["pages_walked"] = i
            if pg.get("/Type") not in ("/Page", None):
                f.append(Finding("PDF_PAGE", f"page {i} is not a /Page object", location=f"page {i}"))
            _ = pg.mediabox
            pg.extract_text()
    except Exception as exc:
        f.append(Finding("PDF_PAGE", f"page walk/text extraction failed: {type(exc).__name__}: {str(exc)[:100]}"))
    nums = {n for gen in rd.xref.values() for n in gen} | set(getattr(rd, "xref_objStm", {}) or {})
    if len(nums) > MAX_PDF_OBJECTS:
        f.append(Finding("PDF_BUDGET", f"{len(nums)} objects exceeds the {MAX_PDF_OBJECTS} inspection budget"))
        return f, detail
    budget = [MAX_PDF_TOTAL_BYTES]
    for n in sorted(nums):
        detail["objects_checked"] += 1
        try:
            obj = rd.get_object(IndirectObject(n, 0, rd)) if n not in rd.xref.get(0, {}) or True else None
        except Exception as exc:
            f.append(Finding("PDF_OBJECT", f"object {n} cannot be read: {type(exc).__name__}", location=f"obj {n}"))
            continue
        if isinstance(obj, StreamObject):
            try:
                _strict_stream_decode(obj, budget)
                data = obj.get_data()
                detail["streams_decoded"] += 1
                if "/Length" in obj and not obj.get("/Filter") and data and not data.strip(b"\x00"):
                    f.append(Finding("PDF_STREAM", f"object {n}: stream is all zero bytes", location=f"obj {n}"))
            except Exception as exc:
                f.append(Finding("PDF_STREAM", f"object {n}: stream cannot be decoded ({type(exc).__name__}: {str(exc)[:80]})", location=f"obj {n}"))
    return f, detail


def validate_pdf(path: Path, rep: ValidationReport, expect: dict, cfg: dict) -> None:
    raw = path.read_bytes()
    st = []
    if not raw.startswith(b"%PDF-"):
        st.append(Finding("PDF_HEADER", "missing %PDF- header"))
    if b"%%EOF" not in raw[-1024:]:
        st.append(Finding("PDF_EOF", "missing %%EOF trailer"))
    rep.add("header_trailer", st)
    if st:
        return
    import logging

    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        rd = PdfReader(str(path), strict=True)
        n = len(rd.pages)
    except (PyPdfError, Exception) as exc:
        rep.add("structure", [Finding("PDF_INVALID", f"pypdf strict parse failed: {type(exc).__name__}: {str(exc)[:150]}")])
        return
    f: list[Finding] = []
    if rd.is_encrypted:
        f.append(Finding("PDF_ENCRYPTED", "encrypted PDF cannot be inspected", ERROR))
    rep.add("structure", f, pages=n)
    integ, idet = _pdf_integrity(rd)
    rep.add("integrity", integ, **idet)
    pc = expect.get("page_count")
    if pc is not None:
        lo, hi = (pc, pc) if isinstance(pc, int) else (pc.get("min", 0), pc.get("max", 10**6))
        rep.add("page_count", [] if lo <= n <= hi else [Finding("PAGE_COUNT", f"{n} pages, expected {lo}..{hi}")], pages=n)
    else:
        rep.add("page_count", [] if n else [Finding("NO_PAGES", "PDF has no pages")], pages=n)
    active = _pdf_active_content(rd, raw)
    rep.add("no_active_content", active)
    texts: list[str] = []
    empty_pages: list[int] = []
    for i, pg in enumerate(rd.pages, 1):
        try:
            t = pg.extract_text() or ""
        except Exception as exc:
            t = ""
            rep.add("text_extraction", [Finding("PDF_TEXT_ERROR", f"page {i}: {type(exc).__name__}")])
        texts.append(t)
        if not t.strip():
            empty_pages.append(i)
    rep.add("readable_text", [Finding("PDF_NO_TEXT", f"page(s) {empty_pages} have no extractable text", ERROR)] if len(empty_pages) == n else
            ([Finding("PDF_EMPTY_PAGE", f"page(s) {empty_pages} have no extractable text", WARNING)] if empty_pages else []), chars=sum(map(len, texts)))
    # fonts
    fonts: dict[str, bool] = {}
    for pg in rd.pages:
        res = pg.get("/Resources")
        fd = (res.get_object() if res is not None else {}).get("/Font") if res is not None else None
        for name, ref in (fd.get_object().items() if fd is not None else []):
            fo = ref.get_object()
            base = str(fo.get("/BaseFont", name))
            desc = fo.get("/FontDescriptor")
            if desc is None and "/DescendantFonts" in fo:
                desc = fo["/DescendantFonts"][0].get_object().get("/FontDescriptor")
            emb = False
            if desc is not None:
                d = desc.get_object()
                emb = any(k in d for k in ("/FontFile", "/FontFile2", "/FontFile3"))
            fonts[base] = fonts.get(base, False) or emb
    nonemb = [b for b, e in fonts.items() if not e]
    rep.add("fonts_embedded", [Finding("FONT_NOT_EMBEDDED", f"font(s) not embedded (viewer substitutes them): {', '.join(nonemb)}", WARNING)] if nonemb else [], fonts=fonts)
    dims = expect.get("page_size_pt")
    if dims:
        bad = [i for i, pg in enumerate(rd.pages, 1) if abs(float(pg.mediabox.width) - dims[0]) > 2 or abs(float(pg.mediabox.height) - dims[1]) > 2]
        rep.add("page_dimensions", [Finding("PAGE_SIZE", f"page(s) {bad} differ from {dims}")] if bad else [])
    else:
        rep.add("page_dimensions", pages_pt=[[round(float(p.mediabox.width), 1), round(float(p.mediabox.height), 1)] for p in rd.pages][:5])
    meta = rd.metadata
    rep.add("metadata", [] if meta and (meta.title or "").strip() else [Finding("PDF_NO_TITLE", "document has no /Title metadata", WARNING)])
    full = "\n".join(texts)
    exp2 = dict(expect)
    if has_hebrew("".join(expect.get("required_text", []))):
        exp2["visual_order_text"] = True  # reportlab output stores Hebrew in visual order
    heb = has_hebrew(full)
    text_checks(rep, re.sub(r"[ \t]+", " ", full), exp2, cfg, citations_check=not heb)
    if heb and expect.get("citations"):
        rep.not_verified("citations", "Hebrew PDF text is stored in visual order, so citation markers cannot be matched reliably; verify citations on the HTML/DOCX source")
    rep.not_verified("visual_rendering", "PDF pages were not rasterized or visually inspected (no reliable renderer available); text, structure and fonts were checked via pypdf")


# ------------------------------------------------------------------ dispatcher
def validate_file(path, fmt: str | None = None, expect: dict | None = None, graph: dict | None = None, cfg: dict | None = None) -> ValidationReport:
    path = Path(path)
    cfg = cfg or load_config()
    expect = expect or {}
    fmt = fmt or detect_format(path)
    if fmt is None:
        rep = ValidationReport("unknown")
        rep.add("format", [Finding("UNKNOWN_FORMAT", f"cannot determine artifact format from {path.suffix!r}")])
        return rep
    rep = ValidationReport(fmt)
    if not path.is_file():
        rep.add("exists", [Finding("FILE_MISSING", f"file not found: {path.name}")])
        return rep
    size = path.stat().st_size
    f = []
    if size == 0:
        f.append(Finding("EMPTY_FILE", "file is empty"))
    if size > cfg["limits"]["max_file_bytes"]:
        f.append(Finding("FILE_TOO_LARGE", f"{size} bytes exceeds {cfg['limits']['max_file_bytes']}"))
    rep.add("file_size", f, bytes=size)
    if f:
        return rep
    libs = {"docx": "docx", "xlsx": "openpyxl", "pptx": "pptx", "pdf": "pypdf"}
    if fmt in libs and lib_version(libs[fmt]) is None:
        rep.add("library", [Finding("NOT_AVAILABLE", f"validator library for {fmt} not installed (pip install -e '.[artifacts]'); structure NOT verified", INFO)], status=NOT_AVAILABLE)
        return rep
    fn = {"docx": validate_docx, "pptx": validate_pptx, "xlsx": validate_xlsx, "pdf": validate_pdf, "html": validate_html, "md": validate_md}.get(fmt)
    if fn:
        fn(path, rep, expect, cfg)
    elif fmt == "svg":
        validate_svg(path, rep, expect, cfg, graph)
    elif fmt == "mmd":
        validate_mermaid(path, rep, expect, cfg, graph)
    return rep
