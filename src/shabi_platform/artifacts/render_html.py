"""HTML report/dashboard renderer. Every value is escaped; ``html`` blocks go through the allowlist sanitizer.
The page ships a restrictive CSP meta tag, no scripts, no external resources, and WCAG-AA contrast tokens."""
from __future__ import annotations

import html as _h

from .render_md import neutralize_cell
from .sanitize import sanitize_html

CSS = """:root{--fg:#1a1a1a;--bg:#ffffff;--muted:#4a4a4a;--accent:#0b4f8a;--card:#f1f4f7;--border:#8a949e;--bar:#0b4f8a}
*{box-sizing:border-box}
body{margin:0;padding:0 1rem;font-family:system-ui,-apple-system,"Segoe UI",Arial,sans-serif;line-height:1.55;color:var(--fg);background:var(--bg)}
main{max-width:56rem;margin:0 auto;padding:1.5rem 0 3rem}
h1,h2,h3,h4,h5,h6{line-height:1.25;color:var(--fg)}
.skip{position:absolute;inset-inline-start:0;top:0;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skip:focus{width:auto;height:auto;clip:auto;background:var(--bg);color:var(--accent);padding:.5rem}
a{color:var(--accent)}
.muted{color:var(--muted)}
table{border-collapse:collapse;width:100%;margin:1rem 0}
th,td{border:1px solid var(--border);padding:.4rem .6rem;text-align:start}
th{background:var(--card);color:var(--fg)}
pre,code{background:var(--card);color:var(--fg);font-family:ui-monospace,Consolas,monospace}
pre{padding:.75rem;overflow:auto;white-space:pre-wrap}
blockquote{margin:1rem 0;padding:.25rem 1rem;border-inline-start:4px solid var(--accent);background:var(--card);color:var(--fg)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:.75rem;margin:1rem 0}
.kpi{background:var(--card);color:var(--fg);border:1px solid var(--border);border-radius:6px;padding:.75rem}
.kpi .v{font-size:1.6rem;font-weight:700;color:var(--accent)}
.kpi .l{color:var(--muted)}
@media (max-width:600px){main{padding-top:1rem}}
"""
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"


def esc(s) -> str:
    return _h.escape(str(s), quote=True)


def _bars_svg(title: str, items: list[dict], lang: str) -> str:
    mx = max([float(i["value"]) for i in items] + [1e-9])
    row_h, left, width = 28, 160, 640
    h = row_h * len(items) + 10
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {h}" role="img" aria-label="{esc(title or "chart")}" width="100%">',
             f"<title>{esc(title or 'chart')}</title>"]
    for n, it in enumerate(items):
        y = n * row_h + 4
        bw = max(1.0, (float(it["value"]) / mx) * (width - left - 70))
        parts.append(f'<text x="{left - 8}" y="{y + 17}" text-anchor="end" font-size="13" fill="#1a1a1a">{esc(it["label"])}</text>')
        parts.append(f'<rect x="{left}" y="{y + 3}" width="{bw:.1f}" height="18" fill="#0b4f8a"/>')
        parts.append(f'<text x="{left + bw + 6:.1f}" y="{y + 17}" font-size="13" fill="#1a1a1a">{esc(it["value"])}</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_block(b: dict, cfg: dict, lang: str) -> str:
    t = b["type"]
    if t == "heading":
        lv = min(6, b["level"] + 1)  # the document title owns h1
        return f"<h{lv}>{esc(b['text'])}</h{lv}>"
    if t == "paragraph":
        return f"<p>{esc(b['text'])}</p>"
    if t in ("bullets", "numbered"):
        tag = "ul" if t == "bullets" else "ol"
        return f"<{tag}>" + "".join(f"<li>{esc(i)}</li>" for i in b["items"]) + f"</{tag}>"
    if t == "table":
        cap = f"<caption>{esc(b['caption'])}</caption>" if b.get("caption") else ""
        head = "".join(f'<th scope="col">{esc(neutralize_cell(c))}</th>' for c in b["header"])
        body = "".join("<tr>" + "".join(f"<td>{esc(neutralize_cell(c))}</td>" for c in r) + "</tr>" for r in b["rows"])
        return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    if t == "code":
        return f'<pre dir="ltr"><code>{esc(b["text"])}</code></pre>'
    if t == "quote":
        return f"<blockquote><p>{esc(b['text'])}</p></blockquote>"
    if t == "kpi":
        cards = "".join(f'<div class="kpi"><div class="v">{esc(i["value"])}</div><div class="l">{esc(i["label"])}</div></div>' for i in b["items"])
        return f'<section class="kpis" aria-label="{esc(b.get("title") or "KPIs")}">{cards}</section>'
    if t == "bars":
        return f"<figure>{_bars_svg(b.get('title', ''), b['items'], lang)}<figcaption>{esc(b.get('title', ''))}</figcaption></figure>"
    if t == "citations":
        return "<ol class=\"refs\">" + "".join(f'<li id="ref-{esc(i["id"])}">[{esc(i["id"])}] {esc(i["text"])}</li>' for i in b["items"]) + "</ol>"
    if t == "html":
        clean, _ = sanitize_html(b["content"], allow_external_links=cfg["html"]["allow_external_links"], allow_data_images=cfg["html"]["allow_data_images"],
                                 max_data_image_bytes=cfg["html"]["max_data_image_bytes"])
        return f"<div>{clean}</div>"
    return ""  # pagebreak has no HTML meaning


def render_html(doc: dict, cfg: dict) -> bytes:
    lang, direction = doc["language"], doc["direction"]
    body = "\n".join(render_block(b, cfg, lang) for b in doc["blocks"])
    sub = f'<p class="muted">{esc(doc["subtitle"])}</p>' if doc.get("subtitle") else ""
    page = (f'<!doctype html>\n<html lang="{lang}" dir="{direction}">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<meta http-equiv="Content-Security-Policy" content="{esc(CSP)}">\n<title>{esc(doc["title"])}</title>\n<style>{CSS}</style>\n</head>\n'
            f'<body>\n<a class="skip" href="#main">Skip to content</a>\n<main id="main">\n<h1>{esc(doc["title"])}</h1>\n{sub}\n{body}\n</main>\n</body>\n</html>\n')
    return page.encode("utf-8")
