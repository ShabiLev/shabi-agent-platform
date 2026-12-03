"""CLI wiring for the governed skill hub (``shabi hub ...``). Registered from cli.py via ``register``.

Mutating verbs act on the user-level hub state dir (outside the repo) and, for enable/disable/rollback,
only on ``<project>/.shabi/skills.enabled.yaml``. Reviewer keys come from the environment
(``SHABI_REVIEWER_KEY_<IDENTITY>``, identity upper-cased with non-alphanumerics -> ``_``); they are never stored.
"""
from __future__ import annotations

import json
import os
import sys
import re
from typing import Any

from .skillhub_store import HubError, HubStore


def _authority():
    from .plan_lifecycle import ApprovalAuthority

    def resolve(ident: str):
        return os.environ.get("SHABI_REVIEWER_KEY_" + re.sub(r"[^A-Za-z0-9]", "_", ident).upper())

    return ApprovalAuthority(resolve)


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def cmd_hub(args) -> int:
    store = HubStore(args.state_dir)
    act = args.hub_action
    try:
        if act == "discover":
            _out(store.discover(args.query))
        elif act == "import":
            meta = {"repo": args.repo, "ref": args.ref, "commit_sha": args.commit_sha}
            if args.url:
                meta["url"] = args.url
            if args.namespace:
                meta["namespace"] = args.namespace
            res = store.import_skill(args.path, meta, actor=args.actor, integrity_manifest=args.integrity_manifest, signature=args.signature)
            _out(res)
            return 0 if res.get("ok") else 1
        elif act == "list":
            _out(store.list_entries(args.status))
        elif act == "search":
            _out(store.search(args.query))
        elif act == "inspect":
            _out(store.inspect_entry(args.skill, args.version))
        elif act == "evaluate":
            isolation = None
            if getattr(args, "isolation", None):
                from .execution.isolation import build_isolation
                from .execution.provider import load_execution_config
                isolation = build_isolation(args.isolation, load_execution_config())
            res = store.evaluate(args.skill, args.version, actor=args.actor, isolation=isolation)
            _out(res)
            return 0 if res["static"] == "PASS" else 1
        elif act == "approval-request":
            _out(store.approval_request(args.skill, args.version))
        elif act == "approve":
            token = args.token
            if args.token_env:
                token = os.environ.get(args.token_env)
                if not token:
                    print(f"REFUSED: environment variable {args.token_env} is empty or unset")
                    return 1
            elif token:
                print("WARNING: --token on the command line is visible in process listings and shell history; "
                      "prefer --token-env NAME", file=sys.stderr)
            else:
                print("REFUSED: supply --token-env NAME (preferred) or --token")
                return 1
            from .plan_lifecycle import load_reviewer_run
            _out(store.approve(args.skill, args.version, args.reviewer, token, authority=_authority(),
                               acknowledge_overlap=args.acknowledge_overlap,
                               reviewer_run=load_reviewer_run(getattr(args, "reviewer_run_file", None))))
        elif act == "enable":
            _out(store.enable(args.skill, args.project, args.version, actor=args.actor))
        elif act == "disable":
            _out(store.disable(args.skill, args.project, actor=args.actor))
        elif act == "update":
            meta = {"repo": args.repo, "ref": args.ref, "commit_sha": args.commit_sha}
            if args.namespace:
                meta["namespace"] = args.namespace
            res = store.update(args.skill, args.path, meta, actor=args.actor)
            _out(res)
            return 0 if res.get("ok") else 1
        elif act == "rollback":
            _out(store.rollback(args.skill, args.to_version, args.project, actor=args.actor))
        elif act == "remove":
            _out(store.remove(args.skill, args.version, actor=args.actor))
        elif act == "status":
            _out(store.project_status(args.project))
        elif act == "verify":
            res = store.verify_ledger()
            _out(res)
            return 0 if res["ok"] else 1
        elif act == "export-manifest":
            _out(store.export_manifest(args.out, force=args.force))
        elif act == "import-manifest":
            if args.allow_unsigned:
                print("WARNING: --allow-unsigned: the manifest signature is not required; its entries are untrusted data and are imported QUARANTINED only", file=sys.stderr)
            res = store.import_manifest(args.path, actor=args.actor, allow_unsigned=args.allow_unsigned)
            _out(res)
            return 0 if res.get("ok") else 1
        elif act == "export-evidence":
            _out(store.export_evidence(args.skill, args.version))
        elif act == "export-registry-entry":
            _out(store.export_registry_entry(args.skill, args.version))
    except HubError as exc:
        print(f"REFUSED: {exc}")
        return 1
    return 0


def cmd_skill_convert(args) -> int:
    """``shabi skill convert <path> --from FORMAT``: static conversion to import candidates, or ``--export-to DIR``
    to write a portable Agent Skills folder. Never executes, installs or enables anything."""
    from . import skillhub_convert as conv
    try:
        if args.export_to:
            res = conv.export_agent_skill(args.target, args.export_to, name=args.name, description=args.description, license=args.license)
            _out(res)
            return 0 if res.get("exported") else 1
        res = conv.convert(args.target, args.source_format)
    except (conv.ConvertError, OSError) as exc:
        print(f"REFUSED: {exc}")
        return 1
    _out(res)
    if res.get("converter", {}).get("format") == "plugin":
        return 0 if res["plugin_disposition"] == "ACCEPT_FOR_REVIEW" else 1
    return 0 if res["import_ready"] else 1


def _extend_skill_parser(subparsers) -> None:
    """Add ``convert`` to the existing ``skill`` command (defined in cli.py) without changing its other actions."""
    sp = subparsers.choices.get("skill")
    if sp is None:
        return
    original = sp.get_default("func")
    for action in sp._actions:
        if action.dest == "action" and action.choices is not None:
            action.choices = list(action.choices) + ["convert"]
    sp.add_argument("--from", dest="source_format", choices=["agent-skills", "upstream-skill", "plugin"], default="upstream-skill",
                    help="convert: source format (default upstream-skill)")
    sp.add_argument("--export-to", default=None, help="convert: write a portable Agent Skills folder for TARGET (a Shabi skill folder) under this directory")
    sp.add_argument("--name", default=None, help="convert --export-to: override the exported skill name")
    sp.add_argument("--description", default=None, help="convert --export-to: override the description (<=1024 chars)")
    sp.add_argument("--license", default=None, help="convert --export-to: SPDX license to record")
    sp.set_defaults(func=lambda a: cmd_skill_convert(a) if a.action == "convert" else original(a))


def register(subparsers) -> None:
    _extend_skill_parser(subparsers)
    p = subparsers.add_parser("hub", help="Governed skill hub: import/evaluate/approve/enable/update/rollback/remove (offline, never executes)")
    p.add_argument("--state-dir", default=None, help="hub state dir (default: per-user state dir outside the repo)")
    sub = p.add_subparsers(dest="hub_action", required=True)

    def add(name, *flags, **kw):
        x = sub.add_parser(name, help=kw.get("help"))
        for flag, opts in flags:
            x.add_argument(flag, **opts)
        return x

    actor = ("--actor", {"default": os.environ.get("USERNAME") or os.environ.get("USER") or "cli"})
    skill = ("skill", {})
    ver = ("--version", {"default": None})
    proj = ("--project", {"default": "."})
    add("discover", ("query", {"nargs": "?"}), help="search the LOCAL curated source catalog (no network)")
    add("import", ("path", {}), ("--repo", {"required": True}), ("--ref", {"required": True}), ("--commit-sha", {"required": True}),
        ("--url", {"default": None}), ("--integrity-manifest", {"default": None}), ("--signature", {"default": None, "help": "detached Ed25519 signature file, verified against the pinned trusted signers in config/skillhub.yaml"}),
        ("--namespace", {"default": None, "help": "declared source namespace: hub key becomes NAMESPACE/NAME"}), actor,
        help="inspect and copy into quarantine")
    add("list", ("--status", {"default": None}))
    add("search", ("query", {}))
    add("inspect", skill, ver)
    add("evaluate", skill, ver, actor, ("--isolation", {"default": None, "help": "run the sandboxed behavioural probe inside this isolation backend (config/execution.yaml); never runs skill code"}))
    add("approval-request", skill, ver)
    add("approve", skill, ver, ("--reviewer", {"required": True}), ("--token", {"default": None, "help": "discouraged: visible in process listings"}),
        ("--token-env", {"default": None, "help": "name of an environment variable holding the approval token"}),
        ("--acknowledge-overlap", {"action": "store_true"}),
        ("--reviewer-run-file", {"default": None, "help": "JSON file holding the platform-signed reviewer-run record (`shabi approval-run`); required on production approval paths"}))
    add("enable", skill, ver, proj, actor)
    add("disable", skill, proj, actor)
    add("update", skill, ("path", {}), ("--repo", {"required": True}), ("--ref", {"required": True}),
        ("--commit-sha", {"required": True}), ("--namespace", {"default": None}), actor)
    add("rollback", skill, ("to_version", {}), ("--project", {"default": None}), actor)
    add("remove", skill, ver, actor)
    add("status", proj)
    add("verify")
    add("export-manifest", ("--out", {"default": None}), ("--force", {"action": "store_true"}))
    add("import-manifest", ("path", {}), actor, ("--allow-unsigned", {"action": "store_true", "help": "accept a manifest with NO signature (prints a warning); a present-but-invalid signature is never accepted"}),
        help="verify a manifest and re-register its entries as QUARANTINED stubs (never approved or enabled)")
    add("export-evidence", skill, ver)
    add("export-registry-entry", skill, ver)
    p.set_defaults(func=cmd_hub)
