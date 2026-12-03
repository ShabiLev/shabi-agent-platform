"""Round 6b regression tests: skillhub_convert link pruning (#5), compression ReDoS/expand caps (#6), SBOM licence risk (#10)."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from shabi_platform import sbom
from shabi_platform import skillhub_convert as conv
from shabi_platform.observability import compression as comp


# --------------------------------------------------------------- skillhub_convert: junction / symlink directories
def _link_dir(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":  # a directory junction needs no privilege
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        return r.returncode == 0 and link.exists()
    return False


def _skill(tmp_path: Path) -> Path:
    s = tmp_path / "skill"
    (s / "references").mkdir(parents=True)
    (s / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo skill for tests.\n---\n\n# Demo\nBody.\n", encoding="utf-8")
    (s / "references" / "ok.md").write_text("plain reference", encoding="utf-8")
    return s


def test_export_does_not_follow_junction_or_symlink_directories(tmp_path):
    s = _skill(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP SECRET OUTSIDE THE SKILL", encoding="utf-8")
    if not _link_dir(s / "references" / "jx", outside):
        pytest.skip("cannot create a symlink or junction on this host")
    res = conv.export_agent_skill(s, tmp_path / "out")
    copied = res["copied"]
    assert "references/ok.md" in copied
    assert not any("jx" in c or "secret" in c for c in copied), copied
    out_dir = Path(res["path"])
    assert not any("secret" in p.name for p in out_dir.rglob("*"))
    assert "TOP SECRET" not in "".join(p.read_text(encoding="utf-8", errors="ignore") for p in out_dir.rglob("*") if p.is_file())


def test_export_prunes_nested_link_parent(tmp_path):
    s = _skill(tmp_path)
    (s / "references" / "deep").mkdir()
    outside = tmp_path / "out2"
    (outside / "inner").mkdir(parents=True)
    (outside / "inner" / "x.md").write_text("leak", encoding="utf-8")
    if not _link_dir(s / "references" / "deep" / "lnk", outside):
        pytest.skip("cannot create a symlink or junction on this host")
    res = conv.export_agent_skill(s, tmp_path / "out")
    assert not any("lnk" in c or "x.md" in c for c in res["copied"])


def test_plain_files_helper_returns_only_unlinked_files(tmp_path):
    s = _skill(tmp_path)
    assert [p.name for p in conv._plain_files(s / "references")] == ["ok.md"]
    assert conv._plain_files(tmp_path / "missing") == []


# --------------------------------------------------------------- compression: ReDoS, size caps, expand allocation
OPT_IN = {"context": {"compression": {"mode": "lossless"}}}
ADVERSARIAL = {
    "spaces_then_x": " " * 40_000 + "x",
    "spaces_File": " " * 40_000 + "File",
    "spaces_at": " " * 40_000 + "at",
    "blank_lines_with_spaces": " \n" * 20_000,
    "newlines": "\n" * 40_000,
    "tabs": "\t" * 40_000 + "\n",
    "at_lines": "at a(\n" * 8_000,
    "File_lines": " File \"\n" * 8_000,
    "path_slashes": "/" * 40_000 + ":",
    "path_dots": "a." * 20_000 + ":1",
    "colon_digits": "a" * 20_000 + ":" + "1" * 20_000,
    "win_path": "C:\\" + "a\\" * 20_000,
    "ps_prompt": "PS C:\\" + "x" * 40_000,
    "status_spaces": "status" + " " * 40_000,
    "upper_run": "A" * 40_000,
    "digit_run": "1" * 40_000,
    "hex_run": "a" * 40_000,
    "password_spaces": "password" + " " * 40_000,
    "long_line": "x" * 40_000,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_adversarial_inputs_are_linear_time(name):
    """Scaling, not a wall clock: an absolute 1 s bound failed on a loaded hosted runner (1.009 s, run 46609969738) while the same input takes
    ~0.25 s locally. Doubling the input must cost roughly double (linear ~2x; a quadratic pattern would be ~4x), with a generous absolute ceiling
    that only catastrophic backtracking could reach."""
    def cost(text):
        best = None
        for _ in range(2):  # best of two: scheduler noise only ever makes a run slower
            t = time.perf_counter()
            comp.exact_evidence_signals(text)
            comp.extract_probes(text)
            comp.compress(text, "repetitive_log", "lossless", OPT_IN)
            d = time.perf_counter() - t
            best = d if best is None else min(best, d)
        return best
    base = ADVERSARIAL[name]
    t1, t2 = cost(base), cost(base + base)
    assert t1 < 20.0, f"{name}: {t1:.2f}s"
    assert t2 < 3.2 * t1 + 0.5, f"{name}: doubling the input cost {t2:.2f}s vs {t1:.2f}s (not linear)"


def test_input_over_cap_is_bypassed_not_processed():
    big = "line of log output\n" * 400_000
    assert len(big) > comp.MAX_INPUT_BYTES
    t = time.perf_counter()
    res = comp.compress(big, "repetitive_log", "lossless", OPT_IN)
    assert time.perf_counter() - t < 2.0
    assert res["status"] == "BYPASSED" and not res["applied"] and res["output"] == big
    with pytest.raises(comp.CompressionError):
        comp.compress_lossless(big)


def test_overlong_line_is_bypassed():
    res = comp.compress("a\n" * 10 + "x" * (comp.MAX_LINE_CHARS + 1), "repetitive_log", "lossless", OPT_IN)
    assert res["status"] == "BYPASSED" and "longer than" in res["reason"]


def _container(header, body):
    import json
    return comp.MAGIC + json.dumps(header, separators=(",", ":")) + "\n" + body


@pytest.mark.parametrize("n", ["50000000", "999999999", "5000001"])
def test_expand_run_length_count_attack_fails_fast(n):
    sent = comp.SENTINEL_CANDIDATES[0]
    c = _container({"sha256": "0" * 64, "n": 100, "t": ["run-length"], "sent": sent}, sent + n + "\nx")
    t = time.perf_counter()
    with pytest.raises(comp.CompressionError):
        comp.expand(c)
    assert time.perf_counter() - t < 0.5


def test_expand_run_length_without_declared_size_uses_global_cap():
    sent = comp.SENTINEL_CANDIDATES[0]
    c = _container({"sha256": "0" * 64, "t": ["run-length"], "sent": sent}, sent + "50000000\nxxxxxxxxxx")
    t = time.perf_counter()
    with pytest.raises(comp.CompressionError):
        comp.expand(c)
    assert time.perf_counter() - t < 0.5


@pytest.mark.parametrize("declared", [10**12, -1, True, "5", 1.5, comp.MAX_INPUT_BYTES + 1])
def test_expand_refuses_oversized_or_invalid_declared_size(declared):
    c = _container({"sha256": "0" * 64, "n": declared, "t": ["trailing-space"], "ws": []}, "x")
    with pytest.raises(comp.CompressionError):
        comp.expand(c)


@pytest.mark.parametrize("ws", [[[0, 1, 10**9]], [[0, 10**9, 1]], [[0, 5, 5]], [[-1, 1, 1]], [["a", 1, 1]], "nope", [[0, 1]]])
def test_expand_whitespace_table_attack_fails_fast(ws):
    c = _container({"sha256": "0" * 64, "n": 10, "t": ["trailing-space"], "ws": ws}, "x\ny")
    t = time.perf_counter()
    with pytest.raises(comp.CompressionError):
        comp.expand(c)
    assert time.perf_counter() - t < 0.5


def test_legit_roundtrip_with_sizes_still_works():
    src = "alpha\n" * 500 + "beta   \n" * 300 + "tail"
    res = comp.compress(src, "repetitive_log", "lossless", OPT_IN)
    assert res["status"] == "COMPRESSED"
    assert comp.expand(res["output"]) == src
    assert '"n":%d' % len(src) in res["output"].split("\n", 1)[0]


# --------------------------------------------------------------- SBOM licence risk
@pytest.mark.parametrize("lic", ["AGPL-3.0", "AGPL-3.0-only", "AGPL-3.0-or-later", "GNU Affero General Public License v3", "GNU AFFERO GENERAL PUBLIC LICENSE",
                                 "SSPL-1.0", "Server Side Public License", "BUSL-1.1", "Business Source License 1.1", "Elastic-2.0", "Elastic License 2.0",
                                 "Commons Clause", "MIT + Commons Clause", "Confluent Community License", "CC-BY-NC-4.0", "CC-BY-NC-SA-4.0",
                                 "noncommercial use only", "Non-Commercial", "non commercial", "Polyform-Noncommercial-1.0.0", "MIT AND SSPL-1.0",
                                 "GNU General Public License v3 (GPLv3)"])
def test_restrictive_licences_are_never_permissive(lic):
    r = sbom.license_risk(lic)
    assert r in ("RESTRICTED", "NONCOMMERCIAL", "COPYLEFT-STRONG", "UNKNOWN"), (lic, r)
    assert r != "PERMISSIVE-LIKELY"


def test_specific_labels():
    assert sbom.license_risk("GNU Affero General Public License v3") == "COPYLEFT-STRONG"
    assert sbom.license_risk("SSPL-1.0") == "RESTRICTED" and sbom.license_risk("BUSL-1.1") == "RESTRICTED"
    assert sbom.license_risk("Elastic-2.0") == "RESTRICTED" and sbom.license_risk("Commons Clause") == "RESTRICTED"
    assert sbom.license_risk("Confluent Community License") == "RESTRICTED"
    assert sbom.license_risk("CC-BY-NC-4.0") == "NONCOMMERCIAL" and sbom.license_risk("non-commercial use") == "NONCOMMERCIAL"
    assert sbom.license_risk("BSL-1.0") == "PERMISSIVE-LIKELY"  # Boost, not Business Source


@pytest.mark.parametrize("lic", ["MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "PSF-2.0", "MIT OR Apache-2.0", "0BSD", "Python-2.0",
                                 "BSD License", "Apache Software License", "MIT License", "Apache-2.0 OR BSD-3-Clause", "MIT AND PSF-2.0"])
def test_allowlisted_permissive_ids_still_permissive(lic):
    assert sbom.license_risk(lic) == "PERMISSIVE-LIKELY"


@pytest.mark.parametrize("lic", ["Some Custom Licence", "see LICENSE file", "Proprietary", "", None, "NOASSERTION", "Totally-Made-Up-1.0", "MIT AND Proprietary-1.0"])
def test_unknown_defaults_to_unknown_not_permissive(lic):
    assert sbom.license_risk(lic) == "UNKNOWN"


def test_markdown_table_metadata_is_escaped():
    cell = sbom.md_cell("evil|name\n# heading [x](http://e) <b>x</b> `c` ![i](http://e/i.png)")
    assert "\n" not in cell and "|" not in cell.replace("\\|", "") and "<b>" not in cell
    import re
    assert not re.search(r"(?<!\\)\]\(", cell) and not re.search(r"(?<!\\)\[", cell) and not re.search(r"(?<!\\)!", cell)
    assert sbom.md_code("a`b\nc") == "a'b c"


def test_rendered_licence_inventory_escapes_hostile_metadata():
    bom = sbom.build_sbom()
    hostile = "evil|pkg\n# H [x](http://e) <b>x</b>"
    bom["components"].append({"type": "library", "bom-ref": "x", "name": hostile, "version": "1|2\n- bullet",
                              "licenses": [{"license": {"name": "Custom|Lic <b>\n## Injected"}}],
                              "properties": [{"name": "shabi:kind", "value": "python-dependency"}, {"name": "shabi:license-risk", "value": "UNKNOWN"},
                                             {"name": "shabi:scope", "value": "runtime|x"}]})
    md = sbom.render_third_party_licenses(bom=bom)
    for bad in ("\n# H ", "\n## Injected", "\n- bullet", "<b>x</b>", "evil|pkg"):
        assert bad not in md, bad
    import re
    assert not re.search(r"(?<!\\)\]\(", md.split("## Python dependencies", 1)[1].split("## Governed", 1)[0])  # no live link syntax survives
    assert "evil\\|pkg" in md
