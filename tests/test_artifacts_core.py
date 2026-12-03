"""Artifact Engine core (no optional libraries needed): paths, spec limits, sanitizer, formulas, templates, media, config."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from shabi_platform.artifacts import paths as P
from shabi_platform.artifacts import spec as S
from shabi_platform.artifacts import templates as T
from shabi_platform.artifacts.config import DEFAULTS, load_config
from shabi_platform.artifacts.formula import Unsupported, evaluate, is_supported, round_half_up, tokenize
from shabi_platform.artifacts.media import MediaRequest, NotConnectedProvider, get_provider, validate_media_file
from shabi_platform.artifacts.render_diagram import render_mermaid, render_svg
from shabi_platform.artifacts.render_md import render_md
from shabi_platform.artifacts.sanitize import sanitize_html
from shabi_platform.artifacts.types import (ArtifactError, Finding, LibraryMissing, ValidationReport, clean_text, has_hebrew, lib_status, lib_version, require)
from shabi_platform.schemas import load_json_schema

LIM = load_config()["limits"]
CFG = load_config()


# ------------------------------------------------------------------ paths
@pytest.mark.parametrize("bad", ["../x.docx", "a/../../x.docx", "/abs/x.docx", "C:/x.docx", "C:x.docx", "\\\\srv\\share\\x.docx", "a\\b.docx", "x.docx:ads", "CON", "con.txt",
                                 "NUL.docx", "COM1.pdf", "lpt9", "a/aux/b.docx", "trail.", "sp ace .docx ", ".hidden.docx", "a//b.docx", "", "   ", "~/x.docx",
                                 "a/b/c/d/e/f.docx", "x" * 300, "bad|name.docx", "q?.docx", 'q".docx', "x\x00y.docx"])
def test_rejects_unsafe_names(bad, tmp_path):
    with pytest.raises(ArtifactError):
        P.resolve_output(tmp_path, bad)


@pytest.mark.parametrize("good", ["a.docx", "report-he.pdf", "sub/dir/x.xlsx", "דוח.docx", "a b.docx", "v1.2.3.md"])
def test_accepts_safe_names(good, tmp_path):
    t = P.resolve_output(tmp_path, good)
    assert Path(os.path.realpath(t)).is_relative_to(Path(os.path.realpath(tmp_path)))


def test_symlink_dir_escape_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    link = root / "ln"
    from linkutil import make_dir_link
    if make_dir_link(link, outside) is None:
        pytest.skip("neither a symlink nor a junction can be created here")
    with pytest.raises(ArtifactError):
        P.resolve_output(root, "ln/x.docx")


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions are Windows-only")
def test_junction_escape_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "jn"), str(outside)], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("cannot create junction")
    assert P.is_link_or_junction(root / "jn")
    with pytest.raises(ArtifactError):
        P.resolve_output(root, "jn/x.docx")
    assert not (outside / "x.docx").exists()


def test_write_atomic_no_overwrite_without_flag(tmp_path):
    f = tmp_path / "a.bin"
    P.write_atomic(f, b"one")
    with pytest.raises(ArtifactError):
        P.write_atomic(f, b"two")
    assert f.read_bytes() == b"one"
    P.write_atomic(f, b"two", overwrite=True)
    assert f.read_bytes() == b"two"


def test_write_atomic_leaves_no_temp_files(tmp_path):
    P.write_atomic(tmp_path / "a.bin", b"x")
    assert [p.name for p in tmp_path.iterdir()] == ["a.bin"]


def test_write_atomic_refuses_link_target(tmp_path):
    real = tmp_path / "real.bin"
    real.write_bytes(b"orig")
    ln = tmp_path / "ln.bin"
    try:
        os.symlink(real, ln)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted")
    with pytest.raises(ArtifactError):
        P.write_atomic(ln, b"evil", overwrite=True)
    assert real.read_bytes() == b"orig"


def test_normalize_zip_is_deterministic():
    import io
    import time
    import zipfile
    def mk():
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("a.txt", "hello")
        return b.getvalue()
    a = P.normalize_zip(mk())
    time.sleep(1.1)
    assert a == P.normalize_zip(mk())


def test_sha256_helpers(tmp_path):
    f = tmp_path / "x"
    f.write_bytes(b"abc")
    assert P.sha256_file(f) == P.sha256_bytes(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


# ------------------------------------------------------------------ types / config
def test_lib_status_and_require():
    st = lib_status()
    assert set(st) >= {"docx", "openpyxl", "pptx", "reportlab", "pypdf", "PIL", "lxml"}
    assert lib_version("definitely_not_a_module_xyz") is None
    with pytest.raises(LibraryMissing) as e:
        require("definitely_not_a_module_xyz")
    assert "NOT_AVAILABLE" in str(e.value)


def test_core_import_does_not_import_optional_libs():
    code = "import sys, shabi_platform.artifacts; bad=[m for m in ('docx','openpyxl','pptx','reportlab','pypdf','PIL','playwright') if m in sys.modules]; print(bad)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1]).stdout.strip()
    assert out == "[]"


def test_clean_text_strips_control_chars_and_bounds():
    assert clean_text("a\x00b\x0bc\x1fd") == "abcd"
    assert len(clean_text("x" * 500, 10)) == 10


def test_has_hebrew():
    assert has_hebrew("שלום") and not has_hebrew("hello")


def test_validation_report_status_logic():
    r = ValidationReport("md")
    r.add("a")
    assert r.status == "PASS"
    r.not_verified("b", "no renderer")
    assert r.status == "PASS" and r.to_dict()["not_verified"] == ["b"]
    r.add("c", [Finding("X", "bad")])
    assert r.status == "FAIL" and r.codes() == {"NOT_VERIFIED", "X"}


def test_config_defaults_match_file():
    cfg = load_config()
    assert cfg["output"]["overwrite"] is False
    assert cfg["media"]["provider"] == "not-connected"
    for k in DEFAULTS["limits"]:
        assert k in cfg["limits"]


def test_config_missing_file_falls_back(tmp_path):
    assert load_config(tmp_path / "nope.yaml")["limits"] == DEFAULTS["limits"]


def test_config_override(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("limits:\n  max_blocks: 3\n", encoding="utf-8")
    assert load_config(p)["limits"]["max_blocks"] == 3


# ------------------------------------------------------------------ templates + schemas
def test_all_templates_valid_and_ids_unique():
    t = T.discover()
    assert len(t) >= 9
    assert {"qa-report", "architecture-doc", "requirements-doc", "kpi-dashboard", "data-workbook", "status-deck", "flow-diagram", "mind-map", "generic-report"} <= set(t)


def test_template_unknown_id():
    with pytest.raises(ArtifactError):
        T.get_template("nope")


def test_template_schema_rejects_bad(tmp_path):
    (tmp_path / "x.yaml").write_text("id: x\nversion: 1\n", encoding="utf-8")
    with pytest.raises(ArtifactError):
        T.discover(tmp_path)


def test_template_id_must_match_filename(tmp_path):
    d = yaml.safe_load((T.TEMPLATE_DIR / "qa-report.yaml").read_text(encoding="utf-8"))
    (tmp_path / "other.yaml").write_text(yaml.safe_dump(d), encoding="utf-8")
    with pytest.raises(ArtifactError, match="must match"):
        T.discover(tmp_path)


def test_template_format_must_fit_kind(tmp_path):
    d = yaml.safe_load((T.TEMPLATE_DIR / "kpi-dashboard.yaml").read_text(encoding="utf-8"))
    d["formats"] = ["docx"]
    (tmp_path / "kpi-dashboard.yaml").write_text(yaml.safe_dump(d), encoding="utf-8")
    with pytest.raises(ArtifactError, match="not valid for kind"):
        T.discover(tmp_path)


def test_template_required_sections_enforced():
    tpl = T.get_template("qa-report")
    probs = T.check_spec_against_template(tpl, {"language": "en", "blocks": [{"type": "heading", "level": 1, "text": "Summary"}]}, "docx")
    assert probs and "missing required sections" in probs[0]
    assert T.check_spec_against_template(tpl, {"language": "en", "blocks": [{"type": "heading", "level": 1, "text": "Summary"}]}, "xlsx")


def test_template_language_and_format_support():
    tpl = T.get_template("kpi-dashboard")
    assert any("formats" in p for p in T.check_spec_against_template(tpl, {"blocks": []}, "docx"))
    assert any("kpi" in p for p in T.check_spec_against_template(tpl, {"language": "en", "blocks": [{"type": "paragraph", "text": "x"}]}, "html"))


def test_artifact_schema_is_valid_json_schema():
    Draft202012Validator.check_schema(load_json_schema("artifact.schema.json"))
    Draft202012Validator.check_schema(load_json_schema("artifact-template.schema.json"))
    Draft202012Validator.check_schema(load_json_schema("browser-scenario.schema.json"))


def _meta():
    return {"schema": "shabi-artifact/1", "kind": "report", "format": "docx", "title": "t", "language": "he", "direction": "rtl", "template": "generic-report", "version": 1,
            "path": "a.docx", "checksum": {"algorithm": "sha256", "value": "a" * 64}, "size": 10,
            "provenance": {"generator": "g", "inputs_hash": "b" * 64, "created": "2026-01-01T00:00:00Z", "tool_versions": {"python": "3.12"}}}


def test_artifact_schema_accepts_valid_meta():
    assert not list(Draft202012Validator(load_json_schema("artifact.schema.json")).iter_errors(_meta()))


@pytest.mark.parametrize("mut", [{"path": "../x.docx"}, {"path": "/etc/x"}, {"path": "a:b"}, {"format": "exe"}, {"kind": "malware"}, {"checksum": {"algorithm": "md5", "value": "a" * 64}},
                                 {"checksum": {"algorithm": "sha256", "value": "xyz"}}, {"language": "fr"}, {"version": 0}, {"extra": 1}, {"schema": "other"}])
def test_artifact_schema_rejects_bad_meta(mut):
    m = {**_meta(), **mut}
    assert list(Draft202012Validator(load_json_schema("artifact.schema.json")).iter_errors(m))


# ------------------------------------------------------------------ spec limits and validation
def _doc(**kw):
    d = {"title": "T", "blocks": [{"type": "paragraph", "text": "x"}]}
    d.update(kw)
    return d


def test_doc_spec_requires_title_and_blocks():
    for bad in ({}, {"title": ""}, {"title": "t"}, {"title": "t", "blocks": []}, {"title": "t", "blocks": "x"}):
        with pytest.raises(ArtifactError):
            S.normalize_doc(bad, LIM)


def test_doc_spec_rejects_unknown_block_and_language():
    with pytest.raises(ArtifactError):
        S.normalize_doc(_doc(blocks=[{"type": "script", "text": "x"}]), LIM)
    with pytest.raises(ArtifactError):
        S.normalize_doc(_doc(language="fr"), LIM)


def test_doc_spec_oversized_rejected():
    with pytest.raises(ArtifactError, match="too large"):
        S.check_size({"title": "x" * (LIM["max_spec_bytes"] + 1)}, LIM)
    with pytest.raises(ArtifactError, match="too many blocks"):
        S.normalize_doc(_doc(blocks=[{"type": "paragraph", "text": "x"}] * (LIM["max_blocks"] + 1)), LIM)


def test_doc_spec_text_is_cleaned_and_bounded():
    n = S.normalize_doc(_doc(blocks=[{"type": "paragraph", "text": "a\x00b" + "z" * (LIM["max_text_chars"] + 50)}]), LIM)
    assert "\x00" not in n["blocks"][0]["text"] and len(n["blocks"][0]["text"]) <= LIM["max_text_chars"]


def test_doc_spec_table_shape_enforced():
    with pytest.raises(ArtifactError):
        S.normalize_doc(_doc(blocks=[{"type": "table", "header": ["a", "b"], "rows": [[1]]}]), LIM)


def test_workbook_spec_rules():
    ok = {"title": "t", "sheets": [{"name": "S", "header": ["a"], "rows": [[1]]}]}
    assert S.normalize_workbook(ok, LIM)["sheets"][0]["decimals"] == 2
    for name in ("", "x" * 32, "a/b", "a[b", "a:b", "'q"):
        bad = {"title": "t", "sheets": [{"name": name, "header": ["a"], "rows": [[1]]}]}
        with pytest.raises(ArtifactError):
            S.normalize_workbook(bad, LIM)
    with pytest.raises(ArtifactError, match="duplicate"):
        S.normalize_workbook({"title": "t", "sheets": [{"name": "S", "header": ["a"], "rows": []}, {"name": "s", "header": ["a"], "rows": []}]}, LIM)
    with pytest.raises(ArtifactError):
        S.normalize_workbook({"title": "t", "sheets": [{"name": "S", "header": ["a"], "rows": [[{"formula": "=1", "x": 1}]]}]}, LIM)


def test_graph_spec_rules():
    ok = {"title": "g", "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}], "edges": [{"from": "A", "to": "B"}]}
    assert S.normalize_graph(ok, LIM)["layout"] == "flow"
    for mut in ({"nodes": [{"id": "1a", "label": "x"}]}, {"nodes": [{"id": "A", "label": "x"}, {"id": "A", "label": "y"}]}, {"nodes": [{"id": "end", "label": "x"}]},
                {"nodes": [{"id": "A", "label": " "}]}, {"edges": [{"from": "A", "to": "Z"}]}, {"direction": "XX"}, {"nodes": [{"id": "A b", "label": "x"}]}):
        with pytest.raises(ArtifactError):
            S.normalize_graph({**ok, **mut}, LIM)


def test_graph_too_large():
    nodes = [{"id": f"n{i}", "label": "x"} for i in range(LIM["max_nodes"] + 1)]
    with pytest.raises(ArtifactError, match="too large"):
        S.normalize_graph({"title": "g", "nodes": nodes, "edges": []}, LIM)


def test_mindmap_flatten():
    g = S.normalize_graph({"title": "m", "root": {"label": "r", "children": [{"label": "a", "children": [{"label": "a1"}]}, {"label": "b"}]}}, LIM)
    assert g["layout"] == "mindmap" and len(g["nodes"]) == 4 and len(g["edges"]) == 3 and g["nodes"][2]["depth"] == 2


def test_kind_format_matrix():
    S.check_kind_format("report", "docx")
    for k, f in (("report", "xlsx"), ("spreadsheet", "pdf"), ("nope", "docx"), ("dashboard", "docx")):
        with pytest.raises(ArtifactError):
            S.check_kind_format(k, f)


def test_canonical_json_is_order_independent():
    assert S.canonical_json({"b": 1, "a": 2}) == S.canonical_json({"a": 2, "b": 1})


# ------------------------------------------------------------------ sanitizer
EVIL = '<h1 onclick="x()">Hi</h1><script>alert(1)</script><a href="javascript:alert(1)">l</a><img src="http://e.invalid/p.png" onerror="x()"><iframe src="http://e"></iframe><p style="x:y">t</p>'


def test_sanitizer_removes_scripts_handlers_and_js_urls():
    out, removed = sanitize_html(EVIL)
    low = out.lower()
    for bad in ("<script", "onclick", "onerror", "javascript:", "<iframe", "http://e", "style="):
        assert bad not in low
    assert "<h1>Hi</h1>" in out and "<p>t</p>" in out and removed


@pytest.mark.parametrize("href", ["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "java\tscript:alert(1)", "java&#x09;script:alert(1)", "&#106;avascript:alert(1)",
                                  "vbscript:x", "data:text/html,<script>1</script>", "file:///etc/passwd", "//evil.example/x", "\x01javascript:x"])
def test_sanitizer_blocks_hostile_hrefs(href):
    out, _ = sanitize_html(f'<a href="{href}">x</a>')
    assert "href" not in out and "script" not in out.lower().replace("<a", "")


@pytest.mark.parametrize("src", ["http://e/p.png", "https://e/p.png", "//e/p.png", "file:///x.png", "javascript:1", "data:text/html;base64,AAAA", "x.png"])
def test_sanitizer_drops_non_data_images(src):
    out, _ = sanitize_html(f'<img src="{src}" alt="a">')
    assert "<img" not in out


def test_sanitizer_keeps_small_data_image_and_forces_alt():
    out, _ = sanitize_html('<img src="data:image/png;base64,iVBORw0KGgo=">')
    assert "<img" in out and 'alt=""' in out


def test_sanitizer_external_links_get_rel_and_can_be_disabled():
    out, _ = sanitize_html('<a href="https://example.com/x">x</a>')
    assert 'rel="noopener noreferrer nofollow"' in out
    out2, _ = sanitize_html('<a href="https://example.com/x">x</a>', allow_external_links=False)
    assert "href" not in out2


@pytest.mark.parametrize("tag", ["script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "textarea", "button", "audio", "video"])
def test_sanitizer_drops_element_and_content(tag):
    out, _ = sanitize_html(f"<p>keep</p><{tag}>SECRET-PAYLOAD</{tag}><p>after</p>")
    assert "SECRET-PAYLOAD" not in out and "keep" in out and "after" in out


def test_sanitizer_comments_and_doctype_removed_and_output_balanced():
    out, _ = sanitize_html("<!DOCTYPE html><!-- c --><div><b>open")
    assert "<!" not in out and out.count("<div>") == out.count("</div>") and out.count("<b>") == out.count("</b>")


def test_sanitizer_escapes_text_and_attributes():
    out, _ = sanitize_html('<p title="&quot;&gt;&lt;script&gt;">a &lt;script&gt; b</p>')
    assert "<script" not in out


def test_sanitizer_event_handler_variants():
    out, _ = sanitize_html('<div onmouseover="x" ONCLICK="y" onfocus=z>t</div>')
    assert "on" not in out.replace("div", "").replace("t<", "").lower().split(">")[0]


def test_sanitizer_nested_drop_tags():
    # per the HTML parsing rules the first </script> ends the element; the trailing "y" is plain text (as a browser would show it)
    out, _ = sanitize_html("<script><script>x</script>y</script><p>ok</p>")
    assert "<script" not in out and "x" not in out.replace("<p>ok</p>", "") and "<p>ok</p>" in out


# ------------------------------------------------------------------ formulas
@pytest.mark.parametrize("f,val", [("=1+2*3", 7.0), ("=(1+2)*3", 9.0), ("=-2+5", 3.0), ("=SUM(A1:A3)", 6.0), ("=AVERAGE(A1:A3)", 2.0), ("=MIN(A1:A3)", 1.0), ("=MAX(A1:A3)", 3.0),
                                   ("=COUNT(A1:A3)", 3.0), ("=ROUND(2.675,2)", 2.68), ("=A1+A2", 3.0), ("=SUM(A1:A2,10)", 13.0), ("=10/4", 2.5), ("=ROUND(A3/7,3)", 0.429)])
def test_formula_evaluation(f, val):
    grid = {(0, 0): 1, (0, 1): 2, (0, 2): 3}
    assert evaluate(f, lambda c, r: grid.get((c, r))) == pytest.approx(val)


@pytest.mark.parametrize("f", ["=cmd|' /C calc'!A0", "=HYPERLINK(\"http://x\",\"y\")", "=A1&B1", "=Sheet2!A1", "=INDIRECT(A1)", "=1+", "=)", "=SUM(", "=SUM(A1:B)", "@SUM(A1)", "=A1;B1",
                              "='C:\\x'!A1", "=1" + "+1" * 200, "plain", "=WEBSERVICE(A1)", "=1==2"])
def test_formula_rejects_unsupported_or_hostile(f):
    assert not is_supported(f)


def test_formula_division_by_zero():
    with pytest.raises(ZeroDivisionError):
        evaluate("=1/0", lambda c, r: None)


def test_formula_non_numeric_operand_rejected():
    with pytest.raises(Unsupported):
        evaluate("=A1+1", lambda c, r: "text")


def test_formula_tokenize_rejects_lowercase_functions():
    with pytest.raises(Unsupported):
        tokenize("=sum(a1:a2)")


def test_round_half_up_not_bankers():
    assert round_half_up(2.5, 0) == 3.0 and round_half_up(0.125, 2) == 0.13 and round_half_up(-2.5, 0) == -3.0


# ------------------------------------------------------------------ markdown / diagram renderers (no libs)
def test_markdown_escapes_html_links_and_tables():
    doc = S.normalize_doc({"title": "T <b>x</b>", "blocks": [{"type": "paragraph", "text": "<script>alert(1)</script> [x](javascript:alert(1))"},
                                                         {"type": "table", "header": ["a|b", "c"], "rows": [["1|2", "<img src=x onerror=y>"]]},
                                                         {"type": "html", "content": "<p>safe</p><script>evil()</script>"}]}, LIM)
    md = render_md(doc, CFG).decode("utf-8")
    import re
    body = md.split("---\n", 2)[2]
    assert not re.search(r"(?<!\\)<", body) and not re.search(r"(?<!\\)\]\(", body) and "evil()" not in md
    assert "safe" in md and "a\\|b" in md


def test_markdown_code_fence_cannot_be_broken_out_of():
    doc = S.normalize_doc({"title": "T", "blocks": [{"type": "code", "text": "x\n```\n# injected heading\n```"}]}, LIM)
    md = render_md(doc, CFG).decode("utf-8")
    assert "````" in md


def test_svg_renderer_escapes_labels_and_is_deterministic():
    g = S.normalize_graph({"title": "g<>", "nodes": [{"id": "A", "label": "<script>x</script>&"}, {"id": "B", "label": "שלום"}], "edges": [{"from": "A", "to": "B", "label": "\"q\""}]}, LIM)
    a, b = render_svg(g), render_svg(g)
    assert a == b and b"<script" not in a and b"&lt;script&gt;" in a and b'direction="rtl"' in a


def test_svg_label_length_limit():
    g = S.normalize_graph({"title": "g", "nodes": [{"id": "A", "label": "x" * 200}], "edges": []}, LIM)
    with pytest.raises(ArtifactError):
        render_svg(g)


def test_svg_handles_cycles_and_self_loops():
    g = S.normalize_graph({"title": "g", "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}], "edges": [{"from": "A", "to": "B"}, {"from": "B", "to": "A"}, {"from": "A", "to": "A"}]}, LIM)
    assert render_svg(g).count(b'class="edge"') == 3


def test_mermaid_escaping():
    g = S.normalize_graph({"title": "g", "nodes": [{"id": "A", "label": 'say "hi" <b>'}, {"id": "B", "label": "b"}], "edges": [{"from": "A", "to": "B", "label": "x\ny"}]}, LIM)
    m = render_mermaid(g).decode("utf-8")
    assert m.startswith("flowchart TB") and '"hi"' not in m and "<b>" not in m and "#quot;" in m and "A -->" in m


def test_mermaid_mindmap_indentation():
    g = S.normalize_graph({"title": "m", "root": {"label": "r", "children": [{"label": "a"}]}}, LIM)
    lines = render_mermaid(g).decode("utf-8").splitlines()
    assert lines[0] == "mindmap" and lines[1].startswith("  n0") and lines[2].startswith("    n1")


# ------------------------------------------------------------------ media (NOT_CONNECTED)
def test_media_default_provider_is_not_connected(tmp_path):
    p = get_provider()
    assert isinstance(p, NotConnectedProvider) and not p.available()
    r = p.generate(MediaRequest("image", "a cat"), tmp_path)
    assert r.status == "NOT_CONNECTED" and r.path is None and not r.claimable
    assert list(tmp_path.iterdir()) == []


def test_media_unknown_provider():
    with pytest.raises(KeyError):
        get_provider("openmontage")


def test_media_claim_requires_real_file(tmp_path):
    assert validate_media_file(tmp_path / "none.png", "image").status == "FAIL"
    (tmp_path / "empty.png").write_bytes(b"")
    assert not validate_media_file(tmp_path / "empty.png", "image").claimable
    (tmp_path / "fake.png").write_bytes(b"not an image")
    r = validate_media_file(tmp_path / "fake.png", "image")
    assert r.status in ("FAIL", "NOT_AVAILABLE") and not r.claimable


def test_media_video_never_claimable_without_decode(tmp_path):
    (tmp_path / "v.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 20)
    r = validate_media_file(tmp_path / "v.mp4", "video")
    assert r.status == "NOT_VERIFIED" and not r.claimable
    (tmp_path / "x.mp4").write_bytes(b"garbage garbage garbage")
    assert validate_media_file(tmp_path / "x.mp4", "video").status == "FAIL"


def test_media_valid_png_is_claimable(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    Image.new("RGB", (4, 4), (255, 0, 0)).save(tmp_path / "ok.png")
    r = validate_media_file(tmp_path / "ok.png", "image")
    assert r.claimable and r.checksum


def test_media_unsupported_kind(tmp_path):
    assert validate_media_file(tmp_path / "x", "audio").status == "NOT_VERIFIED"


def test_openmontage_tool_is_candidate_only_and_not_default():
    root = Path(__file__).resolve().parents[1]
    t = yaml.safe_load((root / "tools" / "openmontage.yaml").read_text(encoding="utf-8"))
    assert t["required_by_default"] is False and t["governance"]["verification_status"] == "NOT_VERIFIED"
    cfg = yaml.safe_load((root / "config" / "artifacts.yaml").read_text(encoding="utf-8"))
    assert cfg["media"]["provider"] == "not-connected"


def test_html_skip_link_does_not_use_offscreen_negative_offset():
    """Regression: left:-9999px made Hebrew (RTL) pages render blank in Chromium (found by the real render check)."""
    from shabi_platform.artifacts.render_html import CSS
    assert "-9999px" not in CSS and "inset-inline-start" in CSS
