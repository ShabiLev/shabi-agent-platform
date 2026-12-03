"""Uniform adapters for the built-in renderers listed in config/artifacts.yaml.

Contract (every registry ``function``): ``fn(norm, cfg, created) -> bytes | (bytes, info) | (bytes, info, companions)``.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any


def docx(norm: dict, cfg: dict, created: datetime):
    from .render_docx import render_docx
    return render_docx(norm, cfg, created)


def pdf(norm: dict, cfg: dict, created: datetime):
    from .render_pdf import render_pdf
    return render_pdf(norm, cfg, created)


def html(norm: dict, cfg: dict, created: datetime):
    from .render_html import render_html
    return render_html(norm, cfg)


def md(norm: dict, cfg: dict, created: datetime):
    from .render_md import render_md
    return render_md(norm, cfg)


def xlsx(norm: dict, cfg: dict, created: datetime):
    from .render_xlsx import render_xlsx
    return render_xlsx(norm, cfg, created)


def pptx(norm: dict, cfg: dict, created: datetime):
    from .render_pptx import render_pptx
    return render_pptx(norm, cfg, created)


def svg(norm: dict, cfg: dict, created: datetime) -> tuple[bytes, dict[str, Any], list[tuple[str, bytes]]]:
    from .render_diagram import render_mermaid, render_svg
    return render_svg(norm), {}, [("mmd", render_mermaid(norm))]


def mmd(norm: dict, cfg: dict, created: datetime):
    from .render_diagram import render_mermaid
    return render_mermaid(norm)
