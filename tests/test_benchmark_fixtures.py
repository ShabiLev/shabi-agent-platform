"""P1-B-04: sanitized synthetic fixtures exist for all seven families, are loadable, and contain nothing that looks real."""
import ast
import re
import xml.etree.ElementTree as ET

import pytest

from shabi_platform.registry import platform_root

FIX = platform_root() / "benchmarks" / "v0.4.0" / "codebase-intelligence" / "fixtures"
FAMILIES = {
    "python-api": ".py", "react-typescript": ".tsx", "legacy-csharp": ".cs", "sql-reports": ".sql",
    "mongo-exports": ".py", "android-mobile": ".kt", "business-artifact": ".md",
}


def _files(family):
    return [p for p in (FIX / family).rglob("*") if p.is_file()]


def test_all_seven_families_present_with_expected_source_kind():
    assert len(FAMILIES) == 7
    for fam, ext in FAMILIES.items():
        assert any(p.suffix == ext for p in _files(fam)), fam


def test_families_parse_with_their_native_parser_where_available():
    for p in _files("python-api") + _files("mongo-exports"):
        if p.suffix == ".py":
            ast.parse(p.read_text(encoding="utf-8"))
    ET.parse(FIX / "android-mobile/AndroidManifest.xml")
    sql = (FIX / "sql-reports/sql/usp_DailyOrdersKpi.sql").read_text(encoding="utf-8")
    assert "CREATE PROCEDURE" in sql and "IsDeleted" in sql
    ns = {}
    exec(compile((FIX / "mongo-exports/export/orders_export.py").read_text(encoding="utf-8"), "x", "exec"), ns)  # synthetic, in-repo
    assert ns["export_rows"]("tenant-a") == [(1, 10.5, "r-1"), (2, 4.0, "")]


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_fixtures_contain_no_real_looking_data(family):
    for p in _files(family):
        text = p.read_text(encoding="utf-8", errors="replace")
        assert not re.search(r"[\w.]+@[\w-]+\.[a-z]{2,}", text), p
        assert not re.search(r"mongodb(\+srv)?://", text, re.I), p
        assert not re.search(r"(?i)password\s*=|server\s*=|Data Source=", text), p
