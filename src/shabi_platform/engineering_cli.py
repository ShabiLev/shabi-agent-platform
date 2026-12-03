"""CLI wiring for the engineering layer (``shabi engineering ...``).

Registered from cli.py via ``register(subparsers)``. Read-only by default: anything that writes
(``hook apply``/``hook uninstall``/``hook rollback``/``hook trust``/``hook verify``/``worktree recover``)
needs an explicit flag or sub-command and only touches project-scoped / tool-owned locations.
The user's global ~/.claude configuration is never written.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _state(args) -> str:
    return args.state_dir or os.environ.get("SHABI_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".shabi", "state")


def cmd_engineering(args) -> int:
    act = args.eng_action
    if act == "host":
        from .engineering.host import discover_host
        _out(discover_host(repo=args.repo, probe=not args.no_probe))
        return 0
    if act == "worktree":
        from .engineering.worktrees import WorktreeManager
        mgr = WorktreeManager(args.repo, Path(_state(args)) / "worktrees")
        if args.wt_action == "status":
            _out(mgr.inspect())
        elif args.wt_action == "recover":
            _out(mgr.recover())
        return 0
    if act == "hook":
        from .engineering import hook_dispatcher as hd
        from .engineering import hook_install as hi
        sd = _state(args)
        if args.hook_action == "report":
            _out(hd.enforcement_report(args.harness, args.project_dir, sd))
            return 0
        if args.hook_action in ("preview", "apply"):
            kw = dict(state_dir=sd, python=args.python)
            if args.hook_action == "preview":
                plan = hi.plan_install(args.project_dir, args.events, **kw)
                print(plan["diff"] or "(no changes)")
                _out({k: v for k, v in plan.items() if k not in ("new_text", "old_text", "wanted", "diff")})
                return 0
            _out(hi.apply_install(args.project_dir, args.events, apply=True, force_owned=args.force_owned, **kw))
            return 0
        if args.hook_action == "uninstall":
            if not args.apply:
                plan = hi.plan_uninstall(args.project_dir)
                print(plan["diff"] or "(no owned entries)")
                return 0
            _out(hi.apply_uninstall(args.project_dir, apply=True, force_owned=args.force_owned))
            return 0
        if args.hook_action == "rollback":
            _out(hi.rollback(args.project_dir))
            return 0
        if args.hook_action == "trust":
            hd.TrustStore(sd).trust(args.project_dir, "trusted via CLI")
            _out({"trusted": True, "project": os.path.realpath(args.project_dir)})
            return 0
        if args.hook_action == "verify":
            _out(hd.record_native_verification(sd, args.project_dir, args.harness, args.event, harness_version=args.harness_version,
                                               evidence=args.evidence))
            return 0
    if act == "debug-validate":
        from .engineering.debugging import validate_record
        res = validate_record(json.loads(Path(args.record).read_text(encoding="utf-8")))
        _out(res)
        return 0 if res["status"] == "VALID" else 1
    if act == "checkpoint":
        from .engineering import checkpoint as cp
        if args.cp_action == "resume":
            res = cp.resume_check(args.repo, args.checkpoint, state_root=_state(args), claim=not args.no_claim,
                                  allow_unrecorded_dirty=args.allow_unrecorded_dirty)
            _out(res)
            return 0 if res["can_resume"] else 1
        if args.cp_action == "latest":
            _out(cp.latest_checkpoint(_state(args), args.repo))
            return 0
    return 2


def register(subparsers) -> None:
    p = subparsers.add_parser("engineering", help="Engineering layer: worktrees, hooks, host facts, checkpoints, debugging records")
    p.add_argument("--state-dir", default=None, help="tool-owned state directory (default $SHABI_STATE_DIR or ~/.shabi/state)")
    sub = p.add_subparsers(dest="eng_action", required=True)

    x = sub.add_parser("host", help="Probe installed harnesses/git/python (safe --version probes only)")
    x.add_argument("--repo", default=None)
    x.add_argument("--no-probe", action="store_true")

    w = sub.add_parser("worktree", help="Inspect/recover tool-owned git worktrees")
    w.add_argument("wt_action", choices=["status", "recover"])
    w.add_argument("--repo", required=True)

    h = sub.add_parser("hook", help="Runtime hook artifacts for Claude Code (project-scoped only)")
    h.add_argument("hook_action", choices=["report", "preview", "apply", "uninstall", "rollback", "trust", "verify"])
    h.add_argument("--project-dir", required=True)
    h.add_argument("--harness", default="claude")
    h.add_argument("--events", nargs="*", default=None)
    h.add_argument("--python", default=None)
    h.add_argument("--apply", action="store_true", help="uninstall: actually write (default is a preview)")
    h.add_argument("--force-owned", action="store_true")
    h.add_argument("--event", default="pre_tool")
    h.add_argument("--harness-version", default="")
    h.add_argument("--evidence", default="")

    d = sub.add_parser("debug-validate", help="Validate a systematic-debugging record (JSON)")
    d.add_argument("record")

    c = sub.add_parser("checkpoint", help="Checkpoint resume verification")
    c.add_argument("cp_action", choices=["resume", "latest"])
    c.add_argument("--repo", required=True)
    c.add_argument("--checkpoint", default=None)
    c.add_argument("--no-claim", action="store_true")
    c.add_argument("--allow-unrecorded-dirty", action="store_true")
    p.set_defaults(func=cmd_engineering)
