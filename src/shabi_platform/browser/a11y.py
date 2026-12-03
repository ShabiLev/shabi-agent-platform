"""DOM-based accessibility checks (WCAG-inspired subset). This is NOT axe-core and NOT a screen-reader test:
it catches mechanical defects (lang, names, labels, contrast on solid backgrounds, heading structure) only."""
from __future__ import annotations

JS = r"""
() => {
  const out = [];
  const add = (rule, severity, message, el) => {
    let sel = '';
    if (el) { sel = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).join('.') : ''); }
    out.push({rule, severity, message, selector: sel.slice(0, 80)});
  };
  const html = document.documentElement;
  if (!(html.getAttribute('lang') || '').trim()) add('html-lang', 'error', '<html> has no lang attribute', html);
  if (!(document.title || '').trim()) add('document-title', 'error', 'document has no <title>', null);
  const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')];
  const h1 = heads.filter(h => h.tagName === 'H1').length;
  if (h1 === 0) add('page-h1', 'error', 'no <h1>', null);
  if (h1 > 1) add('page-h1-multiple', 'warning', 'more than one <h1>', null);
  let prev = 0;
  for (const h of heads) { const l = +h.tagName[1]; if (prev && l > prev + 1) add('heading-order', 'warning', `heading level jumps h${prev}->h${l}`, h); prev = l; }
  for (const im of document.querySelectorAll('img')) if (!im.hasAttribute('alt')) add('img-alt', 'error', '<img> without alt', im);
  const name = el => (el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.textContent || el.getAttribute('title') || '').trim();
  for (const b of document.querySelectorAll('button,[role=button]')) if (!name(b) && !b.querySelector('img[alt]:not([alt=""])')) add('button-name', 'error', 'button without accessible name', b);
  for (const a of document.querySelectorAll('a[href]')) if (!name(a) && !a.querySelector('img[alt]:not([alt=""])')) add('link-name', 'error', 'link without accessible name', a);
  for (const c of document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]),select,textarea')) {
    const lab = (c.id && document.querySelector(`label[for="${CSS.escape(c.id)}"]`)) || c.closest('label') || c.getAttribute('aria-label') || c.getAttribute('aria-labelledby');
    if (!lab) add('form-label', 'error', 'form control without label', c);
  }
  const ids = {};
  for (const e of document.querySelectorAll('[id]')) ids[e.id] = (ids[e.id] || 0) + 1;
  for (const k in ids) if (ids[k] > 1) add('duplicate-id', 'error', `duplicate id "${k}"`, null);
  if (!document.querySelector('main,[role=main]')) add('landmark-main', 'warning', 'no <main> landmark', null);
  for (const e of document.querySelectorAll('[tabindex]')) if (+e.getAttribute('tabindex') > 0) add('tabindex-positive', 'warning', 'positive tabindex', e);
  const vp = document.querySelector('meta[name=viewport]');
  if (vp && /user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*1(\.0)?\b/.test(vp.content)) add('viewport-zoom', 'error', 'viewport disables zooming', null);
  const lang = (html.getAttribute('lang') || '').toLowerCase();
  if (lang.startsWith('he') && (html.getAttribute('dir') || '').toLowerCase() !== 'rtl') add('rtl-direction', 'error', 'Hebrew page without dir=rtl', html);
  // contrast on solid backgrounds
  const rgb = s => { const m = s.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(',').map(x => parseFloat(x)); return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1}; };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const bgOf = el => { for (let e = el; e; e = e.parentElement) { const cs = getComputedStyle(e); if (cs.backgroundImage !== 'none') return null; const c = rgb(cs.backgroundColor); if (c && c.a === 1) return c; } return {r: 255, g: 255, b: 255, a: 1}; };
  let checked = 0, flagged = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  while (walker.nextNode()) {
    const n = walker.currentNode; const el = n.parentElement;
    if (!el || seen.has(el) || !n.textContent.trim()) continue; seen.add(el);
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || el.closest('script,style,noscript')) continue;
    const fg = rgb(cs.color); const bg = bgOf(el);
    if (!fg || !bg || fg.a < 1) continue;
    checked++;
    const l1 = lum(fg), l2 = lum(bg); const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    const size = parseFloat(cs.fontSize); const bold = parseInt(cs.fontWeight) >= 700;
    const need = (size >= 24 || (bold && size >= 18.66)) ? 3 : 4.5;
    if (ratio < need && flagged < 20) { flagged++; add('color-contrast', 'error', `contrast ${ratio.toFixed(2)}:1 < ${need}:1`, el); }
  }
  return {violations: out, contrast_checked: checked};
}
"""


def run_a11y(page) -> dict:
    """Run the DOM rules in the page (evaluated from the driver; the page itself gets no new script)."""
    res = page.evaluate(JS)
    viol = res["violations"]
    return {"violations": viol, "errors": [v for v in viol if v["severity"] == "error"], "contrast_checked": res["contrast_checked"],
            "engine": "shabi-dom-rules/1 (not axe-core)"}


# ------------------------------------------------------------------ axe-core (operator-supplied, hash-pinned, never fetched)
class AxeError(ValueError):
    """The axe-core source is missing or does not match its pinned sha256."""


def load_axe_source(path, expected_sha256: str) -> str:
    """Read a LOCAL axe.min.js and verify its sha256 against the pin. axe-core is never downloaded or loaded from a CDN by this package;
    the pinned copy used by the test suite is tests/browser/vendor/axe.min.js (see docs/release/v0.4.0/intake/axe-core.md)."""
    import hashlib
    from pathlib import Path
    p = Path(path)
    if not p.is_file():
        raise AxeError(f"axe-core source not found: {p}")
    data = p.read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if got != str(expected_sha256).lower():
        raise AxeError(f"axe-core sha256 mismatch: {got} != pinned {expected_sha256}")
    return data.decode("utf-8")


_AXE_RUN = """async (args) => {
  const ctx = args.selector ? document.querySelector(args.selector) : document;
  const r = await axe.run(ctx, {resultTypes: ['violations']});
  return r.violations.map(v => ({id: v.id, impact: v.impact, help: v.help, helpUrl: v.helpUrl,
                                 nodes: v.nodes.slice(0, 10).map(n => ({selector: n.target.join(' '), summary: (n.failureSummary || '').slice(0, 200)}))}));
}"""


def run_axe(page, axe_source: str, *, impacts=("serious", "critical"), selector: str | None = None) -> dict:
    """Run axe-core in the page via the driver (CDP evaluate; the page CSP is not relaxed) and report violations WITH selectors."""
    page.evaluate(axe_source)
    allv = page.evaluate(_AXE_RUN, {"selector": selector})
    selected = [v for v in allv if v["impact"] in impacts]
    version = page.evaluate("axe.version")
    return {"engine": f"axe-core {version}", "violations": selected, "all_violation_count": len(allv),
            "selectors": sorted({n["selector"] for v in selected for n in v["nodes"]})}
