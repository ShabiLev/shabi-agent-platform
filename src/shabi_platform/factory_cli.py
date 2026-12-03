"""CLI wiring for the Agent Factory (``shabi factory ...``) and the editorial checker (``shabi editorial check``).

Registered from cli.py via ``register(subparsers)``. Everything here is draft-only: generation writes to the draft
directory, never to the registries. ``promote`` produces a reviewed patch; ``--apply-to-registries`` writes only after
the approval verified, runs the audit and rolls back on failure. Reviewer keys come from the environment
(``SHABI_REVIEWER_KEY_<IDENTITY>``, identity upper-cased with non-alphanumerics -> ``_``) and are never stored.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from . import agent_factory as af
from . import editorial


def _authority():
    from .plan_lifecycle import ApprovalAuthority

    def resolve(ident: str):
        return os.environ.get("SHABI_REVIEWER_KEY_" + re.sub(r"[^A-Za-z0-9]", "_", ident).upper())

    return ApprovalAuthority(resolve)


def _run(args):
    from .plan_lifecycle import load_reviewer_run
    return load_reviewer_run(getattr(args, "reviewer_run_file", None))


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _draft_root(args) -> Path:
    return Path(args.draft_dir) if args.draft_dir else af.default_draft_root()


def _read_request(args) -> Any:
    if args.request_file:
        return json.loads(Path(args.request_file).read_text(encoding="utf-8"))
    if args.requirement:
        req: dict[str, Any] = {"requirement": args.requirement}
        if args.name:
            req["name"] = args.name
        if args.need:
            req["capabilities_required"] = list(args.need)
        if args.actor:
            req["generator"] = args.actor
        if args.mode:
            req["mode"] = args.mode
        return req
    raise af.FactoryError("give --request-file or --requirement")


def cmd_factory(args) -> int:
    act = args.factory_action
    try:
        dr = _draft_root(args)
        if act == "generate":
            res = af.generate(_read_request(args), draft_root=dr)
            _out(res if "bundle" in res and res["bundle"] is None else {
                "bundle_id": res["bundle"]["bundle_id"], "mode": res["bundle"]["mode_label"], "status": "DRAFT",
                "executable": False, "draft_dir": res.get("draft_dir"), "bundle_hash": res["bundle"]["bundle_hash"],
                "validation": res["validation"], "capability_report": res["capability_report"]})
            return 0 if res.get("validation", {}).get("valid", False) else 1
        if act == "list":
            _out(af.list_drafts(dr))
        elif act == "preview":
            _out(af.preview(af.load_draft(dr, args.bundle_id)))
        elif act == "validate":
            res = af.validate_draft(af.load_draft(dr, args.bundle_id))
            _out(res)
            return 0 if res["valid"] else 1
        elif act == "dry-run":
            res = af.dry_run(af.load_draft(dr, args.bundle_id))
            _out(res)
            return 0 if res["walk_ok"] else 1
        elif act == "eval":
            res = af.run_evals(af.load_draft(dr, args.bundle_id))
            _out(res)
            return 0 if res["passed"] else 1
        elif act == "history":
            d = dr / args.bundle_id
            errs = af.verify_history(d)
            _out({"entries": af.read_history(d), "chain_ok": not errs, "errors": errs})
            return 0 if not errs else 1
        elif act == "export":
            p = af.export_to_file(af.load_draft(dr, args.bundle_id), args.out)
            _out({"exported": str(p)})
        elif act == "import":
            _out(af.import_package(args.package, dr, args.actor))
        elif act == "approval-payload":
            plan_id, task, evidence = af.approval_payload(af.load_draft(dr, args.bundle_id))
            _out({"plan_id": plan_id, "task": task, "evidence": evidence})
        elif act == "promote":
            if args.apply_to_registries:
                res = af.promote_and_apply(dr, args.bundle_id, reviewer=args.reviewer, token=args.token, authority=_authority(),
                                           reviewer_run=_run(args))
                _out(res)
                return 0 if res["apply"]["applied"] else 1
            _out(af.promote(dr, args.bundle_id, reviewer=args.reviewer, token=args.token, authority=_authority(),
                            reviewer_run=_run(args)))
    except (af.FactoryError, FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"REFUSED: {exc}")
        return 1
    return 0


def cmd_editorial(args) -> int:
    src = Path(args.source).read_text(encoding="utf-8")
    rew = Path(args.rewrite).read_text(encoding="utf-8")
    res = editorial.check_rewrite(src, rew)
    _out(res.to_dict())
    return 0 if res.ok else 1


def register(subparsers) -> None:
    p = subparsers.add_parser("factory", help="Agent Factory: requirements to DRAFT bundles (never edits registries without approval)")
    p.add_argument("--draft-dir", default=None, help="draft directory (default from config/agent-factory.yaml)")
    sub = p.add_subparsers(dest="factory_action", required=True)
    actor = ("--actor", {"default": os.environ.get("USERNAME") or os.environ.get("USER") or "cli"})

    def add(name, *flags, **kw):
        x = sub.add_parser(name, help=kw.get("help"))
        for flag, opts in flags:
            x.add_argument(flag, **opts)
        return x

    bid = ("bundle_id", {})
    add("generate", ("--request-file", {"default": None}), ("--requirement", {"default": None}), ("--name", {"default": None}),
        ("--need", {"action": "append", "default": None, "help": "capability that must exist (repeatable)"}),
        ("--mode", {"choices": ["DETERMINISTIC", "MODEL_ASSISTED"], "default": None}), actor,
        help="generate a DRAFT bundle (DETERMINISTIC; MODEL_ASSISTED is NOT_CONNECTED)")
    add("list")
    add("preview", bid)
    add("validate", bid)
    add("dry-run", bid)
    add("eval", bid)
    add("history", bid)
    add("export", bid, ("--out", {"required": True}))
    add("import", ("package", {}), actor)
    add("approval-payload", bid, help="print what a reviewer signs to approve promotion")
    add("promote", bid, ("--reviewer", {"required": True}), ("--token", {"required": True}),
        ("--reviewer-run-file", {"default": None, "help": "JSON file holding the platform-signed reviewer-run record (`shabi approval-run`); required on production approval paths"}),
        ("--apply-to-registries", {"action": "store_true", "help": "write registries only after verified approval and a passing audit; rolls back otherwise"}),
        help="verify independent approval and emit a reviewed patch")
    p.set_defaults(func=cmd_factory)

    e = subparsers.add_parser("editorial", help="Deterministic rewrite fidelity checker (validator only; does not rewrite text)")
    esub = e.add_subparsers(dest="editorial_action", required=True)
    chk = esub.add_parser("check", help="check that a rewrite preserved numbers, quotes, identifiers, language and direction")
    chk.add_argument("--source", required=True)
    chk.add_argument("--rewrite", required=True)
    chk.set_defaults(func=cmd_editorial)
