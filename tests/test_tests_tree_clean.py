"""P1-J-07: the raw readiness scan of tests/ reports zero personal paths, emails and secret-shaped strings.

Fixtures that need such values must build them at runtime (adjacent-literal splitting or a hex escape), so the committed text stays clean while the
detectors under test still see the real shape. Reintroducing a literal makes this test fail."""
from shabi_platform import readiness
from shabi_platform.core import load_yaml
from shabi_platform.registry import platform_root

ROOT = platform_root()


def test_raw_scan_of_tests_tree_is_clean():
    cfg = load_yaml(ROOT / "config" / "public-readiness.yaml")
    names = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("*") if p.is_file() and p.suffix in {".py", ".md", ".yaml", ".json", ".txt"})
    found = readiness._scan_files(ROOT, names, cfg)
    assert {k: v for k, v in found.items() if v} == {}


def test_scanner_still_detects_runtime_built_values():
    cfg = load_yaml(ROOT / "config" / "public-readiness.yaml")
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / "x.txt").write_text("C:\\" "Users\\jane\\p\nboss\x40corp.com\nAK" "IAABCDEFGHIJKLMNOP\n", encoding="utf-8")
        found = readiness._scan_files(pathlib.Path(d), ["x.txt"], cfg)
    assert found["personal_paths"] and found["emails"] and found["secrets"]
