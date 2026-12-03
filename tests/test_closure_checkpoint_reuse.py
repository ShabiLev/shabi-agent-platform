"""P1-B-07: the engineering checkpoint reuses shared mechanisms and does not become a second session-checkpoint system."""
import ast
import inspect
from pathlib import Path

from shabi_platform.engineering import checkpoint, common

ADR = Path(__file__).resolve().parents[1] / "docs" / "adr" / "ADR-engineering-checkpoint-scope.md"


def test_checkpoint_writes_through_the_shared_atomic_writer_and_defines_no_store_class():
    src = inspect.getsource(checkpoint)
    tree = ast.parse(src)
    classes = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
    assert not {c for c in classes if "Store" in c or "Lock" in c}, classes
    assert "atomic_write_json" in src and "StateStore" not in src
    assert "fsutil" in inspect.getsource(common) and "replace_retry" in inspect.getsource(common.atomic_write_text)


def test_checkpoint_stores_repo_and_plan_facts_not_session_context():
    src = inspect.getsource(checkpoint).lower()
    for session_word in ("session_id", "context_summary", "transcript"):
        assert session_word not in src, session_word


def test_waiver_adr_exists_and_names_the_boundary():
    text = ADR.read_text(encoding="utf-8")
    assert "P1-B-07" in text and "StateStore" in text and "atomic_write_json" in text
