"""Allowlist HTML sanitizer (stdlib only). Untrusted markup is rebuilt from tokens: nothing is passed through verbatim.

Removed: script/style/iframe/object/embed/template/noscript/svg/math content, comments, doctype, event-handler and style
attributes, javascript:/vbscript:/data: (non-image) URLs, every external resource (img/src to http, link, base, meta, form).
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

ALLOWED_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption", "a", "strong",
                "em", "b", "i", "u", "code", "pre", "blockquote", "br", "hr", "div", "span", "section", "article", "header", "footer", "main", "nav",
                "figure", "figcaption", "img", "dl", "dt", "dd", "details", "summary", "small", "sub", "sup", "mark", "abbr", "time", "q", "cite"}
VOID = {"br", "hr", "img"}
DROP_WITH_CONTENT = {"script", "style", "iframe", "object", "embed", "template", "noscript", "svg", "math", "head", "title", "frameset", "applet", "audio", "video", "canvas", "select", "textarea", "button"}
GLOBAL_ATTRS = {"id", "lang", "dir", "title", "role", "aria-label", "aria-labelledby", "aria-describedby", "aria-hidden", "class"}
TAG_ATTRS = {"a": {"href"}, "img": {"src", "alt", "width", "height"}, "th": {"scope", "colspan", "rowspan", "headers"}, "td": {"colspan", "rowspan", "headers"},
             "time": {"datetime"}, "abbr": set(), "ol": {"start"}, "details": {"open"}}
_CTRL = re.compile(r"[\x00-\x20   ​-‏﻿]+")
_DATA_IMG = re.compile(r"^data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$")
_CLASS_OK = re.compile(r"^[A-Za-z0-9_\- ]{0,80}$")


_CSS_ESC = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\r\n\f]?|([^\n\r\f0-9a-fA-F])|\n)")


def css_unescape(css: str) -> str:
    """Resolve CSS escapes (backslash-hex such as ``u\72l(``) and drop comments so keyword checks see the real text."""
    def rep(m):
        if m.group(1):
            cp = int(m.group(1), 16)
            return chr(cp) if 0 < cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF else "�"
        return m.group(2) or ""
    out = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return _CSS_ESC.sub(rep, out)


def _safe_href(value: str, allow_external: bool) -> str | None:
    if "\\" in value:  # backslash forms (\host, /\evil.com, http:\x) are normalised to '/' by browsers: never trust them
        return None
    v = _CTRL.sub("", value)
    if not v or "\\" in v:
        return None
    if v.startswith("#"):
        return v
    parts = urlsplit(v)
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        if not (allow_external and parts.netloc):
            return None
        if "@" in parts.netloc:  # userinfo: a trusted-looking name before the "@" hides the real host
            return None
        try:
            parts.port  # noqa: B018 - raises ValueError on a bad port
        except ValueError:
            return None
        return v
    if scheme == "mailto":
        return v
    if scheme:  # javascript:, vbscript:, data:, file:, blob: ...
        return None
    if v.startswith("//"):
        return None
    return v  # relative reference


class _Sanitizer(HTMLParser):
    def __init__(self, allow_external: bool, allow_data_images: bool, max_img: int):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip: str | None = None
        self.skip_depth = 0
        self.allow_external, self.allow_data_images, self.max_img = allow_external, allow_data_images, max_img
        self.removed: list[str] = []

    def _attrs(self, tag, attrs):
        keep = []
        allowed = GLOBAL_ATTRS | TAG_ATTRS.get(tag, set())
        for name, value in attrs:
            name = name.lower()
            value = value or ""
            if name.startswith("on") or name == "style" or name not in allowed:
                self.removed.append(f"{tag}[{name}]")
                continue
            if name == "href":
                v = _safe_href(value, self.allow_external)
                if v is None:
                    self.removed.append(f"{tag}[href]")
                    continue
                value = v
            elif name == "src":
                v = _CTRL.sub("", value)
                if not (self.allow_data_images and _DATA_IMG.match(v) and len(v) <= self.max_img * 4 // 3 + 64):
                    self.removed.append("img[src]")
                    return None  # an <img> without a local data source is dropped entirely
                value = v
            elif name == "class" and not _CLASS_OK.match(value):
                continue
            elif name == "dir" and value.lower() not in ("rtl", "ltr", "auto"):
                continue
            keep.append((name, value))
        if tag == "a":
            keep = [(n, v) for n, v in keep if n != "rel"] + [("rel", "noopener noreferrer nofollow")]
        if tag == "img" and not any(n == "alt" for n, _ in keep):
            keep.append(("alt", ""))
        return keep

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.skip:
            if tag == self.skip:
                self.skip_depth += 1
            return
        if tag in DROP_WITH_CONTENT:
            self.skip, self.skip_depth = tag, 1
            self.removed.append(tag)
            return
        if tag not in ALLOWED_TAGS:
            self.removed.append(tag)
            return  # unknown/unsafe element dropped, its text content is kept
        keep = self._attrs(tag, attrs)
        if keep is None:
            return
        a = "".join(f' {n}="{html.escape(v, quote=True)}"' for n, v in keep)
        if tag in VOID:
            self.out.append(f"<{tag}{a}>")
        else:
            self.out.append(f"<{tag}{a}>")
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID and not self.skip and tag.lower() in ALLOWED_TAGS and self.stack and self.stack[-1] == tag.lower():
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip:
            if tag == self.skip:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skip = None
            return
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def handle_comment(self, data):
        self.removed.append("comment")

    def handle_decl(self, decl):
        self.removed.append("declaration")

    def handle_pi(self, data):
        self.removed.append("processing-instruction")

    def unknown_decl(self, data):
        self.removed.append("cdata")

    def close(self):
        super().close()
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")


def sanitize_html(markup: str, *, allow_external_links: bool = True, allow_data_images: bool = True, max_data_image_bytes: int = 200_000) -> tuple[str, list[str]]:
    """Return ``(clean_fragment, removed_items)``. The fragment contains only allowlisted, re-escaped markup."""
    p = _Sanitizer(allow_external_links, allow_data_images, max_data_image_bytes)
    p.feed(markup)
    p.close()
    return "".join(p.out), p.removed
