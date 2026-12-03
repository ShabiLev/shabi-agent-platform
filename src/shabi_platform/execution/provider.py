"""Provider-neutral execution interface and registry-driven provider selection.

Providers are declared as DATA in ``config/execution.yaml``. ``KIND_FACTORIES``
maps a provider *kind* (not a vendor) to an implementation class; adding another
CLI harness is a YAML change. A provider reports honestly what it can truly do
(``capabilities``) and whether it is usable (``status``); it never decides
authorization -- every action it performs goes through ``ToolBoundary``.
"""
from __future__ import annotations

import importlib
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Mapping, Protocol, runtime_checkable

from ..registry import load_yaml, platform_root

CONNECTED = "CONNECTED"
NOT_CONNECTED = "NOT_CONNECTED"
NOT_VERIFIED = "NOT_VERIFIED"
STATUS_VALUES = (CONNECTED, NOT_CONNECTED, NOT_VERIFIED)

KIND_FACTORIES = {
    "deterministic-reference": "shabi_platform.execution.local_command:LocalCommandProvider",
    "cli-harness": "shabi_platform.execution.cli_harness:CliHarnessProvider",
}
CONFIG_REL = ("config", "execution.yaml")


class ExecutionConfigError(ValueError):
    """Malformed execution config: fails loudly."""


@dataclass
class StatusReport:
    status: str
    reason: str
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Capabilities:
    edit_files: bool = False
    run_commands: bool = False
    network: bool = False
    delegation: bool = False
    # "boundary": every action is mediated by ToolBoundary.
    # "post-hoc": the provider acts opaquely; the runner verifies the result
    # (changed files vs allowed_paths) afterwards and rejects violations.
    enforcement: str = "boundary"
    is_ai_agent: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExecutionEvent:
    type: str  # started | action | denied | finished
    ts: float
    data: dict = field(default_factory=dict)


@dataclass
class ExecutionResult:
    outcome: str  # completed | failed | timeout | cancelled | error | denied
    events: list[ExecutionEvent] = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0
    exit_code: int | None = None
    message: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class TaskBrief:
    plan_id: str
    task_id: str
    goal: str
    acceptance_criteria: list[str]
    allowed_paths: list[str]
    commands: list[dict]
    risk: str = "low"
    data_classification: str = "CONFIDENTIAL"
    task: dict = field(default_factory=dict)

    def prompt(self) -> str:
        crit = "\n".join(f"- {c}" for c in self.acceptance_criteria)
        paths = ", ".join(self.allowed_paths) or "(none)"
        return (f"Task {self.task_id}: {self.goal}\nAcceptance criteria:\n{crit}\n"
                f"You may only modify these paths: {paths}. Do not touch anything else.")


@runtime_checkable
class ExecutionProvider(Protocol):
    name: str
    kind: str

    def status(self) -> StatusReport: ...
    def capabilities(self) -> Capabilities: ...
    def execute(self, task_brief: TaskBrief, sandbox: Any, boundary: Any) -> ExecutionResult: ...


def now() -> float:
    return time.time()


def load_execution_config(path: str | Path | None = None) -> dict:
    p = Path(path) if path is not None else platform_root().joinpath(*CONFIG_REL)
    cfg = load_yaml(p)
    return check_execution_config(cfg)


def check_execution_config(cfg: Mapping[str, Any]) -> dict:
    for key in ("limits", "providers", "failure_classification", "secret_file_patterns", "env_passthrough",
                "command_policy"):
        if key not in cfg:
            raise ExecutionConfigError(f"execution config missing key: {key}")
    lim = cfg["limits"]
    for k in ("per_action_timeout_seconds", "task_timeout_seconds", "max_output_bytes", "max_actions"):
        v = lim.get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
            raise ExecutionConfigError(f"limits.{k} must be a positive number")
    provs = cfg["providers"]
    if not isinstance(provs, dict) or not provs:
        raise ExecutionConfigError("providers must be a non-empty mapping")
    for name, p in provs.items():
        if not isinstance(p, dict):
            raise ExecutionConfigError(f"provider {name} must be a mapping")
        if p.get("kind") not in KIND_FACTORIES:
            raise ExecutionConfigError(f"provider {name}: unknown kind {p.get('kind')!r}")
        if not isinstance(p.get("enabled"), bool):
            raise ExecutionConfigError(f"provider {name}: enabled must be a boolean")
        if not isinstance(p.get("allowed_data_classifications"), list):
            raise ExecutionConfigError(f"provider {name}: allowed_data_classifications must be a list")
        if p["kind"] == "cli-harness":
            for k in ("binary", "version_argv", "help_argv", "required_help_tokens", "invocation"):
                if k not in p:
                    raise ExecutionConfigError(f"provider {name}: cli-harness needs {k}")
            if not isinstance(p.get("allow_paid_model_usage", False), bool):
                raise ExecutionConfigError(f"provider {name}: allow_paid_model_usage must be a boolean")
    return dict(cfg)


def build_provider(name: str, cfg: Mapping[str, Any], *, state_dir: str | Path | None = None,
                   allow_paid_model_usage: bool = False):
    spec = cfg["providers"].get(name)
    if spec is None:
        raise ExecutionConfigError(f"unknown provider {name!r}; known: {sorted(cfg['providers'])}")
    module, _, cls = KIND_FACTORIES[spec["kind"]].partition(":")
    klass = getattr(importlib.import_module(module), cls)
    return klass(name, spec, state_dir=state_dir, allow_paid_model_usage=allow_paid_model_usage)


def list_providers(cfg: Mapping[str, Any], *, state_dir=None, allow_paid_model_usage: bool = False) -> list[dict]:
    out = []
    for name in sorted(cfg["providers"]):
        prov = build_provider(name, cfg, state_dir=state_dir, allow_paid_model_usage=allow_paid_model_usage)
        st = prov.status()
        out.append({"name": name, "kind": prov.kind, "enabled": cfg["providers"][name]["enabled"],
                    "status": st.status, "reason": st.reason, "details": st.details,
                    "capabilities": prov.capabilities().as_dict()})
    return out
