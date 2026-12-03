"""Smart project onboarding: read-only stack detection and a minimal, safe
`.shabi/project.yaml` generator (schemaVersion 3).

Safety properties (each covered by tests):
* detection is read-only, bounded (file count, depth, per-file bytes) and never
  follows symlinks or Windows junctions;
* nothing outside the approved root is read; a resolved-path containment check
  guards every file read;
* secret-like files (env files, keys, credential stores) are recorded by
  presence only -- their contents are never opened;
* generated defaults are conservative: classification comes from
  config/governance.yaml, no external egress, no writes, empty allowlists;
* an existing `.shabi/project.yaml` is never overwritten; applying the same
  preview twice is a no-op (idempotent).

No git, network or subprocess access is used.
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from .governance import load_governance_config
from .registry import platform_root
from .schemas import load_project_schema

MAX_FILES = 5000
MAX_DEPTH = 6
MAX_READ_BYTES = 256 * 1024
MANIFEST_REL = ".shabi/project.yaml"
PROFILES = ("corporate", "private")

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "dist", "build", "target",
    "__pycache__", ".idea", ".gradle", ".tox", ".mypy_cache", ".pytest_cache",
    "htmlcov", ".next", "vendor",
}

EXT_LANG = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".java": "java", ".kt": "kotlin",
    ".kts": "kotlin", ".go": "go", ".rs": "rust", ".cs": "csharp", ".rb": "ruby",
    ".php": "php", ".swift": "swift", ".sql": "sql", ".sh": "shell", ".ps1": "powershell",
    ".html": "html", ".css": "css", ".c": "c", ".cpp": "cpp", ".dart": "dart",
}

# Manifest files (name -> ecosystem). Only presence is needed; a few are read
# for dependency hints (see HINT_FILES).
MANIFEST_FILES = {
    "package.json": "node", "pyproject.toml": "python", "requirements.txt": "python",
    "setup.py": "python", "setup.cfg": "python", "Pipfile": "python", "pom.xml": "maven",
    "build.gradle": "gradle", "build.gradle.kts": "gradle", "settings.gradle": "gradle",
    "go.mod": "go", "Cargo.toml": "rust", "Gemfile": "ruby", "composer.json": "php",
    "pubspec.yaml": "dart", "Package.swift": "swift", "AndroidManifest.xml": "android",
}
HINT_FILES = {"package.json", "pyproject.toml", "requirements.txt", "Pipfile", "pom.xml",
              "build.gradle", "build.gradle.kts", "go.mod", "Cargo.toml", "composer.json"}

TEST_MARKERS = {
    "pytest.ini": "pytest", "conftest.py": "pytest", "tox.ini": "tox",
    "jest.config.js": "jest", "jest.config.ts": "jest", "vitest.config.ts": "vitest",
    "vitest.config.js": "vitest", "playwright.config.ts": "playwright",
    "playwright.config.js": "playwright", "cypress.config.js": "cypress",
    "cypress.config.ts": "cypress", ".mocharc.json": "mocha", "karma.conf.js": "karma",
}
TEST_DEP_HINTS = {
    "pytest": "pytest", "jest": "jest", "vitest": "vitest", "mocha": "mocha",
    "playwright": "playwright", "cypress": "cypress", "junit": "junit", "unittest2": "unittest",
}
CI_MARKERS = {
    ".gitlab-ci.yml": "gitlab-ci", "azure-pipelines.yml": "azure-pipelines",
    "Jenkinsfile": "jenkins", ".travis.yml": "travis", "bitbucket-pipelines.yml": "bitbucket",
}
HARNESS_MARKERS = {
    "CLAUDE.md": "claude-code", ".claude": "claude-code", "AGENTS.md": "agents-md",
    ".codex": "codex", ".cursor": "cursor", ".cursorrules": "cursor", "GEMINI.md": "gemini",
    ".windsurfrules": "windsurf", ".aider.conf.yml": "aider",
}
DB_DEP_HINTS = {
    "sqlserver": ("pyodbc", "pymssql", "mssql", "tedious", "sqlserver", "mssql-jdbc"),
    "mongodb": ("pymongo", "mongoose", "mongodb", "motor"),
    "postgres": ("psycopg", "asyncpg", "pg", "postgres", "postgresql"),
    "mysql": ("mysql", "mysqlclient", "pymysql", "mariadb"),
    "sqlite": ("sqlite", "better-sqlite3"),
    "redis": ("redis", "ioredis"),
}
DB_FILE_HINTS = {".sql": "sql-files", "schema.prisma": "prisma"}

SECRET_NAME_RE = re.compile(
    r"(^\.env(\..*)?$|\.env$|\.pem$|\.key$|\.pfx$|\.p12$|\.jks$|\.keystore$|\.tfvars$|"
    r"^id_(rsa|dsa|ecdsa|ed25519)|^credentials?(\.|$)|^secrets?(\.|$)|^\.npmrc$|^\.pypirc$|"
    r"^\.netrc$|service[-_]?account.*\.json$)",
    re.IGNORECASE,
)


class InitError(Exception):
    """Raised for refused or unsafe onboarding operations."""


# --------------------------------------------------------------------------- helpers

def is_secret_name(name: str) -> bool:
    return bool(SECRET_NAME_RE.search(name))


def _is_link_like(path: Path) -> bool:
    """True for symlinks and Windows junctions / reparse points."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
    except OSError:
        return True
    flags = getattr(st, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(flags & reparse)


def _inside(root_resolved: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root_resolved)
        return True
    except (ValueError, OSError):
        return False


def _safe_read(root_resolved: Path, path: Path) -> str | None:
    """Read a small regular in-root, non-link, non-secret file. Else None."""
    if is_secret_name(path.name) or _is_link_like(path) or not _inside(root_resolved, path):
        return None
    try:
        if not path.is_file() or path.stat().st_size > MAX_READ_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._")
    return cleaned[:64] or "project"


def _dep_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9][a-z0-9_.@/-]*", text.lower()))


def _match_hints(tokens: set[str], hints: tuple[str, ...]) -> bool:
    for token in tokens:
        base = token.split("/")[-1].lstrip("@")
        for hint in hints:
            if base == hint or base.startswith(hint + "-") or base.startswith(hint + "_") \
                    or base.startswith(hint + "."):
                return True
    return False


# --------------------------------------------------------------------------- detection

def detect_project(root) -> dict:
    """Read-only, bounded detection. Returns facts plus an `uncertainty` list."""
    root_path = Path(root)
    if not root_path.is_dir():
        raise InitError("project root is not a directory")
    if _is_link_like(root_path):
        raise InitError("project root must not be a symlink or junction")
    rr = root_path.resolve()

    lang_counts: dict[str, int] = {}
    manifests: set[str] = set()
    manifest_paths: list[Path] = []
    test_tools: set[str] = set()
    ci: set[str] = set()
    harnesses: set[str] = set()
    databases: set[str] = set()
    secret_files: list[str] = []
    top_dirs: list[str] = []
    top_files: list[str] = []
    skipped_links = 0
    files_seen = 0
    truncated = False
    has_tests_dir = False
    ci_github = False
    layout_flags: set[str] = set()

    def rel(p: Path) -> str:
        return p.relative_to(rr).as_posix() if p != rr else "."

    stack: list[tuple[Path, int]] = [(rr, 0)]
    while stack:
        current, depth = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            name = entry.name
            if _is_link_like(path):
                skipped_links += 1
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                continue
            if depth == 0:
                (top_dirs if is_dir else top_files).append(name)
            if name in HARNESS_MARKERS and name != ".shabi":
                harnesses.add(HARNESS_MARKERS[name])
            if is_dir:
                if name == ".shabi":
                    continue
                if name in SKIP_DIRS:
                    continue
                if name == ".github" and depth == 0:
                    wf = path / "workflows"
                    if wf.is_dir() and not _is_link_like(wf):
                        ci_github = True
                    if (path / "copilot-instructions.md").is_file():
                        harnesses.add("copilot")
                if name in ("tests", "test", "__tests__", "spec") and depth <= 2:
                    has_tests_dir = True
                if name == ".circleci":
                    ci.add("circleci")
                if depth < MAX_DEPTH:
                    stack.append((path, depth + 1))
                else:
                    truncated = True
                continue
            if not is_file:
                continue
            files_seen += 1
            if files_seen > MAX_FILES:
                truncated = True
                stack.clear()
                break
            if is_secret_name(name):
                secret_files.append(rel(path))
                continue  # presence only; never classify by or read content
            ext = Path(name).suffix.lower()
            if ext in EXT_LANG:
                lang_counts[EXT_LANG[ext]] = lang_counts.get(EXT_LANG[ext], 0) + 1
            if ext == ".sql":
                databases.add("sql-files")
            if name in MANIFEST_FILES:
                manifests.add(name)
                if name in HINT_FILES and depth <= 2:
                    manifest_paths.append(path)
            if name in TEST_MARKERS:
                test_tools.add(TEST_MARKERS[name])
            if name in CI_MARKERS:
                ci.add(CI_MARKERS[name])
            if name == "schema.prisma":
                databases.add("prisma")
            if name.lower().startswith(("docker-compose", "compose.")) or name == "Dockerfile":
                layout_flags.add("containerized")

    if ci_github:
        ci.add("github-actions")

    for mp in manifest_paths:
        text = _safe_read(rr, mp)
        if text is None:
            continue
        tokens = _dep_tokens(text)
        for hint, tool in TEST_DEP_HINTS.items():
            if hint in tokens or _match_hints(tokens, (hint,)):
                test_tools.add(tool)
        for db, hints in DB_DEP_HINTS.items():
            if _match_hints(tokens, hints):
                databases.add(db)
        if mp.name == "package.json":
            try:
                pkg = json.loads(text)
                if isinstance(pkg, dict) and isinstance((pkg.get("scripts") or {}).get("test"), str):
                    test_tools.add("npm-test-script")
            except ValueError:
                pass
        if mp.name == "pyproject.toml" and "[tool.pytest" in text:
            test_tools.add("pytest")

    if has_tests_dir:
        layout_flags.add("tests-dir")
    for flag, names in (("src-layout", ("src",)), ("monorepo", ("packages", "apps", "services")),
                        ("docs-dir", ("docs", "doc"))):
        if any(n in top_dirs for n in names):
            layout_flags.add(flag)

    languages = [k for k, _ in sorted(lang_counts.items(), key=lambda kv: (-kv[1], kv[0]))]

    uncertainty: list[str] = []
    if not languages:
        uncertainty.append("no recognised source languages detected")
    if not manifests:
        uncertainty.append("no dependency manifest found; stack is inferred from file extensions only")
    if not test_tools:
        uncertainty.append("no test tooling detected; quality gates were not enabled")
    if not ci:
        uncertainty.append("no CI configuration detected")
    if secret_files:
        uncertainty.append("secret-like files present (contents never read); data classification kept conservative")
    if truncated:
        uncertainty.append(f"scan truncated at limits (max {MAX_FILES} files, depth {MAX_DEPTH}); facts may be incomplete")
    if skipped_links:
        uncertainty.append(f"{skipped_links} symlink/junction entries were not followed")
    uncertainty.append("data sensitivity cannot be detected automatically; review data.classification")

    return {
        "name": _sanitize_name(rr.name),
        "languages": languages,
        "language_file_counts": dict(sorted(lang_counts.items())),
        "manifests": sorted(manifests),
        "ecosystems": sorted({MANIFEST_FILES[m] for m in manifests}),
        "test_tools": sorted(test_tools),
        "ci": sorted(ci),
        "databases": sorted(databases),
        "harnesses": sorted(harnesses),
        "layout": {"top_level_dirs": sorted(top_dirs)[:40], "flags": sorted(layout_flags)},
        "secret_files_present": len(secret_files),
        "secret_file_paths": sorted(secret_files)[:20],
        "existing_shabi_manifest": (rr / ".shabi" / "project.yaml").exists(),
        "files_scanned": min(files_seen, MAX_FILES),
        "truncated": truncated,
        "skipped_links": skipped_links,
        "uncertainty": uncertainty,
    }


# --------------------------------------------------------------------------- manifest

def _project_types(facts: dict) -> list[str]:
    types: list[str] = []
    eco = set(facts.get("ecosystems") or [])
    langs = set(facts.get("languages") or [])
    if "android" in eco:
        types.append("mobile")
    if "node" in eco or langs & {"javascript", "typescript", "html", "css"}:
        types.append("web")
    if langs & {"python", "java", "go", "csharp", "rust", "ruby", "php", "kotlin"}:
        types.append("backend")
    if facts.get("databases"):
        types.append("data")
    return types or ["unknown"]


def _platform_version() -> str:
    try:
        text = (platform_root() / "VERSION").read_text(encoding="utf-8").strip()
        if re.fullmatch(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?", text):  # X.Y.Z with an optional PEP 440 pre-release suffix (0.4.0rc1)
            return text
    except OSError:
        pass
    return "0.4.0"


def validate_pack_selection(packs) -> list[str]:
    """Validate ``--packs`` against the registered domain packs; returns a deduplicated, ordered list."""
    from .packs import load_packs
    wanted: list[str] = []
    for p in packs or []:
        pid = str(p).strip()
        if pid and pid not in wanted:
            wanted.append(pid)
    known = load_packs()
    unknown = [p for p in wanted if p not in known]
    if unknown:
        raise InitError(f"unknown pack(s): {', '.join(unknown)}; available: {', '.join(sorted(known))}")
    return wanted


def resolve_classification(requested: str | None, gov: dict) -> str:
    """Data classification for the generated manifest. A request may only keep or TIGHTEN the platform default;
    loosening it is a deliberate manual edit, never an onboarding flag."""
    cfg = gov.get("data_classification") or {}
    default = cfg.get("default") or "CONFIDENTIAL"
    if not requested:
        return default
    order = cfg.get("order") or []
    level = str(requested).strip().upper().replace("-", "_").replace(" ", "_")
    if level not in order:
        raise InitError(f"unknown classification {requested!r}; expected one of {', '.join(order)}")
    if order.index(level) < order.index(default):
        raise InitError(f"classification {level} is lower than the platform default {default}; "
                        "onboarding never loosens it (edit .shabi/project.yaml deliberately if you must)")
    return level


def build_manifest(facts: dict, profile: str = "corporate", packs=None, classification: str | None = None) -> dict:
    """Minimal schemaVersion 3 manifest with conservative defaults."""
    if profile not in PROFILES:
        raise InitError(f"unknown profile {profile!r}; expected one of {', '.join(PROFILES)}")
    gov = load_governance_config()
    classification = resolve_classification(classification, gov)
    selected_packs = validate_pack_selection(packs)
    trust = gov.get("trust_tiers") or {}
    opt_in = set(trust.get("require_project_opt_in") or [])
    allowed = [t for t in (trust.get("default_allowed") or {}).get(profile, ["CORE", "VERIFIED"])
               if t not in opt_in] or ["CORE"]

    detected = {
        "ecosystems": facts.get("ecosystems") or [],
        "manifests": facts.get("manifests") or [],
        "test_tools": facts.get("test_tools") or [],
        "ci": facts.get("ci") or [],
        "databases": facts.get("databases") or [],
        "harnesses": facts.get("harnesses") or [],
        "layout_flags": (facts.get("layout") or {}).get("flags") or [],
    }
    manifest: dict = {
        "schemaVersion": 3,
        "project": {"name": facts.get("name") or "project", "type": _project_types(facts)},
        "platform": {"version": _platform_version()},
        "languages": {"code": list(facts.get("languages") or [])},
        "technology": {"detected": detected},
        "tools": {},
        "data": {"classification": classification, "external_egress": False},
        "tool_policy": {
            "profile": profile,
            "allowed_trust_tiers": allowed,
            "allow_external_egress": False,
            "allow_write": False,
            "denied_tools": [],
        },
        "onboarding": {
            "generated_by": "shabi init",
            "detection": "read-only; secret-like file contents never read",
            "uncertainty": list(facts.get("uncertainty") or []),
            "packs": selected_packs,
        },
    }
    if facts.get("secret_files_present"):
        manifest["known_risks"] = ["secret-like files exist in the repository; keep them out of agent context"]
    return manifest


def validate_generated(manifest: dict) -> list[str]:
    """Schema errors (empty list means valid) using the platform project schema."""
    validator = Draft202012Validator(load_project_schema())
    return [
        f"{'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
        for e in sorted(validator.iter_errors(manifest), key=lambda e: list(map(str, e.absolute_path)))
    ]


def render_manifest(manifest: dict) -> str:
    return yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True, default_flow_style=False)


# --------------------------------------------------------------------------- plan / apply

def _target(root: Path) -> Path:
    return root.resolve() / ".shabi" / "project.yaml"


def describe_existing(target: Path) -> dict | None:
    """Read-only summary of an existing project manifest (schema version, validity, next step)."""
    if not (target.exists() or target.is_symlink()) or _is_link_like(target):
        return None
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return {"schemaVersion": None, "valid": False, "next_step": f"fix the YAML syntax first ({type(exc).__name__})"}
    version = data.get("schemaVersion") if isinstance(data, dict) else None
    errors = validate_generated(data) if isinstance(data, dict) else ["<root>: not a mapping"]
    if version in (1, 2):
        step = "run `shabi migrate` (dry run) then `shabi migrate --apply`; `shabi migrate --rollback` undoes it"
    elif errors:
        step = "run `shabi validate` and fix the reported errors"
    else:
        step = "nothing to do; the manifest is current. Use `shabi doctor` to check readiness"
    return {"schemaVersion": version, "valid": not errors, "next_step": step}


def _preview_diff(target: Path, new_text: str, max_lines: int = 80) -> str:
    """Bounded unified diff (existing -> what init would generate). Informational only; never applied."""
    import difflib
    try:
        if _is_link_like(target):
            return ""
        old_text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    lines = list(difflib.unified_diff(old_text.splitlines(), new_text.splitlines(),
                                      fromfile=MANIFEST_REL + " (existing)", tofile=MANIFEST_REL + " (generated)", lineterm=""))
    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"... diff truncated ({len(lines) - max_lines} more lines)"]
    return chr(10).join(lines)


def plan_init(root, profile: str = "corporate", packs=None, classification: str | None = None) -> dict:
    """Preview only; writes nothing. status: create | unchanged | refused."""
    facts = detect_project(root)
    manifest = build_manifest(facts, profile, packs=packs, classification=classification)
    errors = validate_generated(manifest)
    if errors:
        raise InitError("generated manifest failed schema validation: " + "; ".join(errors))
    text = render_manifest(manifest)
    target = _target(Path(root))
    shabi_dir = target.parent
    status, reason = "create", ""
    if shabi_dir.exists() and _is_link_like(shabi_dir):
        status, reason = "refused", ".shabi is a symlink or junction; refusing to write through it"
    elif target.exists() or target.is_symlink():
        try:
            same = (not _is_link_like(target)) and target.read_text(encoding="utf-8") == text
        except OSError:
            same = False
        if same:
            status, reason = "unchanged", "identical manifest already present"
        else:
            status = "refused"
            reason = "existing .shabi/project.yaml is never overwritten; edit or migrate it manually"
    return {
        "status": status,
        "reason": reason,
        "profile": profile,
        "existing": describe_existing(target),
        "diff": _preview_diff(target, text) if status == "refused" else "",
        "actions": [{"action": "create" if status == "create" else "skip", "path": MANIFEST_REL}],
        "never_overwrite": [MANIFEST_REL],
        "facts": facts,
        "uncertainty": facts["uncertainty"],
        "manifest": manifest,
        "yaml": text,
    }


def apply_init(root, preview: dict) -> dict:
    """Write the previewed manifest atomically. Idempotent; never overwrites."""
    if not isinstance(preview, dict) or "yaml" not in preview or "manifest" not in preview:
        raise InitError("invalid preview; run plan_init first")
    errors = validate_generated(preview["manifest"])
    if errors:
        raise InitError("preview manifest failed schema validation: " + "; ".join(errors))
    if yaml.safe_load(preview["yaml"]) != preview["manifest"]:
        raise InitError("preview yaml does not match preview manifest")
    root_path = Path(root)
    if not root_path.is_dir() or _is_link_like(root_path):
        raise InitError("project root is not a plain directory")
    rr = root_path.resolve()
    target = _target(root_path)
    shabi_dir = target.parent
    if shabi_dir.exists() and (_is_link_like(shabi_dir) or not shabi_dir.is_dir()):
        raise InitError(".shabi is not a plain directory; refusing to write")
    if target.exists() or target.is_symlink():
        if not _is_link_like(target) and target.read_text(encoding="utf-8") == preview["yaml"]:
            return {"status": "unchanged", "path": MANIFEST_REL}
        raise InitError("existing .shabi/project.yaml is never overwritten")
    shabi_dir.mkdir(exist_ok=True)
    if not _inside(rr, shabi_dir):
        raise InitError(".shabi resolves outside the project root")
    fd, tmp_name = tempfile.mkstemp(prefix=".project.", suffix=".tmp", dir=shabi_dir)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(preview["yaml"])
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, target)  # atomic, fails if target appeared meanwhile
        except FileExistsError:
            raise InitError("existing .shabi/project.yaml is never overwritten")
        except OSError:
            if target.exists():
                raise InitError("existing .shabi/project.yaml is never overwritten")
            os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return {"status": "created", "path": MANIFEST_REL}
