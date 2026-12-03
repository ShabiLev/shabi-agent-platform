"""Packaging shim: ship the platform data (registries, config, schemas, skills ...) inside the wheel.

Project metadata lives in ``pyproject.toml``. The data directories live at the repository root (they are the
single source of truth and are edited as plain YAML/Markdown), so the build copies them into
``shabi_platform/_data`` of the BUILD tree only -- nothing is written into ``src/``. ``platform_root()``
resolves to that directory when the package is installed from a wheel.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

DATA_DIRS = (
    "adapters", "agents", "benchmarks", "commands", "conductor", "config", "evals", "examples",
    "hooks", "integrations", "learning", "local-home-template", "packs", "policies", "runtime",
    "schemas", "scripts", "security", "skills", "templates", "tools", "verification", "workflows",
)
DATA_FILES = ("VERSION",)
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".venv", "node_modules", "*.bak", "*.tmp")


class build_py_with_data(build_py):
    def run(self):
        super().run()
        root = Path(__file__).resolve().parent
        dest = Path(self.build_lib) / "shabi_platform" / "_data"
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        for name in DATA_DIRS:
            src = root / name
            if not src.is_dir():
                raise SystemExit(f"packaging error: platform data directory missing: {src}")
            shutil.copytree(src, dest / name, ignore=IGNORE)
        for name in DATA_FILES:
            shutil.copy2(root / name, dest / name)


setup(cmdclass={"build_py": build_py_with_data})
