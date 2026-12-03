"""Offline baseline measurement over the in-repo Shabi codebase (spec section 11, 8 task categories).

For each category we take REAL repository files and compute how many bytes / estimated tokens an agent
would read under (a) naive whole-file reading of every file that mentions the target and (b) deferred /
progressive loading (grep-style hit windows plus the defining function body only).

This is an ``offline-estimate``: it is NOT live agent behaviour, NOT native token telemetry, and NOT
evidence that any tool saves tokens. Tokens are chars/4 estimates over the actual text.
"""
from __future__ import annotations

import ast
import hashlib
import re
import subprocess
from pathlib import Path
from typing import Any

from ..registry import platform_root
from .tokens import estimate_tokens

RESULT_TYPE = "offline-estimate"
CLAIM = ("Offline estimate over repository files at the recorded corpus hash. It models what a reader COULD load "
         "under whole-file versus progressive reading; it is not live agent behaviour, not native token counts, "
         "and not a savings claim for any tool.")
CONTEXT_LINES = 3

# category id -> scenario over real symbols. ``kind`` selects the progressive strategy.
CATEGORIES: list[dict[str, Any]] = [
    {"id": "locate-feature", "task": "Locate where compression policy decisions are implemented",
     "term": "compression_decision", "kind": "def+hits"},
    {"id": "caller-callee", "task": "Trace who calls plan_context_policy and what it calls",
     "term": "plan_context_policy", "kind": "def+hits"},
    {"id": "ui-service-dal", "task": "Trace CLI plan command -> routing -> context policy",
     "chain": [("src/shabi_platform/cli.py", "cmd_plan"), ("src/shabi_platform/routing.py", "build_plan"),
               ("src/shabi_platform/context_policy.py", "plan_context_policy")], "kind": "chain"},
    {"id": "change-impact", "task": "Impact of changing load_governance_config",
     "term": "load_governance_config", "kind": "hits"},
    {"id": "root-cause", "task": "Investigate why an exactness probe might fail",
     "term": "exactness_probe", "kind": "def+hits"},
    {"id": "symbol-lookup", "task": "Find the definition of classification_rank",
     "term": "classification_rank", "kind": "def"},
    {"id": "safe-refactor-plan", "task": "Plan a safe refactor of build_plan",
     "term": "build_plan", "kind": "hits"},
    {"id": "test-impact", "task": "Which tests exercise compression_decision",
     "term": "compression_decision", "kind": "tests"},
]
CORPUS_DIRS = ("src/shabi_platform", "tests")


def _git(root: Path, *args: str) -> str | None:
    """Run git ONLY through the hardened invocation of ``execution.gitsafe`` (pinned absolute executable that is not inside the
    repository or cwd, scrubbed environment, no hooks/fsmonitor/external diff/pager) and only after the repository's own git
    configuration passed the pre-scan. A hostile repository (e.g. ``core.fsmonitor`` pointing at a program) yields None."""
    from ..execution import gitsafe
    try:
        gitsafe.refuse_hostile(root)
        argv = gitsafe.hardened_argv(["-C", str(root), *args], forbid=[root])
        res = subprocess.run(argv, env=gitsafe.git_env([argv[0]]), capture_output=True, text=True, timeout=30, shell=False,
                             stdin=subprocess.DEVNULL)
    except (gitsafe.HostileRepoError, OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


_SHA_RE = re.compile(r"[0-9a-f]{40}\Z")


def read_head_sha(root: Path) -> str | None:
    """HEAD commit read straight from the .git files (no process is started, so a hostile repository config cannot
    execute anything and a CI checkout's own config entries do not matter). Returns None when it cannot be determined
    unambiguously (the caller may then fall back to the hardened git invocation)."""
    try:
        git = Path(root) / ".git"
        if git.is_file():  # linked worktree / submodule: ".git" is a file "gitdir: <path>"
            text = git.read_text(encoding="utf-8").strip()
            if not text.startswith("gitdir:"):
                return None
            git = (Path(root) / text[len("gitdir:"):].strip()).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if _SHA_RE.match(head):
            return head
        if not head.startswith("ref: "):
            return None
        ref = head[5:].strip()
        if ".." in ref or ref.startswith("/") or "\\" in ref:
            return None
        common = git
        if (git / "commondir").is_file():
            common = (git / (git / "commondir").read_text(encoding="utf-8").strip()).resolve()
        for base in (git, common):
            f = base / ref
            if f.is_file():
                value = f.read_text(encoding="utf-8").strip()
                return value if _SHA_RE.match(value) else None
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                parts = line.split(" ", 1)
                if len(parts) == 2 and parts[1].strip() == ref and _SHA_RE.match(parts[0]):
                    return parts[0]
    except (OSError, ValueError):
        return None
    return None


def corpus_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for d in CORPUS_DIRS:
        base = root / d
        if base.is_dir():
            out += [p for p in base.rglob("*.py") if "__pycache__" not in p.parts and p.is_file()]
    return sorted(out, key=lambda p: p.relative_to(root).as_posix())


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def _tokens(text: str) -> int:
    return estimate_tokens(text)["tokens"]


def _windows(text: str, term: str, ctx: int = CONTEXT_LINES) -> str:
    lines = text.split("\n")
    keep: set[int] = set()
    for i, ln in enumerate(lines):
        if term in ln:
            keep.update(range(max(0, i - ctx), min(len(lines), i + ctx + 1)))
    out, prev = [], None
    for i in sorted(keep):
        if prev is not None and i != prev + 1:
            out.append("--")
        out.append(f"{i + 1}:{lines[i]}")
        prev = i
    return "\n".join(out)


def _def_body(text: str, name: str) -> str | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.split("\n")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return "\n".join(lines[node.lineno - 1:node.end_lineno])
    return None


def _tests_with(text: str, term: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return ""
    lines = text.split("\n")
    parts = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            body = "\n".join(lines[node.lineno - 1:node.end_lineno])
            if term in body:
                parts.append(body)
    return "\n".join(parts)


def _measure(texts: list[str], files: int) -> dict:
    blob = "\n".join(texts)
    return {"files": files, "bytes": len(blob.encode("utf-8")), "estimated_tokens": _tokens(blob) if blob else 0}


def measure_category(cat: dict, root: Path, files: list[Path]) -> dict:
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    res: dict[str, Any] = {"id": cat["id"], "task": cat["task"], "strategy": cat["kind"], "label": RESULT_TYPE}
    problems: list[str] = []
    selected: list[str] = []
    if cat["kind"] == "chain":
        naive_texts, prog_texts = [], []
        for path, symbol in cat["chain"]:
            p = root / path
            if not p.is_file():
                problems.append(f"missing file {path}")
                continue
            text = _read(p)
            body = _def_body(text, symbol)
            if body is None:
                problems.append(f"symbol {symbol} not found in {path}")
                continue
            naive_texts.append(text)
            prog_texts.append(body)
            selected.append(path)
        res["target"] = [f"{p}::{s}" for p, s in cat["chain"]]
        res["naive_whole_file"] = _measure(naive_texts, len(naive_texts))
        res["progressive"] = _measure(prog_texts, len(prog_texts))
    else:
        term = cat["term"]
        hit_files = [(p, _read(p)) for p in files]
        hit_files = [(p, t) for p, t in hit_files if term in t]
        src_hits = [(p, t) for p, t in hit_files if rel(p).startswith("src/")]
        test_hits = [(p, t) for p, t in hit_files if rel(p).startswith("tests/")]
        if not hit_files:
            problems.append(f"term {term!r} not found in corpus")
        res["target"] = term
        if cat["kind"] == "tests":
            naive = src_hits + test_hits
            prog = [_tests_with(t, term) for _, t in test_hits]
            selected = [rel(p) for (p, _), part in zip(test_hits, prog) if part]
        elif cat["kind"] == "def":
            naive = hit_files
            prog = []
            for p, t in src_hits:
                body = _def_body(t, term)
                if body:
                    prog.append(body)
                    selected.append(rel(p))
        elif cat["kind"] == "def+hits":
            naive = hit_files
            prog = [_windows(t, term) for _, t in hit_files]
            selected = [rel(p) for p, _ in hit_files]
            for _, t in src_hits:
                body = _def_body(t, term)
                if body:
                    prog.append(body)
        else:  # hits
            naive = hit_files
            prog = [_windows(t, term) for _, t in hit_files]
            selected = [rel(p) for p, _ in hit_files]
        if cat["kind"] == "def" and not prog:
            problems.append(f"no definition of {term!r} found")
        res["naive_whole_file"] = _measure([t for _, t in naive], len(naive))
        res["progressive"] = _measure([x for x in prog if x], len([x for x in prog if x]))
    n, p = res["naive_whole_file"]["estimated_tokens"], res["progressive"]["estimated_tokens"]
    res["progressive_over_naive_ratio"] = round(p / n, 4) if n else None
    res["problems"] = problems
    res["selected_files"] = sorted(set(selected))
    return res


# ------------------------------------------------------------------ ground truth (P2-11-02)

TRUTH_PATH = Path("benchmarks") / "v0.4.0" / "baseline-truth.yaml"
TRUTH_METHOD = ("Independent of the substring/grep selection used by progressive loading: files are parsed with ast and a file counts "
                "when it DEFINES the symbol or REFERENCES it as a Name, Attribute, import alias or call target (docstrings, comments and "
                "string literals do not count). For 'tests' only test* functions whose body references the symbol count; for 'chain' "
                "the files that define each named symbol. Computed from the repository files at the recorded corpus hash.")


def _references(tree: ast.AST, term: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == term:
            return True
        if isinstance(node, ast.Attribute) and node.attr == term:
            return True
        if isinstance(node, ast.alias) and (node.name == term or node.name.split(".")[-1] == term or node.asname == term):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == term:
            return True
    return False


def _defines(tree: ast.AST, term: str) -> bool:
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == term for n in ast.walk(tree))


def _parse(p: Path) -> ast.AST | None:
    try:
        return ast.parse(_read(p))
    except SyntaxError:
        return None


def compute_truth(root: Path, files: list[Path] | None = None) -> dict[str, list[str]]:
    """Expected file set per category, computed with AST analysis (never with the substring selection under test)."""
    files = files if files is not None else corpus_files(root)
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    parsed = {rel(p): _parse(p) for p in files}
    out: dict[str, list[str]] = {}
    for cat in CATEGORIES:
        hit: set[str] = set()
        if cat["kind"] == "chain":
            for path, symbol in cat["chain"]:
                tree = parsed.get(path)
                if tree is not None and _defines(tree, symbol):
                    hit.add(path)
        else:
            term = cat["term"]
            for path, tree in parsed.items():
                if tree is None:
                    continue
                if cat["kind"] == "def":
                    if path.startswith("src/") and _defines(tree, term):
                        hit.add(path)
                elif cat["kind"] == "tests":
                    if path.startswith("tests/") and any(
                            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test") and _references(n, term)
                            for n in ast.walk(tree)):
                        hit.add(path)
                elif _references(tree, term):
                    hit.add(path)
        out[cat["id"]] = sorted(hit)
    return out


def truth_document(root: Path) -> dict:
    files = corpus_files(root)
    truth = compute_truth(root, files)
    return {"schemaVersion": 1, "release": "0.4.0", "label": RESULT_TYPE, "method": TRUTH_METHOD,
            "recorded_corpus": corpus_fingerprint(root, files),
            "regenerate": "python -m shabi_platform.observability.baseline --write-truth",
            "categories": {c["id"]: {"task": c["task"], "kind": c["kind"], "expected_files": truth[c["id"]]} for c in CATEGORIES}}


def write_truth(root: Path | None = None) -> Path:
    import yaml
    root = Path(root) if root else platform_root()
    path = root / TRUTH_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(truth_document(root), sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n")
    return path


def load_truth(root: Path) -> dict | None:
    import yaml
    path = root / TRUTH_PATH
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("categories"), dict) else None


def selection_quality(selected: list[str], expected: list[str]) -> dict:
    sel, exp = set(selected), set(expected)
    tp = sel & exp
    return {"label": RESULT_TYPE, "selected": len(sel), "expected": len(exp), "true_positive": len(tp),
            "precision": round(len(tp) / len(sel), 4) if sel else None, "recall": round(len(tp) / len(exp), 4) if exp else None,
            "false_positives": sorted(sel - exp), "missed": sorted(exp - sel)}


def corpus_fingerprint(root: Path, files: list[Path]) -> dict:
    h = hashlib.sha256()
    total = 0
    for p in files:
        data = _read(p).encode("utf-8")
        total += len(data)
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
    return {"files": len(files), "bytes": total, "sha256": h.hexdigest(), "dirs": list(CORPUS_DIRS),
            "line_endings": "normalized to LF before hashing"}


# ------------------------------------------------------------------ fixture known answers (P2-11-02)

FIXTURES_DIR = Path("benchmarks") / "v0.4.0" / "codebase-intelligence"
KNOWN_ANSWERS_PATH = FIXTURES_DIR / "known-answers.yaml"
_TEST_NAME = re.compile(r"(test|check|spec)", re.I)


def load_known_answers(root: Path | None = None) -> dict:
    import yaml
    root = Path(root) if root else platform_root()
    data = yaml.safe_load((root / KNOWN_ANSWERS_PATH).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("shapes"), dict):
        raise ValueError(f"{KNOWN_ANSWERS_PATH.as_posix()} is not a valid known-answers file")
    return data


def _ident(term: str) -> re.Pattern:
    return re.compile(r"(?<![\w$])" + re.escape(term) + r"(?![\w$])")


def select_fixture_files(shape_dir: Path, entry: dict, exts: list[str]) -> list[str]:
    """Offline reference selector: files (relative, posix) that reference the task term as a whole identifier
    (chain tasks: non-test files referencing any chain symbol; test tasks: only test/check-named files)."""
    terms = list(entry.get("chain") or [entry["term"]])
    pats = [_ident(t) for t in terms]
    out = []
    for p in sorted(shape_dir.rglob("*")):
        if not p.is_file() or p.suffix not in exts:
            continue
        rel = p.relative_to(shape_dir).as_posix()
        is_test = bool(_TEST_NAME.search(p.name))
        if (entry.get("kind") == "tests" and not is_test) or (entry.get("kind") == "chain" and is_test):
            continue
        if any(pt.search(_read(p)) for pt in pats):
            out.append(rel)
    return out


def score_fixture_answers(root: Path | None = None, answers: dict | None = None) -> dict:
    """Score answers per shape/category against the known answers. ``answers`` maps shape -> category -> file list;
    default = the offline reference selector. A task passes only when the selected set equals the known set exactly."""
    root = Path(root) if root else platform_root()
    known = load_known_answers(root)
    results: dict[str, Any] = {}
    for shape, spec in known["shapes"].items():
        sdir = root / FIXTURES_DIR / "fixtures" / shape
        cats = {}
        for cid, entry in spec["categories"].items():
            if answers is not None:
                chosen = (answers.get(shape) or {}).get(cid)
                chosen = [] if chosen is None else list(chosen)
            else:
                chosen = select_fixture_files(sdir, entry, spec["exts"])
            q = selection_quality(chosen, entry["expected_files"])
            q["correct"] = set(chosen) == set(entry["expected_files"])
            cats[cid] = q
        results[shape] = {"categories": cats, "correct": sum(1 for q in cats.values() if q["correct"]), "total": len(cats)}
    return {"label": RESULT_TYPE, "shapes": results,
            "all_correct": all(r["correct"] == r["total"] for r in results.values()),
            "note": "file-retrieval correctness over synthetic fixtures; live agent results remain NOT_VERIFIED"}


def _fixture_scores(root: Path) -> dict:
    try:
        return score_fixture_answers(root)
    except (OSError, ValueError, KeyError):
        return {"label": RESULT_TYPE, "status": "UNAVAILABLE", "note": f"{KNOWN_ANSWERS_PATH.as_posix()} not found or unreadable under this root"}


def run_baseline(root: str | Path | None = None, include_capability_loading: bool = True) -> dict:
    root = Path(root) if root else platform_root()
    files = corpus_files(root)
    sha = read_head_sha(root) or _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--porcelain", "--untracked-files=no")
    cats = [measure_category(c, root, files) for c in CATEGORIES]
    truth = load_truth(root)
    corpus = corpus_fingerprint(root, files)
    if truth is not None:
        for c in cats:
            entry = truth["categories"].get(c["id"])
            c["selection_quality"] = selection_quality(c["selected_files"], entry["expected_files"]) if entry else None
    ok = [c for c in cats if not c["problems"]]
    totals = {"categories": len(cats), "categories_without_problems": len(ok),
              "naive_estimated_tokens": sum(c["naive_whole_file"]["estimated_tokens"] for c in ok),
              "progressive_estimated_tokens": sum(c["progressive"]["estimated_tokens"] for c in ok),
              "naive_bytes": sum(c["naive_whole_file"]["bytes"] for c in ok),
              "progressive_bytes": sum(c["progressive"]["bytes"] for c in ok)}
    totals["progressive_over_naive_ratio"] = (round(totals["progressive_estimated_tokens"] / totals["naive_estimated_tokens"], 4)
                                              if totals["naive_estimated_tokens"] else None)
    out: dict[str, Any] = {
        "result_type": RESULT_TYPE, "claim": CLAIM,
        "baseline_sha": sha or "UNAVAILABLE (not a git checkout)",
        "working_tree_modified_tracked_files": None if status is None else len(status.splitlines()),
        "baseline_sha_note": "SHA is HEAD when the run was made; modified tracked or untracked files are covered by the corpus hash, not by the SHA.",
        "corpus": corpus,
        "ground_truth": _truth_summary(truth, cats, corpus),
        "estimator": "chars/4 (estimate)",
        "categories": cats, "totals": totals,
        "not_measured": ["live agent behaviour", "native provider tokens", "tool (CBM/Serena/Headroom) savings",
                         "correctness of any agent answer", "latency", "cost"],
        "workload_shapes_covered": ["shabi-platform"],
        "workload_shapes_not_covered": ["legacy-csharp", "react-typescript", "python-api"],
        "workload_shapes_not_covered_note": "no token measurement for these shapes; their known-answer file retrieval is scored in fixture_known_answers",
        "fixture_known_answers": _fixture_scores(root),
    }
    if include_capability_loading:
        out["capability_loading"] = _capability_loading(root)
    return out


def _truth_summary(truth: dict | None, cats: list[dict], corpus: dict) -> dict:
    if truth is None:
        return {"status": "UNAVAILABLE", "note": f"{TRUTH_PATH.as_posix()} not found or unreadable; no precision/recall reported"}
    scored = [c["selection_quality"] for c in cats if c.get("selection_quality")]
    tp = sum(q["true_positive"] for q in scored)
    sel = sum(q["selected"] for q in scored)
    exp = sum(q["expected"] for q in scored)
    current = (truth.get("recorded_corpus") or {}).get("sha256") == corpus["sha256"]
    return {"status": "CURRENT" if current else "CORPUS_CHANGED_SINCE_RECORDED",
            "file": TRUTH_PATH.as_posix(), "label": RESULT_TYPE, "method": truth.get("method"),
            "recorded_corpus_sha256": (truth.get("recorded_corpus") or {}).get("sha256"),
            "micro_precision": round(tp / sel, 4) if sel else None, "micro_recall": round(tp / exp, 4) if exp else None,
            "note": "precision/recall of the progressive-loading FILE selection against an AST-derived expected file set; "
                    "an offline estimate of retrieval quality, not a measure of agent answer correctness"}


def _capability_loading(root: Path) -> dict:
    """Metadata-only vs full-body loading for the plan of each category task (no tools enabled: deterministic)."""
    try:
        from ..registry import load_bundle
        from ..routing import build_plan
        bundle = load_bundle(root) if root != platform_root() else load_bundle()
        rows = []
        for c in CATEGORIES:
            plan = build_plan(c["task"], {}, bundle, validate=False)
            t = plan["context_loading"]["totals"]
            rows.append({"id": c["id"], "skills": len(plan["skills"]), "tools": len(plan["tools"]),
                         "loaded_now_tokens": t["loaded_now_tokens"], "naive_all_full_tokens": t["naive_all_full_tokens"]})
        return {"label": RESULT_TYPE, "project": "empty manifest (no tools enabled)", "rows": rows}
    except Exception as exc:  # a failure is reported, never hidden
        return {"label": RESULT_TYPE, "error": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":  # pragma: no cover - maintenance entry point
    import sys

    if "--write-truth" in sys.argv:
        print(write_truth())
