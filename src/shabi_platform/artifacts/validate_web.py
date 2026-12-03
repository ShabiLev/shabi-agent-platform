"""Validators for text/markup artifacts: HTML, Markdown, SVG and Mermaid source."""
from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from .sanitize import css_unescape
from .types import ERROR, INFO, NOT_AVAILABLE, WARNING, Finding, ValidationReport, has_hebrew, lib_version

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
BLOCK = {"p", "li", "div", "section", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "br", "table", "ul", "ol", "blockquote", "pre", "figure", "figcaption", "caption", "header", "footer", "main"}
NL = chr(10)
OPTIONAL_END = {"li", "p", "td", "th", "tr", "thead", "tbody", "tfoot", "dt", "dd", "option", "body", "html", "head", "colgroup"}
URL_ATTRS = {"src", "href", "action", "formaction", "poster", "data", "background", "cite", "longdesc", "xlink:href", "srcset"}
FORBIDDEN_ELEMENTS = {"script", "iframe", "object", "embed", "applet", "base", "frame", "frameset", "form", "link", "meta-refresh"}
_CTRL = re.compile(r"[\x00-\x20 ​-‏﻿]+")


# ------------------------------------------------------------------ shared text checks
def text_checks(rep: ValidationReport, text: str, expect: dict, cfg: dict, *, citations_check: bool = True) -> None:
    exp = expect or {}
    miss = [t for t in exp.get("required_text", []) if t not in text and not _alt_in(t, text, exp)]
    rep.add("required_text", [Finding("TEXT_MISSING", f"required text not found: {t!r}") for t in miss], checked=len(exp.get("required_text", [])))
    forb = [t for t in exp.get("forbidden_text", []) if t in text]
    rep.add("forbidden_text", [Finding("TEXT_FORBIDDEN", f"forbidden text present: {t!r}") for t in forb])
    ph = []
    for pat in cfg["placeholders"]:
        m = re.search(pat, text, re.I if pat.startswith("Lorem") else 0)
        if m:
            ph.append(Finding("PLACEHOLDER", f"placeholder/unfinished marker {m.group(0)!r} found", ERROR, text[max(0, m.start() - 20):m.end() + 20].replace("\n", " ")))
    rep.add("placeholders", ph)
    if citations_check and exp.get("citations"):
        rep.add("citations", citation_findings(text))


def _alt_in(t: str, text: str, exp: dict) -> bool:
    return bool(exp.get("visual_order_text")) and t[::-1] in text


def citation_findings(text: str) -> list[Finding]:
    entries = {m.group(1) for m in re.finditer(r"(?m)^\s*(?:\d+\.\s*)?\\?\[(\d{1,3})\\?\]\s+\S", text)}
    body = re.sub(r"(?m)^\s*(?:\d+\.\s*)?\\?\[(\d{1,3})\\?\]\s+\S.*$", "", text)
    marks = set(re.findall(r"\[(\d{1,3})\]", body))
    f: list[Finding] = []
    if not entries:
        f.append(Finding("CITATIONS_MISSING", "citations required but no reference list entries ('[n] text') were found"))
    for m in sorted(marks - entries, key=int):
        f.append(Finding("CITATION_UNRESOLVED", f"citation marker [{m}] has no reference entry"))
    for m in sorted(entries - marks, key=int):
        f.append(Finding("CITATION_UNUSED", f"reference [{m}] is never cited", WARNING))
    if entries and not marks:
        f.append(Finding("CITATIONS_NOT_CITED", "reference list exists but no [n] marker is used in the text"))
    return f


# ------------------------------------------------------------------ HTML
class _Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str], int]] = []
        self.stack: list[str] = []
        self.balance: list[Finding] = []
        self.text: list[str] = []
        self.style: list[str] = []
        self._in_style = False
        self._skip_text = 0
        self.title = ""
        self._in_title = False
        self.labels_for: set[str] = set()
        self.link_stack: list[dict] = []
        self.link_text: list[tuple[dict, str]] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        self.tags.append((tag, a, self.getpos()[0]))
        if tag in BLOCK and not self._skip_text:
            self.text.append(NL)
        if tag == "style":
            self._in_style = True
        if tag in ("script", "style"):
            self._skip_text += 1
        if tag == "title":
            self._in_title = True
        if tag == "label" and "for" in a:
            self.labels_for.add(a["for"])
        if tag == "a":
            self.link_stack.append({"attrs": a, "text": []})
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if tag == "style":
            self._in_style = False
        if tag in ("script", "style"):
            self._skip_text = max(0, self._skip_text - 1)
        if tag == "title":
            self._in_title = False
        if tag == "a" and self.link_stack:
            d = self.link_stack.pop()
            self.link_text.append((d["attrs"], "".join(d["text"]).strip()))
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                if t == tag:
                    break
                if t not in OPTIONAL_END:
                    self.balance.append(Finding("NOT_WELL_FORMED", f"<{t}> not closed before </{tag}>", ERROR, f"line {self.getpos()[0]}"))
        else:
            if tag not in OPTIONAL_END:
                self.balance.append(Finding("NOT_WELL_FORMED", f"stray </{tag}>", ERROR, f"line {self.getpos()[0]}"))

    def handle_data(self, data):
        if self._in_style:
            self.style.append(data)
        elif self._in_title:
            self.title += data
        elif not self._skip_text:
            self.text.append(data)
            for d in self.link_stack:
                d["text"].append(data)

    def finish(self):
        for t in self.stack:
            if t not in OPTIONAL_END:
                self.balance.append(Finding("NOT_WELL_FORMED", f"<{t}> never closed", ERROR))


def _lum(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def contrast_ratio(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _hex(v: str):
    v = v.strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", v)
    if not m:
        return None
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def css_contrast(css: str) -> tuple[list[Finding], int]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules = re.findall(r"([^{}@]+)\{([^{}]*)\}", css)
    vars_: dict[str, str] = {}
    for sel, body in rules:
        if sel.strip() in (":root", "html", "body"):
            for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+)", body):
                vars_[m.group(1)] = m.group(2).strip()

    def res(v: str):
        v = v.strip()
        m = re.fullmatch(r"var\((--[\w-]+)\)", v)
        if m:
            v = vars_.get(m.group(1), "")
        return _hex(v)
    f: list[Finding] = []
    n = 0
    for sel, body in rules:
        decl = dict((k.strip().lower(), v.strip()) for k, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)", body))
        fg = res(decl["color"]) if "color" in decl else None
        bg = res(decl.get("background-color", decl.get("background", ""))) if ("background-color" in decl or "background" in decl) else None
        if fg and bg:
            n += 1
            r = contrast_ratio(fg, bg)
            if r < 4.5:
                f.append(Finding("CONTRAST", f"contrast ratio {r:.2f}:1 < 4.5:1 in rule '{sel.strip()[:40]}'", ERROR))
    return f, n


def validate_html(path: Path, rep: ValidationReport, expect: dict, cfg: dict) -> None:
    raw = path.read_bytes()
    try:
        src = raw.decode("utf-8")
    except UnicodeDecodeError:
        rep.add("encoding", [Finding("NOT_UTF8", "HTML is not valid UTF-8")])
        return
    p = _Scan()
    p.feed(src)
    p.close()
    p.finish()
    rep.add("well_formed", p.balance[:20], tags=len(p.tags))

    unsafe: list[Finding] = []
    external: list[Finding] = []
    for tag, a, line in p.tags:
        loc = f"line {line} <{tag}>"
        if tag in FORBIDDEN_ELEMENTS:
            unsafe.append(Finding("UNSAFE_ELEMENT", f"<{tag}> is not allowed in a sanitized artifact", ERROR, loc))
        if tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            unsafe.append(Finding("META_REFRESH", "meta refresh navigation is not allowed", ERROR, loc))
        for k, v in a.items():
            if k.startswith("on"):
                unsafe.append(Finding("EVENT_HANDLER", f"inline event handler '{k}' present", ERROR, loc))
            if k in URL_ATTRS:
                vals = [x.strip().split(" ")[0] for x in v.split(",")] if k == "srcset" else [v]
                for u in vals:
                    uu = _CTRL.sub("", u)
                    sch = urlsplit(uu).scheme.lower()
                    if sch in ("javascript", "vbscript"):
                        unsafe.append(Finding("JS_URL", f"{sch}: URL in {k}", ERROR, loc))
                    elif sch == "data" and not (tag == "img" and re.match(r"^data:image/(png|jpeg|gif|webp);base64,", uu)):
                        unsafe.append(Finding("DATA_URL", f"non-image data: URL in {k}", ERROR, loc))
                    elif sch in ("http", "https", "ftp", "file") or uu.startswith("//"):
                        if tag == "a" and k == "href" and sch in ("http", "https"):
                            external.append(Finding("EXTERNAL_LINK", f"external navigation link {uu[:60]}", INFO, loc))
                        else:
                            unsafe.append(Finding("EXTERNAL_RESOURCE", f"external reference {k}={uu[:60]!r}", ERROR, loc))
            if k == "style" and re.search(r"url\(|expression\(|@import|javascript:", css_unescape(v), re.I):
                unsafe.append(Finding("STYLE_URL", "inline style loads a URL or uses expression()", ERROR, loc))
    css = css_unescape("\n".join(p.style))
    if re.search(r"@import|url\(\s*['\"]?(?!data:image/)", css, re.I):
        unsafe.append(Finding("CSS_EXTERNAL", "stylesheet uses @import or url() to a non-data resource", ERROR))
    if re.search(r"expression\(|javascript:|behavior\s*:", css, re.I):
        unsafe.append(Finding("CSS_SCRIPTABLE", "stylesheet contains scriptable constructs", ERROR))
    rep.add("sanitized_no_unsafe_execution", unsafe)
    rep.add("no_external_resources", [f for f in unsafe if f.code in ("EXTERNAL_RESOURCE", "CSS_EXTERNAL", "STYLE_URL")], external_links=len(external))
    has_csp = any(t == "meta" and a.get("http-equiv", "").lower() == "content-security-policy" for t, a, _ in p.tags)
    rep.add("csp", [] if has_csp else [Finding("NO_CSP", "no Content-Security-Policy meta tag (recommended defence in depth)", WARNING)])

    # accessibility basics (DOM/static; not a screen-reader test)
    a11y: list[Finding] = []
    html_attrs = next((a for t, a, _ in p.tags if t == "html"), None)
    if html_attrs is None or not html_attrs.get("lang", "").strip():
        a11y.append(Finding("A11Y_LANG", "<html> has no lang attribute"))
    if not p.title.strip():
        a11y.append(Finding("A11Y_TITLE", "document has no <title>"))
    heads = [(int(t[1]), line) for t, _, line in p.tags if re.fullmatch(r"h[1-6]", t)]
    if not any(h == 1 for h, _ in heads):
        a11y.append(Finding("A11Y_H1", "no <h1> heading"))
    elif sum(1 for h, _ in heads if h == 1) > 1:
        a11y.append(Finding("A11Y_H1_MULTI", "more than one <h1>", WARNING))
    prev = 0
    for h, line in heads:
        if prev and h > prev + 1:
            a11y.append(Finding("A11Y_HEADING_SKIP", f"heading level jumps from h{prev} to h{h}", WARNING, f"line {line}"))
        prev = h
    for t, a, line in p.tags:
        if t == "img" and "alt" not in a:
            a11y.append(Finding("A11Y_IMG_ALT", "<img> without alt attribute", ERROR, f"line {line}"))
        if t in ("input", "select", "textarea") and a.get("type", "").lower() not in ("hidden", "submit", "button"):
            if not (a.get("id") in p.labels_for or a.get("aria-label") or a.get("aria-labelledby")):
                a11y.append(Finding("A11Y_LABEL", f"<{t}> has no associated label", ERROR, f"line {line}"))
    if not any(t == "main" or a.get("role") == "main" for t, a, _ in p.tags):
        a11y.append(Finding("A11Y_MAIN", "no <main> landmark", WARNING))
    for a, text in p.link_text:
        if "href" in a and not text and not a.get("aria-label"):
            a11y.append(Finding("A11Y_LINK_NAME", "link without accessible name", ERROR))
    ids = Counter(a["id"] for _, a, _ in p.tags if a.get("id"))
    a11y += [Finding("A11Y_DUP_ID", f"duplicate id {i!r}", ERROR) for i, c in ids.items() if c > 1]
    tabs = [1 for _, a, _ in p.tags if a.get("tabindex", "0").lstrip("-").isdigit() and int(a.get("tabindex", "0")) > 0]
    if tabs:
        a11y.append(Finding("A11Y_TABINDEX", "positive tabindex disrupts focus order", WARNING))
    if any(t == "table" for t, _, _ in p.tags) and not any(t == "th" for t, _, _ in p.tags):
        a11y.append(Finding("A11Y_TABLE_HEADERS", "table without <th> header cells", WARNING))
    rep.add("accessibility_static", a11y, note="static DOM checks only; not a screen-reader or keyboard test")
    cf, n = css_contrast(css)
    if n:
        rep.add("contrast_tokens", cf, pairs_checked=n)
    else:
        rep.not_verified("contrast_tokens", "no literal/var() foreground+background pair found to check")

    exp_dir = expect.get("direction")
    if exp_dir:
        d = (html_attrs or {}).get("dir", "")
        rep.add("direction", [] if d == exp_dir else [Finding("DIRECTION", f"expected dir={exp_dir!r} on <html>, found {d!r}")])
    elif has_hebrew("".join(p.text)) and (html_attrs or {}).get("dir") != "rtl":
        rep.add("direction", [Finding("RTL_MISSING", "Hebrew text but <html dir> is not rtl", WARNING)])
    text_checks(rep, "\n".join(re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in "".join(p.text).split("\n") if ln.strip()), expect, cfg)


# ------------------------------------------------------------------ Markdown
def validate_md(path: Path, rep: ValidationReport, expect: dict, cfg: dict) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        rep.add("encoding", [Finding("NOT_UTF8", "Markdown is not valid UTF-8")])
        return
    lines = text.split("\n")
    in_code, fence, body = False, "", []
    heads: list[tuple[int, str, int]] = []
    f_head: list[Finding] = []
    f_code: list[Finding] = []
    for n, ln in enumerate(lines, 1):
        m = re.match(r"^(`{3,}|~{3,})", ln)
        if m:
            if not in_code:
                in_code, fence = True, m.group(1)
            elif ln.startswith(fence):
                in_code = False
            continue
        if in_code:
            continue
        body.append((n, ln))
        h = re.match(r"^(#{1,6})(?:\s+(.*?))?\s*#*$", ln)
        if h:
            heads.append((len(h.group(1)), h.group(2) or "", n))
        elif re.match(r"^#{1,6}\S", ln):
            f_head.append(Finding("MD_HEADING_SPACE", "heading marker without space", WARNING, f"line {n}"))
    if in_code:
        f_code.append(Finding("MD_UNCLOSED_FENCE", "unclosed code fence"))
    rep.add("code_fences", f_code)
    if not heads:
        f_head.append(Finding("MD_NO_HEADING", "no headings"))
    if sum(1 for h in heads if h[0] == 1) != 1:
        f_head.append(Finding("MD_H1_COUNT", f"expected exactly one H1, found {sum(1 for h in heads if h[0] == 1)}", WARNING))
    prev = 0
    for lv, t, n in heads:
        if not t.strip():
            f_head.append(Finding("MD_EMPTY_HEADING", "empty heading", ERROR, f"line {n}"))
        if prev and lv > prev + 1:
            f_head.append(Finding("MD_HEADING_SKIP", f"heading jumps h{prev}->h{lv}", WARNING, f"line {n}"))
        prev = lv
    rep.add("headings", f_head, count=len(heads))
    links: list[Finding] = []
    base = path.parent
    for n, ln in body:
        for m in re.finditer(r"(?<!\\)\[([^\]]*)\]\(([^)\s]*)(?:\s+\"[^\"]*\")?\)", ln):
            label, url = m.group(1), m.group(2)
            sch = urlsplit(_CTRL.sub("", url)).scheme.lower()
            if not label.strip():
                links.append(Finding("MD_LINK_TEXT", "link with empty text", WARNING, f"line {n}"))
            if sch in ("javascript", "vbscript", "data", "file"):
                links.append(Finding("MD_UNSAFE_LINK", f"unsafe {sch}: link", ERROR, f"line {n}"))
            elif not sch and url and not url.startswith(("#", "//", "mailto:")):
                tgt = (base / url.split("#")[0].split("?")[0])
                if url.split("#")[0] and not tgt.exists():
                    links.append(Finding("MD_BROKEN_LINK", f"relative link target does not exist: {url}", WARNING, f"line {n}"))
        # a backslash-escaped '<' (what the renderer emits for untrusted text) is plain text, not markup
        ln_u = ln.replace("\\\\", "")  # drop escaped backslashes so `\\<script>` (real tag after a literal backslash) is still seen
        if re.search(r"(?<!\\)<\s*script\b|(?<!\\)<[^>]*\son\w+\s*=", ln_u, re.I):
            links.append(Finding("MD_RAW_SCRIPT", "raw script/event handler markup in Markdown", ERROR, f"line {n}"))
        elif re.search(r"(?<!\\)<\s*/?\s*(iframe|object|embed|form)\b", ln_u, re.I):
            links.append(Finding("MD_RAW_HTML", "raw active HTML element in Markdown", ERROR, f"line {n}"))
    rep.add("links_and_raw_html", links)
    tbl: list[Finding] = []
    i = 0
    while i < len(body):
        n, ln = body[i]
        if ln.strip().startswith("|") and i + 1 < len(body) and re.match(r"^\s*\|?\s*:?-{3,}", body[i + 1][1]):
            cols = len(re.split(r"(?<!\\)\|", ln.strip().strip("|")))
            j = i + 2
            while j < len(body) and body[j][1].strip().startswith("|"):
                c = len(re.split(r"(?<!\\)\|", body[j][1].strip().strip("|")))
                if c != cols:
                    tbl.append(Finding("MD_TABLE_COLS", f"table row has {c} cells, header has {cols}", ERROR, f"line {body[j][0]}"))
                j += 1
            i = j
        else:
            i += 1
    rep.add("tables", tbl)
    plain = "\n".join(ln for _, ln in body)
    text_checks(rep, re.sub(r"\\([\\`*_{}\[\]<>#|~])", r"\1", plain), expect, cfg)


# ------------------------------------------------------------------ SVG / Mermaid
SVG_NS = "{http://www.w3.org/2000/svg}"


def validate_svg(path: Path, rep: ValidationReport, expect: dict, cfg: dict, graph: dict | None) -> None:
    if lib_version("lxml") is None:
        rep.add("lxml", status=NOT_AVAILABLE, findings=[Finding("NOT_AVAILABLE", "lxml not installed", INFO)])
        return
    from lxml import etree
    raw = path.read_bytes()
    pre: list[Finding] = []
    if re.search(rb"<!ENTITY|<!DOCTYPE", raw, re.I):
        pre.append(Finding("SVG_DTD", "DOCTYPE/ENTITY declarations are not allowed (XXE/billion-laughs risk)"))
    if pre:
        rep.add("well_formed", pre)
        return
    try:
        root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False))
    except etree.XMLSyntaxError as exc:
        rep.add("well_formed", [Finding("SVG_NOT_WELL_FORMED", str(exc)[:200])])
        return
    rep.add("well_formed", [] if root.tag == SVG_NS + "svg" else [Finding("SVG_ROOT", f"root element is {root.tag}, not svg")])
    bad: list[Finding] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        name = etree.QName(el).localname
        if name in ("script", "foreignObject", "iframe", "object", "embed", "animate", "set", "animateTransform", "animateMotion"):
            bad.append(Finding("SVG_UNSAFE_ELEMENT", f"<{name}> not allowed", ERROR))
        for k, v in el.attrib.items():
            kl = etree.QName(k).localname.lower() if k.startswith("{") else k.lower()
            if kl.startswith("on"):
                bad.append(Finding("SVG_EVENT_HANDLER", f"event handler attribute {kl}", ERROR))
            if kl == "href" and not (v.startswith("#") or re.match(r"^data:image/(png|jpeg|gif|webp);base64,", v)):
                bad.append(Finding("SVG_EXTERNAL_REF", f"href to {v[:50]!r}", ERROR))
            if re.search(r"url\(\s*['\"]?(?!#)|javascript:", v, re.I):
                bad.append(Finding("SVG_EXTERNAL_REF", f"attribute {kl} references a non-local URL", ERROR))
    rep.add("sanitized_no_unsafe_execution", bad)
    has_title = root.find(SVG_NS + "title") is not None
    rep.add("accessibility_static", [] if has_title and root.get("viewBox") else [Finding("SVG_A11Y", "svg needs <title> and viewBox")])
    nodes = {g.get("data-id") for g in root.iter(SVG_NS + "g") if g.get("class") == "node"}
    edges = Counter((g.get("data-from"), g.get("data-to")) for g in root.iter(SVG_NS + "g") if g.get("class") == "edge")
    if graph is None:
        rep.not_verified("graph_consistency", "no graph spec supplied (use --spec) so nodes/edges could not be compared to the source of truth")
    else:
        f: list[Finding] = []
        exp_nodes = {n["id"] for n in graph["nodes"]}
        exp_edges = Counter((e["from"], e["to"]) for e in graph["edges"])
        for n in sorted(exp_nodes - nodes):
            f.append(Finding("SVG_NODE_MISSING", f"node {n} from the spec is not in the SVG"))
        for n in sorted(nodes - exp_nodes):
            f.append(Finding("SVG_NODE_EXTRA", f"SVG has node {n} that is not in the spec"))
        for e in (exp_edges - edges):
            f.append(Finding("SVG_EDGE_MISSING", f"edge {e[0]}->{e[1]} missing"))
        for e in (edges - exp_edges):
            f.append(Finding("SVG_EDGE_EXTRA", f"edge {e[0]}->{e[1]} not in the spec"))
        labels = {g.get("data-id"): "".join(g.find(SVG_NS + "text").itertext()) if g.find(SVG_NS + "text") is not None else "" for g in root.iter(SVG_NS + "g") if g.get("class") == "node"}
        for n in graph["nodes"]:
            if n["id"] in labels and labels[n["id"]] != n["label"]:
                f.append(Finding("SVG_LABEL", f"label of {n['id']} differs from the spec"))
        rep.add("graph_consistency", f, nodes=len(nodes), edges=sum(edges.values()))
    text = " ".join(root.itertext())
    text_checks(rep, text, expect, cfg, citations_check=False)


def validate_mermaid(path: Path, rep: ValidationReport, expect: dict, cfg: dict, graph: dict | None) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        rep.add("encoding", [Finding("NOT_UTF8", "not UTF-8")])
        return
    f: list[Finding] = []
    head = lines[0].strip() if lines else ""
    if not re.fullmatch(r"flowchart (TD|TB|LR|RL|BT)|mindmap", head):
        f.append(Finding("MMD_HEADER", f"unsupported or missing diagram header {head!r}"))
    if any(re.search(r"<\s*script|javascript:|\bclick\b|%%\{init", ln, re.I) for ln in lines):
        f.append(Finding("MMD_ACTIVE_CONTENT", "click handlers / init directives / script markup are not allowed"))
    rep.add("syntax", f)
    ids = set(re.findall(r"^\s*([A-Za-z]\w*)\[", "\n".join(lines), re.M))
    edges = Counter((a, b) for a, b in re.findall(r"^\s*([A-Za-z]\w*)\s+-->(?:\|[^|]*\|)?\s+([A-Za-z]\w*)\s*$", "\n".join(lines), re.M))
    if graph is None:
        rep.not_verified("graph_consistency", "no graph spec supplied")
    else:
        g: list[Finding] = []
        if ids != {n["id"] for n in graph["nodes"]}:
            g.append(Finding("MMD_NODES", "node ids differ from the spec"))
        if graph["layout"] == "flow" and edges != Counter((e["from"], e["to"]) for e in graph["edges"]):
            g.append(Finding("MMD_EDGES", "edges differ from the spec"))
        rep.add("graph_consistency", g, nodes=len(ids), edges=sum(edges.values()))
    rep.not_verified("mermaid_render", "Mermaid source was not rendered (mermaid is not installed); syntax checked structurally only")
