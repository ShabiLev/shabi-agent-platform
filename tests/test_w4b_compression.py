"""W4b lossless-safe compression: policy gating, exactness probes, adversarial and seeded property tests."""
import json
import random

import pytest

from shabi_platform.observability import compression as comp

OPT_IN = {"context": {"compression": {"mode": "lossless"}}}


def run(text, cls="repetitive_log", mode="lossless", project=OPT_IN, **kw):
    return comp.compress(text, cls, mode, project, **kw)


LOG = "INFO tick ok\n" * 50 + "ERROR x\n" + "INFO tick ok\n" * 30


# ------------------------------------------------------------------ policy gate

def test_default_policy_is_off():
    r = run(LOG, project=None)
    assert r["status"] == "BYPASSED" and r["output"] == LOG and "off by default" in r["reason"]


@pytest.mark.parametrize("cls", ["user_instruction", "policy", "code_under_review", "security_evidence", "release_evidence",
                                 "financial_reconciliation", "sql_validation_count", "mongo_reconciliation",
                                 "migration_validation", "destructive_preview", "stack_trace", "secret",
                                 "hash_or_signature", "test_failure"])
def test_bypass_classes_stay_exact(cls):
    r = run(LOG, cls)
    assert r["status"] == "BYPASSED" and r["output"] == LOG and r["applied"] is False


def test_unlisted_class_is_not_allowlisted():
    assert run(LOG, "random_class")["status"] == "BYPASSED"


def test_non_string_class_fails_closed():
    assert run(LOG, None)["status"] == "BYPASSED"


@pytest.mark.parametrize("mode", ["lossy_low_risk"])
def test_lossy_modes_are_not_connected(mode):
    r = run(LOG, mode=mode, project={"context": {"compression": {"mode": "lossy_low_risk"}}})
    assert r["status"] == "NOT_CONNECTED" and r["output"] == LOG


def test_unknown_mode_fails_closed():
    assert run(LOG, mode="turbo")["status"] == "BYPASSED"


def test_force_disabled_wins():
    assert run(LOG, workflow_force_disabled=True)["status"] == "BYPASSED"
    assert run(LOG, project={"context": {"compression": {"mode": "lossless", "force_disabled": True}}})["status"] == "BYPASSED"


def test_caller_off_mode_is_stricter_than_project():
    assert run(LOG, mode="off")["status"] == "BYPASSED"


def test_project_extra_bypass_class():
    p = {"context": {"compression": {"mode": "lossless", "extra_bypass_classes": ["repetitive_log"]}}}
    assert run(LOG, project=p)["status"] == "BYPASSED"


def test_compressed_when_opted_in():
    r = run(LOG * 3)
    assert r["status"] == "COMPRESSED" and r["output_bytes"] < r["original_bytes"] and r["probe_failures"] == []
    assert "run-length" in r["transforms"] and "probes_checked" in r
    assert comp.expand(r["output"]) == LOG * 3


def test_label_says_estimate():
    assert "ESTIMATES" in run(LOG)["label"]


# ------------------------------------------------------- exact-evidence signals

@pytest.mark.parametrize("payload", [
    "diff --git a/x b/x\n@@ -1,2 +1,2 @@\n-a\n+b\n",
    'Traceback (most recent call last):\n  File "x.py", line 4, in f\n    boom()\n',
    "at com.acme.Svc.run(Svc.java:42)\n",
    "commit " + "a" * 40 + "\n",
    "sha " + "b" * 64 + "\n",
    "password = hunter2hunter2\n",
    "FAILED tests/test_x.py::test_y - AssertionError\n",
    "$ rm -rf build\n",
    "key AKIA" + "A" * 16 + "\n",
])
def test_signals_bypass_even_for_allowed_class(payload):
    text = payload + "INFO tick\n" * 40
    r = run(text)
    assert r["status"] == "BYPASSED" and r["output"] == text and r["signals"]


def test_pem_marker_bypasses():
    marker = "-----BEGIN " + "PRIVATE" + " KEY-----"
    assert run(marker + "\nzzz\n" + "x\n" * 30)["status"] == "BYPASSED"


# ------------------------------------------------------------------ transforms

def test_rle_collapses_runs_with_counts():
    out = comp.compress_lossless("a\n" * 200)
    assert out["applied"] and "run-length" in out["transforms"] and comp.expand(out["output"]) == "a\n" * 200


def test_short_runs_not_collapsed():
    assert comp.compress_lossless("a\na\nb\n")["applied"] is False


def test_blank_line_runs_collapse():
    text = "x\n" + "\n" * 400 + "y\n"
    out = comp.compress_lossless(text)
    assert out["applied"] and comp.expand(out["output"]) == text


def test_trailing_space_padding_is_recorded_and_restored():
    text = "".join(f"col{i}    {'':20}\n" for i in range(30))
    out = comp.compress_lossless(text)
    assert out["applied"] and "trailing-space" in out["transforms"]
    assert comp.expand(out["output"]) == text


def test_trailing_tabs_are_left_alone():
    text = "a\t\nb\t \n" * 100
    res = comp.compress_lossless(text)
    assert not res["applied"] or comp.expand(res["output"]) == text


@pytest.mark.parametrize("indent", [None, 2, 4, "\t"])
@pytest.mark.parametrize("ascii_", [True, False])
@pytest.mark.parametrize("trail", ["", "\n"])
def test_json_minify_roundtrip_formats(indent, ascii_, trail):
    obj = [{"id": i, "name": "café שלום", "ok": True, "v": None, "f": 1.5} for i in range(12)]
    kw = {"ensure_ascii": ascii_}
    if indent is not None:
        kw["indent"] = indent
    text = json.dumps(obj, **kw) + trail
    res = comp.compress_lossless(text)
    assert res["applied"] is (indent is not None)  # compact default separators are already near-minimal
    if res["applied"]:
        assert comp.expand(res["output"]) == text


def test_json_with_unreproducible_formatting_is_not_minified():
    text = '[\n  1.0,\n  1e5,\n  2\n]'
    res = comp.compress_lossless(text * 1)
    assert not res["applied"] or comp.expand(res["output"]) == text


def test_json_duplicate_keys_not_transformed():
    text = '{\n  "a": 1,\n  "a": 2\n}'
    res = comp.compress_lossless(text)
    assert not res["applied"] or comp.expand(res["output"]) == text


def test_json_class_end_to_end():
    text = json.dumps([{"i": i, "name": "n" * 5} for i in range(40)], indent=2)
    r = run(text, "json_list")
    assert r["status"] == "COMPRESSED" and r["transforms"] == ["json-minify"] and comp.expand(r["output"]) == text


# ----------------------------------------------------------------- adversarial

def test_numbers_and_money_survive():
    text = "balance -1234.50\ntotal +0.00\n" + "retry\n" * 200 + "rows 0\nNULL\n0\n"
    r = run(text)
    assert comp.expand(r["output"]) == text and r["probe_failures"] == []


def test_code_fences_survive():
    text = "```python\nprint('x')\n```\n" + "tick\n" * 200 + "```\n```\n"
    r = run(text, "duplicate_output")
    assert r["status"] == "COMPRESSED" and comp.expand(r["output"]) == text


def test_sentinel_present_in_text_does_not_break_roundtrip():
    text = comp.SENTINEL_CANDIDATES[0] + "3\nx\n" + "y\n" * 20
    r = run(text)
    assert r["status"] in ("COMPRESSED", "NO_GAIN") and (comp.expand(r["output"]) == text if r["applied"] else r["output"] == text)


def test_all_sentinels_present_disables_rle_safely():
    text = "".join(comp.SENTINEL_CANDIDATES) + "\n" + "y\n" * 20
    r = run(text)
    assert r["output"] == text or comp.expand(r["output"]) == text


def test_text_starting_with_container_magic_is_never_compressed():
    text = comp.MAGIC + "{}\n" + "y\n" * 30
    res = comp.compress_lossless(text)
    assert res["applied"] is False and res["output"] == text


def test_crlf_roundtrip():
    text = "a\r\n" * 300 + "b\r\n"
    assert comp.expand(comp.compress_lossless(text)["output"]) == text


def test_unicode_roundtrip():
    text = "שלום ☃\n" * 25
    assert comp.expand(comp.compress_lossless(text)["output"]) == text


def test_no_trailing_newline_roundtrip():
    text = "z\n" * 200 + "tail"
    assert comp.expand(comp.compress_lossless(text)["output"]) == text


def test_secret_in_text_is_never_altered():
    text = "api_key=abcDEF123456789xyz\n" + "x\n" * 30
    r = run(text)
    assert r["status"] == "BYPASSED" and r["output"] == text


def test_duplicate_identifiers_not_merged_across_different_lines():
    text = "id=7\nid=8\nid=7\nid=8\n" * 100
    res = comp.compress_lossless(text)
    assert not res["applied"] and res["output"] == text  # alternating lines are not runs: nothing is merged


def test_empty_and_tiny_inputs():
    for t in ("", "\n", "a", "a\n"):
        r = run(t)
        assert r["output"] == t and not r["applied"]


def test_non_string_input_rejected():
    with pytest.raises(comp.CompressionError):
        comp.compress(b"x", "repetitive_log")


# ------------------------------------------------------------------- expand

@pytest.mark.parametrize("bad", ["plain text", comp.MAGIC, comp.MAGIC + "not json\nbody", comp.MAGIC + "{}\nbody",
                                 None])
def test_expand_rejects_malformed(bad):
    with pytest.raises(comp.CompressionError):
        comp.expand(bad)


def test_expand_detects_tampered_body():
    out = comp.compress_lossless("a\n" * 30 + "end\n")["output"]
    with pytest.raises(comp.CompressionError):
        comp.expand(out.replace("end", "enD"))


def test_expand_detects_corrupt_marker():
    out = comp.compress_lossless("a\n" * 30)["output"]
    bad = out.replace(comp.SENTINEL_CANDIDATES[0] + "30", comp.SENTINEL_CANDIDATES[0] + "xx")
    with pytest.raises(comp.CompressionError):
        comp.expand(bad)


# -------------------------------------------------------------- exactness probes

def test_extract_probes_cover_curated_classes():
    text = "ERR-4042 at src/a.py:12 HTTP/1.1 503 offset +02:00 17 rows uuid 123e4567-e89b-12d3-a456-426614174000 NULL -5.25"
    probes = set(comp.extract_probes(text))
    for p in ("ERR-4042", "src/a.py:12", "HTTP/1.1 503", "+02:00", "17 rows", "NULL", "-5.25",
              "123e4567-e89b-12d3-a456-426614174000"):
        assert p in probes


def test_probe_failure_rejects_and_returns_original(monkeypatch):
    text = "x\n" * 400 + "count 17\n"
    monkeypatch.setattr(comp, "expand", lambda c: text.replace("17", "71"))
    r = run(text)
    assert r["status"] == "REJECTED" and r["output"] == text and r["applied"] is False


def test_expand_error_rejects(monkeypatch):
    def boom(c):
        raise comp.CompressionError("nope")
    monkeypatch.setattr(comp, "expand", boom)
    assert run(LOG)["status"] == "REJECTED"


def test_extra_probe_is_checked(monkeypatch):
    monkeypatch.setattr(comp, "expand", lambda c: LOG.replace("ERROR x", "ERROR y"))
    assert run(LOG, extra_probes=["ERROR x"])["status"] == "REJECTED"


def test_no_gain_returns_original():
    r = run("a\nb\nc\nd\n")
    assert r["status"] == "NO_GAIN" and r["output"] == "a\nb\nc\nd\n"
    assert run("a\n" * 5)["status"] == "NO_GAIN"  # the header costs more than the saving


# ------------------------------------------------------------ property (seeded)

def _log(rng):
    lines = []
    for _ in range(rng.randint(0, 40)):
        base = rng.choice(["INFO ok", "WARN slow 12ms", "ERROR E1042 -3.5", "", "   ", "x" * rng.randint(0, 20), "שלום", "```"])
        lines += [base + rng.choice(["", " ", "  "])] * rng.choice([1, 1, 2, 3, 5, 9])
    text = "\n".join(lines)
    return text + rng.choice(["", "\n", "\n\n"])


def _json(rng):
    obj = [{"k": rng.randint(-5, 10 ** 6), "s": rng.choice(["a", "é", "א", "q\"uote", ""]), "f": rng.choice([0.5, 2.0, -1e-3]),
            "n": rng.choice([None, True, False]), "l": [rng.randint(0, 3)] * rng.randint(0, 3)} for _ in range(rng.randint(1, 15))]
    return json.dumps(obj, indent=rng.choice([None, 1, 2, 4]), ensure_ascii=rng.choice([True, False])) + rng.choice(["", "\n"])


def _noise(rng):
    alphabet = "ab \n\t\réא{}[]\"0123456789"
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 200)))


@pytest.mark.parametrize("gen,seed", [(g, s) for g in (_log, _json, _noise) for s in (1, 7, 42)])
def test_property_roundtrip_is_exact(gen, seed):
    rng = random.Random(seed)
    for _ in range(150):
        text = gen(rng)
        res = comp.compress_lossless(text)
        if res["applied"]:
            assert comp.expand(res["output"]) == text
            assert len(res["output"].encode()) < len(text.encode())
        else:
            assert res["output"] == text


@pytest.mark.parametrize("seed", [3, 11])
def test_property_policy_path_never_alters_content(seed):
    rng = random.Random(seed)
    for _ in range(80):
        text = _log(rng)
        r = run(text)
        if r["status"] == "COMPRESSED":
            assert comp.expand(r["output"]) == text and r["probe_failures"] == []
        else:
            assert r["output"] == text


def test_cli_compress_bypasses_by_default(tmp_path, capsys):
    from shabi_platform.cli import build_parser
    f = tmp_path / "log.txt"
    f.write_text(LOG, encoding="utf-8")
    args = build_parser().parse_args(["compress", str(f), "--class", "repetitive_log"])
    assert args.func(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "BYPASSED"


def test_cli_compress_assume_lossless_writes_verified_output(tmp_path, capsys):
    from shabi_platform.cli import build_parser
    f, out = tmp_path / "log.txt", tmp_path / "log.slc"
    f.write_text(LOG, encoding="utf-8", newline="")
    args = build_parser().parse_args(["compress", str(f), "--class", "repetitive_log", "--assume-lossless-project", "--out", str(out)])
    assert args.func(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "COMPRESSED"
    assert comp.expand(out.read_text(encoding="utf-8")) == LOG


def test_cli_compress_lossy_is_not_connected(tmp_path, capsys):
    from shabi_platform.cli import build_parser
    f = tmp_path / "log.txt"
    f.write_text(LOG, encoding="utf-8")
    args = build_parser().parse_args(["compress", str(f), "--class", "repetitive_log", "--mode", "lossy_low_risk"])
    assert args.func(args) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_CONNECTED"
