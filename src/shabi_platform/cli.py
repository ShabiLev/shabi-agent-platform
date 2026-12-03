from __future__ import annotations
import sys
import argparse
import json
import os
from pathlib import Path

from .core import (
    doctor, load_manifest, load_yaml, validate_manifest, flatten_technology, enabled_map,
    build_plan, load_bundle, validate_bundle, build_capability_graph, audit,
    resolve_command, find_commands, command_help, list_commands, platform_root,
)


def header(title):
    print(f"\n=== {title} ===")


def cmd_doctor(args):
    """Platform health. Exit codes: 0 = no failures, 1 = NOT READY (or warnings with --strict), 2 = internal error."""
    from .doctor_report import build_report, exit_code
    as_json = bool(getattr(args, "json", False))
    strict = bool(getattr(args, "strict", False))
    report = build_report(probe_host=not bool(getattr(args, "no_probe", False)))
    code = exit_code(report, strict=strict)
    if as_json:
        report["exit_code"] = code
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return code
    header("Shabi Agent Platform Doctor")
    for t in report["tools"]:
        print(f"{t['id']:<18} {t['status']:<12} {t['command']}")
    print("\nGovernance states (spec section 30):")
    for cat, n in report["tool_categories"].items():
        if n:
            print(f"  {cat:<22} {n}")
    gate = report["execution_gate"]["summary"]
    print("\nExecution gate: " + ", ".join(f"{k}={v}" for k, v in gate.items()) + " (gated tools are never executed by the doctor)")
    ex = report["execution"]
    for p in ex.get("providers", []):
        print(f"  provider {p['name']:<14} {p['status']:<14} {p['reason'][:70]}")
    for i in ex.get("isolation", []):
        print(f"  isolation {i['name']:<13} {i['status']:<14} {i['reason'][:70]}")
    proj = report["project"]
    print(f"\nProject manifest: {proj['status']}" + (f" (schemaVersion {proj['schemaVersion']})" if proj.get("schemaVersion") else ""))
    if proj.get("next_step"):
        print("  next:", proj["next_step"])
    host = report["host"]
    for n, h in (host.get("harnesses") or {}).items():
        print(f"  harness {n:<10} {h.get('status')} {h.get('version') or ''}")
    nv = report["native_verification"]
    if "verified_count" in nv:
        print(f"  native harness verification: {nv['verified_count']} fully verified; config-only: {', '.join(nv['partial_config_only']) or 'none'}")
    for f in report["failures"]:
        print("  FAIL:", f)
    for w in report["warnings"]:
        print("  warn:", w)
    print("\nOverall:", report["overall"])
    return code


def cmd_project(_):
    path, data = load_manifest()
    header("Project")
    print("Manifest:", path)
    print("Name:", (data.get('project') or {}).get('name', '-'))
    print("Type:", ', '.join((data.get('project') or {}).get('type', [])) or '-')
    print("Platform:", (data.get('platform') or {}).get('version', '-'))
    print("Technology:", ', '.join(flatten_technology(data)) or '-')
    print("Capabilities:", ', '.join(enabled_map(data, 'capabilities')) or '-')
    print("Tools:", ', '.join(enabled_map(data, 'tools')) or '-')
    print("Quality:", ', '.join(enabled_map(data, 'quality')) or '-')
    print("Release:", ', '.join(enabled_map(data, 'release')) or '-')
    print("FlowProof:", "enabled" if (data.get('flowproof') or {}).get('enabled') else "disabled")
    return 0


def cmd_capabilities(_):
    _, data = load_manifest()
    header("Capabilities")
    print("Enabled capabilities:")
    [print(f"  * {x}") for x in enabled_map(data, 'capabilities')]
    print("\nEnabled tools:")
    [print(f"  * {x}") for x in enabled_map(data, 'tools')]
    return 0


def cmd_validate(_):
    path, data = load_manifest()
    header("Project Adapter Validation")
    errors = validate_manifest(data)
    if errors:
        print("FAIL:", path)
        [print("  -", e) for e in errors]
        return 1
    print("PASS:", path)
    return 0


def cmd_plan(args):
    from .core import ManifestError
    _, data = load_manifest()
    try:
        p = build_plan(args.task, data)
    except ManifestError as exc:
        print("ERROR: invalid project manifest:", exc)
        return 1
    header("Task Plan")
    print("Task:", p['task'])
    print("Classification:", ', '.join(p['classification']))
    print("Risk:", p['risk'])
    print("Workflow:", p['workflow'])
    for title, key in [("Team", "agents"), ("Skills", "skills"), ("Tools", "tools"), ("Gates", "gates")]:
        print(f"\n{title}:")
        [print("  -", x) for x in (p[key] or ['none'])]
    if p.get("tools_read_only"):
        print("\nTools (read-only; write capabilities withheld):")
        for tid in p["tools_read_only"]:
            print("  -", tid, (p.get("tool_permissions") or {}).get(tid, {}).get("withheld_capabilities", ""))
    ctx = p.get("context_policy") or {}
    if ctx:
        print("\nContext policy: gateway=%s enforcement=%s" % (ctx.get("gateway"), ctx.get("enforcement")))
    return 0


def cmd_agents(_):
    bundle = load_bundle()
    header("Registered Agents")
    for agent_id in sorted(bundle.agents):
        data = bundle.agents[agent_id].data
        print(f"  - {agent_id:<28} {data.get('name', '-')}")
    return 0


def cmd_skills(_):
    bundle = load_bundle()
    header("Registered Skills")
    for skill_id in sorted(bundle.skills):
        print(f"  - {skill_id}")
    return 0


def cmd_tools(_):
    bundle = load_bundle()
    header("Registered Tools")
    for tool_id, data in sorted(bundle.tools.items()):
        purpose = ", ".join(data.get("purpose") or []) if isinstance(data, dict) else ""
        print(f"  - {tool_id:<14} {purpose}")
    return 0


def cmd_workflows(_):
    bundle = load_bundle()
    header("Registered Workflows")
    for workflow_id in sorted(bundle.workflows):
        print(f"  - {workflow_id}")
    return 0


def cmd_graph(_):
    bundle = load_bundle()
    graph = build_capability_graph(bundle)
    header("Capability Graph")
    print(f"Agents: {len(graph.agent_ids())}  Skills: {len(graph.skill_ids())}  "
          f"Tools: {len(graph.tool_ids())}  Workflows: {len(graph.workflow_ids())}  "
          f"Policies: {len(graph.policy_ids())}")
    for agent_id in graph.agent_ids():
        print(f"\n{agent_id}")
        print("  skills:", ', '.join(graph.agent_skills.get(agent_id, [])) or '-')
        print("  tools: ", ', '.join(graph.agent_tools.get(agent_id, [])) or '-')
    return 0


def cmd_inspect(args):
    bundle = load_bundle()
    graph = build_capability_graph(bundle)
    header(f"Inspect {args.kind}: {args.id}")
    try:
        if args.kind == "agent":
            result = graph.inspect_agent(args.id)
        elif args.kind == "skill":
            result = graph.inspect_skill(args.id)
        elif args.kind == "tool":
            result = graph.inspect_tool(args.id)
        else:
            result = graph.inspect_workflow(args.id)
    except KeyError as exc:
        print("ERROR:", exc)
        return 1
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


def cmd_audit(_):
    header("Platform Audit")
    report = audit()
    print("Agents:", report["agents"])
    print("Skills:", report["skills"])
    print("Tools:", report["tools"])
    print("Workflows:", report["workflows"])
    print("Policies:", report["policies"])
    print("Domain packs:", report["packs"])
    print("Commands:", report["commands"])
    print("Command project profiles:", report["command_projects"])
    print("Routing rules:", report["routing_rules"])
    print("Runtime events:", report["runtime_events"])
    print("Runtime hooks:", report["runtime_hooks"])
    print("Evals:", report["evals"])
    print("Verification checks:", report["verification_checks"])
    print("Security rules:", report["security_rules"])
    print("Harness adapters:", report["adapters"])
    print("Lifecycle hook rules:", report["lifecycle_hook_rules"])
    print("Orphaned skills:", ', '.join(report["orphaned_skills"]) or 'none')
    print("Orphaned tools:", ', '.join(report["orphaned_tools"]) or 'none')
    if report["errors"]:
        print("\nFAIL: registry validation errors found")
        [print("  -", e) for e in report["errors"]]
    else:
        print("\nPASS: all registries and cross-references are valid")
    return 0 if report["status"] == "PASS" else 1


def _print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def cmd_commands(args):
    rows = list_commands(category=args.category)
    if args.json:
        _print_json(rows)
        return 0
    header("Slash Commands")
    current = None
    for row in rows:
        if row["category"] != current:
            current = row["category"]
            print(f"\n{current}:")
        print(f"  /{row['name']:<22} {row['implementation_type']:<22} {row['description']}")
    return 0


def cmd_command_help(args):
    _print_json(command_help(args.name))
    return 0


def cmd_find_command(args):
    results = find_commands(" ".join(args.query), limit=args.limit)
    _print_json(results)
    return 0 if results else 1


def cmd_command(args):
    invocation = list(args.invocation)
    parsed_head = invocation[0] if invocation else ""
    remainder = " ".join(invocation[1:]).strip()
    if parsed_head == "/help" and remainder:
        _print_json(command_help(remainder))
        return 0
    if parsed_head == "/commands":
        rows = list_commands(category=remainder or None)
        _print_json(rows)
        return 0
    if parsed_head == "/find-command":
        _print_json(find_commands(remainder))
        return 0
    _print_json(resolve_command(invocation))
    return 0


def cmd_generate_commands(args):
    from .command_artifacts import generate_command_artifacts
    report = generate_command_artifacts()
    _print_json(report)
    return 0


def _enabled_tool_ids():
    try:
        _, data = load_manifest()
    except FileNotFoundError:
        return set()
    return set(enabled_map(data, 'tools'))


def _tool_def(bundle, tool_id):
    if tool_id not in bundle.tools:
        raise KeyError(f"Unknown tool '{tool_id}'")
    return bundle.tools[tool_id]


def cmd_tool_inspect(args):
    from .tool_runtime import inspect_tool
    bundle = load_bundle()
    try:
        tool_def = _tool_def(bundle, args.id)
    except KeyError as exc:
        print("ERROR:", exc)
        return 1
    _print_json(inspect_tool(tool_def, _enabled_tool_ids()))
    return 0


def cmd_tool_doctor(args):
    from .tool_runtime import inspect_tool
    bundle = load_bundle()
    try:
        tool_def = _tool_def(bundle, args.id)
    except KeyError as exc:
        print("ERROR:", exc)
        return 1
    report = inspect_tool(tool_def, _enabled_tool_ids())
    header(args.id.upper())
    rows = [
        ("Declared", "declared"), ("Installed", "installed"), ("Version", "version"),
        ("Configuration", "configuration"), ("Authentication", "authentication"),
        ("Permissions", "permissions"), ("Health Check", "health"), ("Smoke Test", "smoke"),
        ("Evidence Support", "evidence_support"),
    ]
    for label, key in rows:
        print(f"{label + ':':<19} {report['checks'][key]}")
    print(f"\nRuntime Status: {report['state']}")
    return 0 if report["state"] == "READY" else 1


def cmd_tool_smoke(args):
    from .tool_runtime import smoke_test
    bundle = load_bundle()
    try:
        tool_def = _tool_def(bundle, args.id)
    except KeyError as exc:
        print("ERROR:", exc)
        return 1
    result = smoke_test(tool_def, _enabled_tool_ids())
    _print_json(result)
    return 0 if result["smoke"] in ("PASS", "N/A") else 1


def cmd_tool_verify(args):
    """Run a tool's own declared probes through the execution gate and record the result
    outside the repository tree. Never edits a tool definition or marks it VERIFIED."""
    from .tool_runtime import verify_tool
    bundle = load_bundle()
    try:
        tool_def = _tool_def(bundle, args.id)
        manifest_path, _ = load_manifest()
    except (KeyError, FileNotFoundError) as exc:
        print("ERROR:", exc)
        return 1
    try:
        result = verify_tool(tool_def, enabled_tool_ids=_enabled_tool_ids(), project_root=manifest_path.parent.parent)
    except ValueError as exc:  # e.g. verification state directory inside the repository tree
        print("ERROR:", exc)
        return 1
    _print_json(result)
    return 0 if result.get("result") == "PROBE_PASSED" or result.get("status") == "PROBE_PASSED" else 1


def cmd_tool_evidence(args):
    from .tool_runtime import evidence_report
    bundle = load_bundle()
    try:
        tool_def = _tool_def(bundle, args.id)
    except KeyError as exc:
        print("ERROR:", exc)
        return 1
    _print_json(evidence_report(tool_def))
    return 0


def cmd_tools_status(_):
    from .tool_runtime import status_report
    bundle = load_bundle()
    try:
        _, data = load_manifest()
        enabled_tools, enabled_caps = set(enabled_map(data, 'tools')), set(enabled_map(data, 'capabilities'))
    except FileNotFoundError:
        enabled_tools, enabled_caps = set(), set()
    rows = status_report(bundle.tools, enabled_tools, enabled_caps)
    header("Tool Runtime Status")
    for row in rows:
        print(f"  {row['id']:<14} {row['status']:<12} {row['state']:<14} {row['command']}")
    return 0 if not any(row["status"] == "FAIL" for row in rows) else 1


def cmd_broker(args):
    from .governance import broker_select, governed_candidates
    from .classify import classify_task
    bundle = load_bundle()
    _, data = load_manifest()
    tags = set(classify_task(args.task, data, bundle)["tags"])
    candidates = governed_candidates(bundle.tools, tags) | set(args.tool or [])
    from .tool_runtime import resolve_installed_version
    enabled = _enabled_tool_ids()
    from .classify import classify_risk
    risk = classify_risk(args.task, tags, bundle)["level"]
    result = broker_select(bundle.tools, candidates, data,
                           {"task_tags": tags, "write_required": bool(args.write), "risk": risk},
                           version_resolver=lambda tool: resolve_installed_version(tool, enabled))
    _print_json(result)
    return 0


def cmd_packs(args):
    import json as _json
    from .packs import load_packs, select_packs, pack_dry_run, validate_packs
    packs = load_packs()
    if args.action == "list":
        for pid, pack in sorted(packs.items()):
            print(f"{pid}	{pack.get('maturity')}	{pack.get('summary', '')}")
        return 0
    if args.action == "validate":
        errors = validate_packs()
        [print("  -", e) for e in errors]
        print("PASS" if not errors else "FAIL")
        return 0 if not errors else 1
    if args.action == "select":
        print(chr(10).join(select_packs(args.args)) or "(no matching pack)")
        return 0
    if not args.args or args.args[0] not in packs:
        print("ERROR: unknown or missing pack id")
        return 1
    if args.action == "exercise":
        from .pack_exercise import exercise_pack
        result = exercise_pack(args.args[0])
        print(_json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["status"] == "PASS" else 1
    print(_json.dumps(pack_dry_run(args.args[0]), indent=2, ensure_ascii=False))
    return 0


def cmd_profile(args):
    import json as _json
    from .profiles import classify_profile
    try:
        result = classify_profile(args.task, requested=args.requested)
    except ValueError as exc:
        print("ERROR:", exc)
        return 1
    print(_json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def _provider_listing(state_dir=None, allow_paid=False):
    from .execution.provider import load_execution_config, list_providers, ExecutionConfigError
    try:
        return list_providers(load_execution_config(), state_dir=state_dir, allow_paid_model_usage=allow_paid)
    except (ExecutionConfigError, OSError, ValueError) as exc:
        return [{"error": f"execution config invalid: {exc}"}]


UNTRUSTED_WARNING = ('Running untrusted code (--accept-untrusted-code) is arbitrary code execution as you. It can read your files and credentials, use the network, and stay on the machine. No isolation backend is installed here. Its results are self-reported and never verified.')
VERIFIED_MEANING = ("EXECUTED_VERIFIED means the plan's policy-approved commands ran on the tree you trusted plus any in-tree patches that plan applied, and reported success. It is your attestation, not proof against tampering. It is void if any code you did not trust (another repository, changes written by an agent, a newly installed dependency) has run as your user since you created the trust record. That code can forge trust records, evidence, and this tool itself.")


def cmd_run(args):
    """Validate a structured plan file. Without ``--execute`` this is a DRY RUN that reports
    PLAN_ONLY (validation + provider status; nothing executed or verified). With ``--execute``
    the plan runs for real through the selected execution provider in an isolated sandbox
    of ``--repo``, producing evidence only from real recorded actions."""
    import json as _json
    from pathlib import Path as _Path
    from .plan_lifecycle import run_plan, PlanStore
    try:
        plan = _json.loads(_Path(args.plan).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("ERROR: cannot read plan:", exc)
        return 1
    if getattr(args, "task", None):
        # Production binding (P1-D1-05): the plan's context_budget / capability availability / source verification are DERIVED
        # from the real routing/conductor plan for this task; an over-budget or unverified plan is then INVALID (never started).
        from .core import ManifestError
        from .plan_lifecycle import bind_routing_policy
        try:
            _, manifest_data = load_manifest()
            plan = bind_routing_policy(plan, args.task, manifest_data)
        except (ManifestError, FileNotFoundError, ValueError) as exc:
            print("ERROR: cannot derive plan policy from the routing plan:", exc)
            return 1
    allow_paid = bool(getattr(args, "allow_paid_model_usage", False))
    state_arg = getattr(args, "state_dir", None)
    if not getattr(args, "execute", False):
        result = run_plan(plan)
        out = {k: v for k, v in result.items() if k != "plan"}
        out["mode"] = "dry-run"
        out["providers"] = _provider_listing(state_arg, allow_paid)
        print(_json.dumps(out, indent=2, ensure_ascii=False))
        return 0 if result["status"] == "PLAN_ONLY" else 1

    from .execution.provider import load_execution_config, build_provider, ExecutionConfigError
    from .execution.runner import execute_plan, CancelToken, EXECUTED_VERIFIED, REVIEW_NEEDED
    from .tool_runtime import default_state_dir
    from .plan_lifecycle import PlanError, validate_plan
    import re as _re
    errs = validate_plan(plan)
    if errs:
        print(_json.dumps({"status": "INVALID", "errors": errs}, indent=2, ensure_ascii=False))
        return 1
    repo = getattr(args, "repo", None)
    if not repo:
        print("ERROR: --execute requires --repo PATH (the repository to run in an isolated sandbox)")
        return 1
    isolation = None
    try:
        cfg = load_execution_config()
        provider = build_provider(getattr(args, "provider", None) or "local_command", cfg,
                                  state_dir=state_arg, allow_paid_model_usage=allow_paid)
        if getattr(args, "isolation", None):  # explicit only; an unavailable backend fails closed in execute_plan (nothing runs)
            from .execution.isolation import build_isolation
            isolation = build_isolation(args.isolation, cfg)
    except (ExecutionConfigError, OSError, ValueError) as exc:
        print("ERROR:", exc)
        return 1
    state_dir = _Path(state_arg) if state_arg else _Path(default_state_dir(repo))
    safe_id = _re.sub(r"[^A-Za-z0-9_.-]", "_", str(plan.get("id")))[:60]
    store = PlanStore(state_dir / "runs" / safe_id / "plan.json", strict_approvals=True, sign=True)
    cancel = CancelToken(state_dir / "runs" / safe_id / "CANCEL")
    try:
        accept = bool(getattr(args, "accept_untrusted_code", False))
        if accept:
            print("WARNING: " + UNTRUSTED_WARNING, file=sys.stderr)
        result = execute_plan(plan, provider, store, authority=None, cancel_token=cancel, repo=repo, state_dir=state_dir,
                              config=cfg, accept_untrusted_code=accept, isolation=isolation)
    except (PlanError, OSError, ValueError) as exc:
        print("ERROR:", exc)
        return 1
    out = {k: v for k, v in result.items() if k != "plan"}
    out["state_dir"] = str(state_dir)
    if result.get("ran"):  # P1-L-02: local runs reach Mission Control without the operator-run ingest-run (best-effort, verified)
        from .mission_control.auto_emit import emit_local_run
        out["mission_control"] = emit_local_run(repo, state_dir, plan.get("id"))
    print(_json.dumps(out, indent=2, ensure_ascii=False, default=str))
    # EXECUTED_UNISOLATED (3): ran, but the results are self-reported by the target's own code: NOT verified.
    return {EXECUTED_VERIFIED: 0, REVIEW_NEEDED: 2, "EXECUTED_UNISOLATED": 3, "EXECUTED_ISOLATED_SELF_REPORTED": 3}.get(result["status"], 1)


def cmd_mcp_introspect(args):
    """`shabi mcp-introspect --allow-host-execution -- <server argv...>`: read-only MCP handshake + tools/list fingerprint (never tools/call).
    Launching the server runs its code on the host, so it needs the explicit flag. Exit 0 for OK/MATCH only."""
    import json as _json
    from .mcp_introspect import MATCH, OK, introspect_stdio
    argv = [a for a in (args.server or []) if a != "--"]
    res = introspect_stdio(argv, cwd=args.cwd, allow_host_execution=bool(args.allow_host_execution), timeout=args.timeout,
                           expected_fingerprint=args.expect_hash)
    print(_json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res["status"] in (OK, MATCH) else 1


def cmd_isolation(args):
    """`shabi isolation status|validate`: runtime capability discovery and live validation of a container isolation backend.
    Exit 0 only when the backend is CONNECTED (status) / the self-run validation passed (validate); a validation is never independent."""
    import json as _json
    from .execution.isolation import build_isolation, validate_live
    from .execution.provider import load_execution_config, ExecutionConfigError
    try:
        cfg = load_execution_config()
        names = [args.backend] if args.backend else sorted(cfg.get("isolation") or {})
        backends = [build_isolation(n, cfg) for n in names]
    except (ExecutionConfigError, OSError, ValueError) as exc:
        print("ERROR:", exc)
        return 1
    if args.action == "status":
        rows = [b.discover() for b in backends]
        print(_json.dumps(rows, indent=2, ensure_ascii=False))
        return 0 if any(r["status"] == "CONNECTED" for r in rows) else 1
    if not args.backend:
        print("ERROR: validate requires --backend NAME (explicit)")
        return 1
    rec = validate_live(backends[0])
    print(_json.dumps(rec, indent=2, ensure_ascii=False))
    return 0 if rec["result"] == "SELF_RUN_PASS" else 1


def cmd_approval_run(args):
    """`shabi approval-run`: sign the reviewer-run record a production approval requires, for a payload printed by an
    ``approval-payload`` / ``approval-request`` command. Same-OS-user platform key: tamper evidence, not separation of duty."""
    import json as _json
    from pathlib import Path as _Path
    from .plan_lifecycle import PlanError, plan_approval_run_record
    try:
        payload = _json.loads(_Path(args.payload_file).read_text(encoding="utf-8"))
        rec = plan_approval_run_record(payload["plan_id"], payload["task"], args.reviewer, payload.get("evidence"), args.run_id)
    except (OSError, ValueError, KeyError, TypeError, PlanError) as exc:
        print("REFUSED:", exc)
        return 1
    print(_json.dumps(rec, indent=2, ensure_ascii=False))
    return 0


def cmd_trust(args):
    """Operator trust management (`shabi trust ...`). A trust record is an attestation by you, not proof."""
    import json as _json
    from .execution import trust as _trust
    try:
        if args.action == "list":
            print(_json.dumps(_trust.list_records(), indent=2))
            return 0
        if not args.repo:
            print("ERROR: repo path required")
            return 1
        if args.action == "add":
            rec = _trust.add(args.repo, ttl_days=args.ttl_days)
            print("NOTE: " + VERIFIED_MEANING, file=sys.stderr)
            print(_json.dumps({k: rec[k] for k in ("repo_id", "tree", "top", "expires")}, indent=2))
        elif args.action == "remove":
            print("removed" if _trust.remove(args.repo) else "no record")
        elif args.action == "check":
            ok, why = _trust.is_trusted(args.repo)
            print(("TRUSTED: " if ok else "NOT TRUSTED: ") + why)
            return 0 if ok else 1
        elif args.action == "classify":
            if not args.level:
                print("ERROR: classification level required")
                return 1
            _trust.set_classification(args.repo, args.level)
            print(f"classification floor set to {args.level.upper()}")
    except _trust.TrustError as exc:
        print("ERROR:", exc)
        return 1
    return 0


def cmd_providers(args):
    import json as _json
    rows = _provider_listing(getattr(args, "state_dir", None), bool(getattr(args, "allow_paid_model_usage", False)))
    if getattr(args, "json", False):
        print(_json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    for r in rows:
        if "error" in r:
            print("ERROR:", r["error"])
            return 1
        print(f"{r['name']:<14} {r['kind']:<24} {r['status']:<14} {r['reason']}")
    return 0


def cmd_init(args):
    """Preview (default) or apply a conservative schemaVersion 3 project manifest. Never prompts, so it is
    safe in CI and pipes: ``--yes`` (alias of ``--apply``) is the explicit non-interactive consent."""
    import json as _json
    from pathlib import Path as _Path
    from .initdetect import plan_init, apply_init, InitError
    from .onboarding import guided_walkthrough
    root = _Path(args.path).resolve()
    apply = bool(getattr(args, "apply", False) or getattr(args, "yes", False))
    packs_arg = getattr(args, "packs", None)
    packs = [p for p in (packs_arg or "").split(",") if p.strip()] if isinstance(packs_arg, str) else (packs_arg or [])
    as_json = bool(getattr(args, "json", False))
    try:
        preview = plan_init(root, args.profile, packs=packs, classification=getattr(args, "classification", None))
        applied = None
        if preview["status"] != "refused" and apply:
            applied = apply_init(root, preview)
        if as_json:
            out = {k: preview.get(k) for k in ("status", "reason", "profile", "actions", "existing", "uncertainty", "yaml")}
            out["applied"] = applied
            out["dry_run"] = not apply
            print(_json.dumps(out, indent=2, ensure_ascii=False))
            return 1 if preview["status"] == "refused" else 0
        if getattr(args, "guided", False):
            print(guided_walkthrough(preview))
            if apply and applied:
                print("\nDone:", applied)
            return 1 if preview["status"] == "refused" and not (preview.get("existing") or {}).get("valid") else 0
        print(f"init status: {preview['status']}")
        for action in preview.get("actions", []):
            print("  -", action)
        if preview["status"] == "refused":
            print("reason:", preview.get("reason"))
            existing = preview.get("existing") or {}
            if existing.get("next_step"):
                print("next step:", existing["next_step"])
            if preview.get("diff"):
                print(preview["diff"])
            return 1
        if not apply:
            print(preview.get("yaml", ""))
            print("Dry run: re-run with --apply (or --yes) to write .shabi/project.yaml (never overwrites).")
            return 0
        print("result:", applied)
        return 0
    except InitError as exc:
        print("ERROR:", exc)
        return 1


def cmd_quickstart(args):
    """Dry-run rehearsal: init preview + doctor + a PLAN_ONLY sample, then plain next steps."""
    import json as _json
    from pathlib import Path as _Path
    from .onboarding import quickstart, sample_plan
    root = _Path(args.path).resolve()
    packs_arg = getattr(args, "packs", None)
    packs = [p for p in (packs_arg or "").split(",") if p.strip()] if isinstance(packs_arg, str) else []
    result = quickstart(root, args.profile, packs=packs)
    plan_out = getattr(args, "write_plan", None)
    if plan_out and result.get("status") != "FAILED":
        target = _Path(plan_out)
        if target.exists():
            print("ERROR: refusing to overwrite", target)
            return 1
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_json.dumps(sample_plan(root), indent=2, ensure_ascii=False), encoding="utf-8")
        result["plan_file"] = str(target)
    if getattr(args, "json", False):
        print(_json.dumps(result, indent=2, ensure_ascii=False, default=str))
    else:
        header("Shabi quickstart (dry run: nothing is written to your project)")
        for name, step in result["steps"].items():
            print(f"  {name:<10} {step.get('status') or step.get('overall')}")
        print(result.get("honesty", ""))
        print("\nNext steps:")
        [print("  ", n) for n in result.get("next_steps", [])]
        if result.get("plan_file"):
            print("Sample plan written to:", result["plan_file"])
    return 0 if result["status"] == "OK" else 1


def cmd_benchmark(args):
    import json as _json
    from .benchmark import run_benchmark
    result = run_benchmark()
    if args.json:
        print(_json.dumps(result, indent=2, ensure_ascii=False, default=str))
    else:
        print("label:", result.get("label", "offline-fixture"), "(NOT live certification)")
        for key in ("counts", "denominators", "coverage", "live_ab", "baseline_sha", "mandatory_regression_pass"):
            print(f"{key}: {result.get(key)}")
    return 0 if result.get("mandatory_regression_pass") else 1


def cmd_readiness(args):
    import json as _json
    from .readiness import public_readiness_report, render_markdown
    report = public_readiness_report()
    print(_json.dumps(report, indent=2, ensure_ascii=False, default=str) if args.json else render_markdown(report))
    return 0


def cmd_native_verify(args):
    """Safe config-surface probes of installed harnesses (no model call, no live session). Read-only unless --write."""
    import json as _json
    from . import native_verify as nv
    cfg = nv.load_config()
    wanted = list(args.harness) or ["claude", "codex"]
    unknown = [h for h in wanted if h not in (cfg.get("harnesses") or {})]
    if unknown:
        print("ERROR: unknown harness:", ", ".join(unknown), "- configured:", ", ".join(sorted(cfg["harnesses"])))
        return 1
    from . import native_live as nlive
    if getattr(args, "live_run", None):
        if len(wanted) != 1:
            print("ERROR: --live-run needs exactly one harness")
            return 1
        try:
            rec = nlive.run_live(wanted[0], args.live_run, native_cfg=cfg, allow_paid_model_usage=bool(getattr(args, "allow_paid_model_usage", False)),
                                 executor_id=args.executor or "")
        except nlive.LiveRunRefused as exc:
            print("REFUSED:", exc)
            return 1
        res = nlive.harness_live_level(None, wanted[0])
        print(_json.dumps({"recorded": rec["execution_id"], "result": rec["result"], "level": res["level"], "reasons": res["reasons"],
                           "note": "recorded only: never VERIFIED without an independent reviewer signature (config/native-reviewers.yaml)"}, indent=2))
        return 0 if rec["result"] == "PASS" else 1
    if getattr(args, "check_live", False):
        out = {h: nlive.harness_live_level(None, h) for h in wanted}
        print(_json.dumps(out, indent=2, ensure_ascii=False, default=str))
        return 0 if all(v["level"] == nlive.VERIFIED for v in out.values()) else 1
    results = [nv.verify_harness(h, config=cfg) for h in wanted]
    written = []
    if args.write:
        for r in results:
            ev = nv.evidence_from_result(r)
            if ev is not None:
                written.append(str(nv.write_evidence(ev)))
        written.append(str(nv.write_host_probe(nv.host_probe())))
    if args.json:
        print(_json.dumps({"results": results, "written": written}, indent=2, ensure_ascii=False))
    else:
        for r in results:
            print(f"{r['harness']:<10} {r['status']:<24} version={r.get('tested_version')}")
            for c in r["checks"]:
                print(f"    {c['result']:<5} {c['id']}: {c['detail'][:90]}")
            if r.get("reason"):
                print("    note:", r["reason"])
        print("live session: NOT_EXECUTED (needs operator opt-in and paid usage); evidence is config-surface only")
        for w in written:
            print("wrote:", w)
    return 0 if all(r["status"] in ("CONFIG_SURFACE_VERIFIED", "NOT_INSTALLED", "INSTALLED_NOT_PROBED") for r in results) else 1


def cmd_harness_matrix(args):
    import json as _json
    from .readiness import harness_matrix, render_matrix_markdown, render_support_doc
    matrix = harness_matrix()
    if getattr(args, "doc", False):
        print(render_support_doc(matrix))
        return 0
    print(_json.dumps(matrix, indent=2, ensure_ascii=False, default=str) if args.json else render_matrix_markdown(matrix))
    return 0


def cmd_skill(args):
    """Static, offline skill inspection. Never executes, installs or enables anything."""
    import json as _json
    from .skillhub import inspect_skill, inspect_plugin, import_skill_dry_run, catalog_search
    if args.action == "search":
        print(_json.dumps(catalog_search(args.target), indent=2, ensure_ascii=False))
        return 0
    if args.action == "inspect":
        report = inspect_skill(args.target)
    elif args.action == "inspect-plugin":
        report = inspect_plugin(args.target)
    else:
        report = import_skill_dry_run(args.target)
    print(_json.dumps(report, indent=2, ensure_ascii=False, default=str))
    return 0 if report.get("disposition", "ACCEPT_FOR_REVIEW") == "ACCEPT_FOR_REVIEW" and report.get("ok", True) else 1


def _load_json_arg(path):
    import json as _json
    from pathlib import Path as _Path
    return _json.loads(_Path(path).read_text(encoding="utf-8"))


def cmd_tdd_check(args):
    """Validate a TDD evidence file ({records, exceptions}); validates evidence, never runs tests."""
    import json as _json
    from .tdd_evidence import validate_cycle
    data = _load_json_arg(args.file)
    result = validate_cycle(data.get("records") or [], exceptions=data.get("exceptions"))
    print(_json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0 if result["status"] in ("VALID", "EXCEPTION_APPROVED") else 1


def cmd_review_check(args):
    """Validate a review chain file; no agent can approve its own implementation."""
    import json as _json
    from .review_roles import validate_review_chain
    data = _load_json_arg(args.file)
    result = validate_review_chain(data, profile=args.profile)
    print(_json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0 if result["status"] == "APPROVED" else 1


def cmd_backlog(args):
    """Conductor completion engine: validate, summarise, or select the next executable requirement."""
    import json as _json
    from . import backlog as _bk
    if args.action == "report":
        from .backlog_report import run as _report
        return _report(args)
    if args.action in ("journal", "decision"):
        if getattr(args, "verify", False):
            problems = _bk.verify_journal(_bk.journal_path(args.action))
            [print("  -", pr) for pr in problems]
            print("PASS" if not problems else "FAIL")
            return 0 if not problems else 1
        if not getattr(args, "text", None):
            print("ERROR: provide --text (or --verify)")
            return 1
        try:
            print(_json.dumps(_bk.append_journal(args.action, args.text, actor=args.actor), indent=2))
        except _bk.BacklogError as exc:
            print("ERROR:", exc)
            return 1
        return 0
    data = _bk.load_backlog()
    if args.action == "validate":
        errors = _bk.validate_backlog(data)
        [print("  -", e) for e in errors]
        print("PASS" if not errors else "FAIL")
        return 0 if not errors else 1
    if args.action == "summary":
        print(_json.dumps(_bk.summary(data), indent=2, ensure_ascii=False))
        return 0
    nxt = _bk.next_executable(data)
    if nxt is None:
        print("No executable requirement: all complete, blocked or waiting.")
        return 0
    print(_json.dumps({k: nxt.get(k) for k in ("id", "section", "title", "owner", "status", "next_action", "acceptance")},
                      indent=2, ensure_ascii=False))
    return 0


def cmd_intake(args):
    from .intake import build_intake_report, render_markdown
    bundle = load_bundle()
    if not args.all and not args.id:
        print("ERROR: provide a tool id or --all")
        return 1
    ids = sorted(bundle.tools) if args.all else [args.id]
    reports = []
    for tool_id in ids:
        try:
            reports.append(build_intake_report(_tool_def(bundle, tool_id), bundle=bundle))
        except KeyError as exc:
            print("ERROR:", exc)
            return 1
    if args.json:
        _print_json(reports)
    else:
        for rep in reports:
            print(render_markdown(rep))
    return 0


def cmd_migrate(args):
    from .migration import migrate_manifest, apply_migration, rollback_migration, MigrationError
    import yaml
    path, data = load_manifest()
    if getattr(args, "rollback", False):
        try:
            result = rollback_migration(path, force=bool(getattr(args, "force", False)))
        except MigrationError as exc:
            print("ERROR:", exc)
            return 1
        header("Project migration rolled back")
        print("Restored the original manifest byte-for-byte from:", result["restored_from"])
        print("A safety copy of the migrated file was kept at:", result["safety_copy"])
        return 0
    try:
        migrated, changes = migrate_manifest(data)
    except ValueError as exc:
        print("ERROR:", exc)
        return 1
    errors = validate_manifest(migrated)
    # A platform.version pin is a release concern, not a migration blocker: the pin is preserved as written.
    pin_notes = [e for e in errors if e.startswith("platform.version is pinned")]
    errors = [e for e in errors if e not in pin_notes]
    if errors:
        print("ERROR: migrated manifest invalid:")
        [print("  -", e) for e in errors]
        return 1
    if not changes:
        print("Already at the current schema; nothing to do.")
        return 0
    header("Project migration " + ("(applied)" if args.apply else "(dry run)"))
    [print("  -", c) for c in changes]
    [print("  note:", n, "(kept as written; update it when you upgrade)") for n in pin_notes]
    if args.apply:
        try:
            result = apply_migration(path, yaml.safe_dump(migrated, sort_keys=False, allow_unicode=True), changes)
        except (MigrationError, OSError) as exc:
            print("ERROR:", exc)
            return 1
        print("Backup:", result["backup"])
        print("Undo with: shabi migrate --rollback")
        print("Note: YAML comments/formatting are not preserved in the migrated file; the backup keeps them.")
    else:
        print("Dry run: nothing was written. Re-run with --apply to migrate (a byte-exact backup is made first).")
    return 0


def cmd_hooks_list(_):
    bundle = load_bundle()
    header("Lifecycle Hook Rules")
    for rule in bundle.lifecycle_hooks.get("rules") or []:
        print(f"  {rule['id']:<45} {rule['event']:<22} {rule['action']}")
    return 0


def cmd_hook_check(args):
    from .hooks import evaluate, BLOCKING_ACTIONS
    bundle = load_bundle()
    context = json.loads(args.context)
    if not isinstance(context, dict):
        raise ValueError("--context must be a JSON object")
    result = evaluate(args.event, context, bundle.lifecycle_hooks)
    _print_json(result)
    return 1 if result["action"] in BLOCKING_ACTIONS else 0


def cmd_hooks_install(args):
    import stat
    source = platform_root() / "scripts" / "git-hooks" / "pre-commit"
    target_repo = Path(args.repo).resolve()
    git_dir = target_repo / ".git"
    if not git_dir.is_dir():
        raise ValueError(f"{target_repo} is not a git repository (no .git directory)")
    dest = git_dir / "hooks" / "pre-commit"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    dest.chmod(dest.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    print(f"Installed the before_commit lifecycle hook into {dest}")
    print("This is a client-side git hook: it can be bypassed with --no-verify and is")
    print("not a substitute for server-side branch protection.")
    return 0


def _runtime_service(args):
    from .runtime import RuntimeStateService
    return RuntimeStateService(Path(args.state_root), Path(args.repo))


def cmd_checkpoint(args):
    context = json.loads(args.context)
    if not isinstance(context, dict):
        raise ValueError("--context must be a JSON object")
    _print_json(_runtime_service(args).create_checkpoint(args.session, context, label=args.label))
    return 0


def cmd_resume(args):
    from .runtime import StaleCheckpointError
    from .runtime.service import inspect_git
    service = _runtime_service(args)
    try:
        result = service.resume(args.checkpoint_id, allow_stale=args.allow_stale, max_age_seconds=args.max_age)
    except StaleCheckpointError as exc:
        checkpoint = service.get_checkpoint(args.checkpoint_id)
        current = inspect_git(Path(args.repo))
        _print_json({"status": "BLOCKED", "checkpoint": checkpoint, "staleReasons": exc.reasons,
                     "changedFiles": sorted(set(checkpoint.get("git", {}).get("changed_files", [])) ^ set(current.get("changed_files", []))),
                     "staleTests": checkpoint.get("context", {}).get("testEvidence", []),
                     "recommendedNextAction": "Re-run affected verification before continuing"})
        return 1
    _print_json({
        "status": "WARNING" if result.stale else "READY",
        "checkpoint": result.checkpoint,
        "stale": result.stale,
        "staleReasons": list(result.stale_reasons),
        "currentGit": result.current_git,
        "whereWorkStopped": result.checkpoint.get("context", {}).get("currentWork", ""),
        "changedFiles": sorted(set(result.checkpoint.get("git", {}).get("changed_files", [])) ^ set(result.current_git.get("changed_files", []))),
        "staleTests": result.checkpoint.get("context", {}).get("testEvidence", []) if result.stale else [],
        "recommendedNextAction": (
            "Re-run affected verification before continuing" if result.stale
            else result.checkpoint.get("context", {}).get("nextRecommendedAction", "Continue from checkpoint")
        ),
    })
    return 0


def cmd_context(args):
    _print_json(_runtime_service(args).context(args.checkpoint_id))
    return 0


def cmd_history(args):
    _print_json(_runtime_service(args).history(session_id=args.session, event_type=args.event_type))
    return 0


def _learning_service(args):
    from .learning import LearningService
    runtime = _runtime_service(args)
    return LearningService(Path(args.state_root), runtime.namespace)


def cmd_learn(args):
    _print_json(_learning_service(args).learn(
        args.statement, source=args.source, trust=args.trust,
        evidence=args.evidence, source_session=args.source_session,
    ))
    return 0


def cmd_instincts(args):
    _print_json(_learning_service(args).list_records("instincts"))
    return 0


def cmd_evolve(args):
    service = _learning_service(args)
    if not args.instinct_id:
        _print_json(service.evolve(minimum_independent_sources=args.minimum_sources))
        return 0
    content = json.loads(args.content)
    if not isinstance(content, dict):
        raise ValueError("--content must be a JSON object")
    _print_json(service.candidate(
        args.instinct_id, args.capability_type, content,
        scope=args.scope, projects=args.project_evidence,
    ))
    return 0


def cmd_promote(args):
    gates = json.loads(Path(args.gates_file).read_text(encoding="utf-8")) if args.gates_file else {}
    reviews = json.loads(Path(args.reviews_file).read_text(encoding="utf-8")) if args.reviews_file else {}
    if not isinstance(gates, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in gates.items()):
        raise ValueError("gates file must contain an object of gate-name to status strings")
    if not isinstance(reviews, dict) or not all(isinstance(key, str) and isinstance(value, dict) for key, value in reviews.items()):
        raise ValueError("reviews file must contain an object of named review records")
    result = _learning_service(args).promote(
        args.candidate_id, expected_hash=args.expected_hash, gates=gates, reviews=reviews,
        authority_signature=args.authority_signature,
    )
    _print_json(result)
    return 0 if result["status"] == "STAGED" else 1


def cmd_prune(args):
    _print_json(_learning_service(args).prune(apply=args.archive))
    return 0


def cmd_eval(args):
    from .evals import load_baselines, load_definitions, run_definition, execute_definition, compare_baseline
    definitions = load_definitions()
    if args.list:
        _print_json([{"id": d["id"], "version": d["version"], "type": d["evaluationType"], "target": d.get("target"), "title": d["title"]} for d in definitions])
        return 0
    definition = next((d for d in definitions if d["id"] == args.definition), None)
    if definition is None:
        raise ValueError(f"Unknown eval definition '{args.definition}'")
    execute = bool(getattr(args, "execute", False))
    if execute:
        run = execute_definition(definition, attempts=args.attempts, k=args.k)
    elif args.smoke:
        def expected_output(case):
            grader = definition["grader"]
            if grader["type"] != "json_field":
                return case["expected"]
            value = case["expected"]
            for segment in reversed(grader["field"].split(".")):
                value = {segment: value}
            return json.dumps(value)
        outputs = {case["id"]: [expected_output(case) for _ in range(args.attempts)] for case in definition["cases"]}
    elif args.outputs:
        outputs = json.loads(Path(args.outputs).read_text(encoding="utf-8"))
        if not isinstance(outputs, dict):
            raise ValueError("--outputs file must contain a JSON object mapping case id to repeated outputs")
    else:
        outputs = {}
    if not execute:
        run = run_definition(definition, outputs, k=args.k)
    baseline = next((b for b in load_baselines() if b["definitionId"] == definition["id"] and b["definitionVersion"] == definition["version"]), None)
    try:
        comparison = compare_baseline(run, baseline) if baseline else {"status": "NOT_VERIFIED", "reason": "no-compatible-baseline"}
    except ValueError as exc:
        comparison = {"status": "NOT_VERIFIED", "reason": str(exc)}
    result = {"run": run, "baseline": comparison}
    _print_json(result)
    return 0 if run["status"] == "PASSED" else 1


def _load_project_for_command(manifest_path):
    if manifest_path:
        path = Path(manifest_path).resolve()
        return path, load_yaml(path)
    return load_manifest()


def cmd_verify(args):
    from .verification import verify_project
    _, project = _load_project_for_command(args.manifest)
    result = verify_project(project, Path(args.repo), timeout=args.timeout)
    _print_json(result)
    return 0 if result["status"] == "PASS" else 1


def cmd_security_scan(args):
    """Exit codes: 0 complete scan, no findings; 1 findings; 2 incomplete scan (files could not be scanned); 3 scanner error or invalid configuration."""
    import re
    import yaml
    from .security_scan import EXIT_ERROR, exit_code, scan_path
    try:
        result = scan_path(Path(args.path))
    except Exception as exc:  # noqa: BLE001 - ANY scanner failure is exit 3, never a traceback that automation would read as "findings" (exit 1)
        print(f"security-scan: scanner error or invalid configuration: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    _print_json(result)
    code = exit_code(result)
    if code == 1:
        print(f"security-scan: FINDINGS ({result['findingCount']}); exit 1", file=sys.stderr)
    elif code == 2:
        print(f"security-scan: INCOMPLETE scan, {len(result['skipped'])} file(s) not scanned ({', '.join(result['incompleteReasons'])}); "
              "0 findings is NOT a pass; exit 2", file=sys.stderr)
    return code


def cmd_adapters(args):
    from .adapters import adapter_capabilities
    names = ["claude", "codex", "gemini", "generic"]
    _print_json([adapter_capabilities(name) for name in names] if not args.adapter else adapter_capabilities(args.adapter))
    return 0


def cmd_sync(args):
    from .adapters import rollback_adapter, sync_adapter
    result = rollback_adapter(Path(args.target)) if args.rollback else sync_adapter(args.adapter, Path(args.target), apply=args.apply)
    _print_json(result)
    return 0


def _add_runtime_location(parser):
    parser.add_argument('--state-root', default=str(Path.home() / '.shabi' / 'state'))
    parser.add_argument('--repo', default='.')


def build_parser():
    p = argparse.ArgumentParser(prog='shabi', description='Shabi Agent Platform CLI')
    sub = p.add_subparsers(dest='command', required=True)

    simple = [
        ('project', 'Show current project adapter', cmd_project),
        ('capabilities', 'Show enabled capabilities/tools', cmd_capabilities),
        ('validate', 'Validate current .shabi/project.yaml', cmd_validate),
        ('agents', 'List registered agents', cmd_agents),
        ('skills', 'List registered skills', cmd_skills),
        ('tools', 'List registered tools', cmd_tools),
        ('workflows', 'List registered workflows', cmd_workflows),
        ('graph', 'Show the capability graph', cmd_graph),
        ('audit', 'Validate registries and report capability graph health', cmd_audit),
    ]
    for name, helptext, func in simple:
        x = sub.add_parser(name, help=helptext)
        x.set_defaults(func=func)

    x = sub.add_parser('doctor', help='Check platform, project, tool-governance, execution and harness readiness')
    x.add_argument('--json', action='store_true', help='Machine-readable report (schema shabi-doctor/1)')
    x.add_argument('--strict', action='store_true', help='Exit 1 on warnings as well as failures')
    x.add_argument('--no-probe', dest='no_probe', action='store_true', help='Skip harness --version probes')
    x.set_defaults(func=cmd_doctor)

    x = sub.add_parser('tools-status', help='Show verified runtime status for every registered tool')
    x.set_defaults(func=cmd_tools_status)

    x = sub.add_parser('tool', help='Inspect one tool through the verified tool runtime')
    tool_sub = x.add_subparsers(dest='tool_command', required=True)

    y = tool_sub.add_parser('inspect', help='Full JSON tool-runtime report')
    y.add_argument('id')
    y.set_defaults(func=cmd_tool_inspect)

    y = tool_sub.add_parser('doctor', help='Human-readable tool-runtime checklist')
    y.add_argument('id')
    y.set_defaults(func=cmd_tool_doctor)

    y = tool_sub.add_parser('smoke', help="Run the tool's smoke/health command")
    y.add_argument('id')
    y.set_defaults(func=cmd_tool_smoke)

    y = tool_sub.add_parser('verify', help='Run declared probes through the execution gate and record the result outside the repo')
    y.add_argument('id')
    y.set_defaults(func=cmd_tool_verify)

    y = tool_sub.add_parser('evidence', help='Show declared evidence support for the tool')
    y.add_argument('id')
    y.set_defaults(func=cmd_tool_evidence)

    x = sub.add_parser('broker', help='Explain which governed tools are selected/deferred/denied for a task')
    x.add_argument('task')
    x.add_argument('--tool', action='append', help='Also evaluate this tool id')
    x.add_argument('--write', action='store_true', help='Evaluate as if write access were required')
    x.set_defaults(func=cmd_broker)

    x = sub.add_parser('packs', help='List/validate/select domain packs or show a truthful pack dry-run plan')
    x.add_argument('action', choices=['list', 'validate', 'select', 'dry-run', 'exercise'])
    x.add_argument('args', nargs='*', help='task tags (select) or pack id (dry-run, exercise)')
    x.set_defaults(func=cmd_packs)

    x = sub.add_parser('profile', help='Classify a task into FAST/STANDARD/DEEP/CRITICAL (never weakened by --requested)')
    x.add_argument('task')
    x.add_argument('--requested', help='Requested profile; a lower one than risk implies is rejected')
    x.set_defaults(func=cmd_profile)

    x = sub.add_parser('run', help='Run a structured plan file; PLAN_ONLY/NOT_CONNECTED without an execution provider')
    x.add_argument('plan', help='Path to a plan JSON file')
    x.add_argument('--task', help='Task description: derive the plan context budget, capability availability and source verification from the routing plan for it (over budget => INVALID)')
    x.add_argument('--execute', action='store_true', help='Really execute via the provider (default: dry run, PLAN_ONLY)')
    x.add_argument('--provider', help='Execution provider name from config/execution.yaml (default: local_command)')
    x.add_argument('--repo', help='Target repository (run in an isolated sandbox clone; never modified)')
    x.add_argument('--state-dir', dest='state_dir', help='Run-state directory (default: outside the repo tree)')
    x.add_argument('--allow-paid-model-usage', dest='allow_paid_model_usage', action='store_true',
                   help='Opt in to providers that run a real, quota-consuming model (default: off)')
    x.add_argument('--accept-untrusted-code', dest='accept_untrusted_code', action='store_true',
                   help='Allow running a repository you have not trusted, or an agent provider. ' + UNTRUSTED_WARNING)
    x.add_argument('--isolation', help='Run commands inside this isolation backend from config/execution.yaml (explicit; unavailable backend => nothing runs)')
    x.set_defaults(func=cmd_run)

    x = sub.add_parser('mcp-introspect', help='Read-only MCP stdio introspection: initialize + tools/list + fingerprint (never calls a tool; launches the server on the host, needs --allow-host-execution)')
    x.add_argument('server', nargs=argparse.REMAINDER, help='server command line, after --')
    x.add_argument('--allow-host-execution', dest='allow_host_execution', action='store_true', help='the server runs as you; only for a server you trust')
    x.add_argument('--expect-hash', dest='expect_hash', help='stored fingerprint to compare with (DRIFT when different)')
    x.add_argument('--timeout', type=float, default=30.0)
    x.add_argument('--cwd', default='.')
    x.set_defaults(func=cmd_mcp_introspect)

    x = sub.add_parser('isolation', help='Isolation backend capability discovery (status) and live self-validation (validate); validation is never independent')
    x.add_argument('action', choices=['status', 'validate'])
    x.add_argument('--backend', help='backend name from config/execution.yaml (required for validate)')
    x.set_defaults(func=cmd_isolation)

    x = sub.add_parser('approval-run', help='Sign the platform reviewer-run record that production approvals require (same-OS-user key: tamper evidence, not separation of duty)')
    x.add_argument('payload_file', help='JSON file with plan_id, task, evidence (the approval-payload output)')
    x.add_argument('--reviewer', required=True)
    x.add_argument('--run-id', dest='run_id', required=True, help='identifier of the review run that produced the verdict')
    x.set_defaults(func=cmd_approval_run)

    x = sub.add_parser('trust', help='Operator command: attest a repository state / set its classification floor')
    x.add_argument('action', choices=['add', 'remove', 'list', 'check', 'classify'])
    x.add_argument('repo', nargs='?')
    x.add_argument('level', nargs='?', help='classification for `classify`')
    x.add_argument('--ttl-days', dest='ttl_days', type=float, default=30.0, help='finite, > 0 and <= trust.max_ttl_days (90)')
    x.set_defaults(func=cmd_trust)

    x = sub.add_parser('providers', help='List execution providers and their honest status')
    x.add_argument('--json', action='store_true')
    x.add_argument('--state-dir', dest='state_dir')
    x.add_argument('--allow-paid-model-usage', dest='allow_paid_model_usage', action='store_true')
    x.set_defaults(func=cmd_providers)

    x = sub.add_parser('init', help='Preview or apply a conservative .shabi/project.yaml (never overwrites)')
    x.add_argument('path', nargs='?', default='.')
    x.add_argument('--profile', choices=['corporate', 'private'], default='corporate', help='risk/privacy profile')
    x.add_argument('--classification', help='data classification (may keep or tighten the platform default, never loosen it)')
    x.add_argument('--packs', help='comma-separated domain packs to record (validated; see `shabi packs`)')
    x.add_argument('--apply', action='store_true', help='write the previewed manifest (never overwrites)')
    x.add_argument('--yes', action='store_true', help='non-interactive consent; same as --apply (init never prompts)')
    x.add_argument('--guided', action='store_true', help='plain-language walkthrough of what was found and what happens next')
    x.add_argument('--json', action='store_true', help='machine-readable preview/result')
    x.set_defaults(func=cmd_init)

    x = sub.add_parser('quickstart', help='Safe rehearsal: init preview + doctor + PLAN_ONLY sample, then next steps (writes nothing)')
    x.add_argument('path', nargs='?', default='.')
    x.add_argument('--profile', choices=['corporate', 'private'], default='corporate')
    x.add_argument('--packs')
    x.add_argument('--write-plan', dest='write_plan', help='also save the sample plan JSON here (never overwrites)')
    x.add_argument('--json', action='store_true')
    x.set_defaults(func=cmd_quickstart)

    x = sub.add_parser('benchmark', help='Run the deterministic offline benchmark (not live certification)')
    x.add_argument('--json', action='store_true')
    x.set_defaults(func=cmd_benchmark)

    x = sub.add_parser('readiness', help='Read-only public-readiness audit (never publishes or changes visibility)')
    x.add_argument('--json', action='store_true')
    x.set_defaults(func=cmd_readiness)

    x = sub.add_parser('harness-matrix', help='Honest harness support matrix (native verification counted separately)')
    x.add_argument('--json', action='store_true')
    x.add_argument('--doc', action='store_true', help='print the docs/HARNESS_SUPPORT.md content')
    x.set_defaults(func=cmd_harness_matrix)

    x = sub.add_parser('native-verify', help='Safe config-surface probes of installed harnesses (no model call, no live session)')
    x.add_argument('harness', nargs='*', help='claude codex ... (default: claude codex)')
    x.add_argument('--write', action='store_true', help='record tests/native/<harness>/evidence.yaml and host-probe.yaml (only for checks that ran)')
    x.add_argument('--check-live', dest='check_live', action='store_true', help='verify existing live records (exit 0 only if every named harness is VERIFIED with independent authorization)')
    x.add_argument('--live-run', dest='live_run', metavar='SCENARIO', help='RECORD one authorized live scenario (consumes paid usage; needs --allow-paid-model-usage and --executor); never produces VERIFIED')
    x.add_argument('--executor', help='handle of the person running the live scenario (a reviewer with the same handle is rejected as self-review)')
    x.add_argument('--allow-paid-model-usage', dest='allow_paid_model_usage', action='store_true', help='explicit opt-in for a live run')
    x.add_argument('--json', action='store_true')
    x.set_defaults(func=cmd_native_verify)

    x = sub.add_parser('skill', help='Static offline skill inspection / dry-run import / catalog search (no install)')
    x.add_argument('action', choices=['inspect', 'inspect-plugin', 'import-dry-run', 'search'])
    x.add_argument('target', help='skill folder / plugin path, or search query')
    x.set_defaults(func=cmd_skill)

    x = sub.add_parser('tdd-check', help='Validate a Red-Green-Refactor evidence file (does not run tests)')
    x.add_argument('file')
    x.set_defaults(func=cmd_tdd_check)

    x = sub.add_parser('review-check', help='Validate a review chain file (distinct roles, no self-approval)')
    x.add_argument('file')
    x.add_argument('--profile', default='STANDARD')
    x.set_defaults(func=cmd_review_check)

    x = sub.add_parser('backlog', help='Requirement backlog: validate / summary / next executable item')
    x.add_argument('action', choices=['validate', 'summary', 'next', 'report', 'journal', 'decision'])
    x.add_argument('--text', default=None, help='with "journal"/"decision": the entry to append (append-only, hash-chained)')
    x.add_argument('--actor', default='operator')
    x.add_argument('--verify', action='store_true', help='with "journal"/"decision": verify the hash chain')
    x.add_argument('--markdown', action='store_true', help='with "report": print the generated traceability matrix (Markdown)')
    x.set_defaults(func=cmd_backlog)

    x = sub.add_parser('intake', help='Generate the standard external-tool intake report')
    x.add_argument('id', nargs='?')
    x.add_argument('--all', action='store_true')
    x.add_argument('--json', action='store_true')
    x.set_defaults(func=cmd_intake)

    x = sub.add_parser('migrate', help='Migrate .shabi/project.yaml to the current schema (dry run unless --apply)')
    x.add_argument('--apply', action='store_true')
    x.add_argument('--rollback', action='store_true', help='Restore the byte-exact manifest saved before the last migration')
    x.add_argument('--force', action='store_true', help='With --rollback: restore even if the manifest was edited after migrating')
    x.set_defaults(func=cmd_migrate)

    x = sub.add_parser('hooks', help='List configured lifecycle hook rules')
    x.set_defaults(func=cmd_hooks_list)

    x = sub.add_parser('hook', help='Evaluate one lifecycle event against configured hook rules')
    hook_sub = x.add_subparsers(dest='hook_command', required=True)
    y = hook_sub.add_parser('check', help='Return the deterministic ALLOW/DENY/... decision for an event')
    y.add_argument('event')
    y.add_argument('--context', default='{}', help='JSON object describing the event')
    y.set_defaults(func=cmd_hook_check)

    x = sub.add_parser('hooks-install', help='Install the before_commit lifecycle git hook into a repo')
    x.add_argument('--repo', default='.')
    x.set_defaults(func=cmd_hooks_install)

    x = sub.add_parser('plan', help='Build a capability-driven execution plan')
    x.add_argument('task')
    x.set_defaults(func=cmd_plan)

    x = sub.add_parser('inspect', help='Inspect a single agent/skill/tool/workflow')
    x.add_argument('kind', choices=['agent', 'skill', 'tool', 'workflow'])
    x.add_argument('id')
    x.set_defaults(func=cmd_inspect)

    x = sub.add_parser('commands', help='List canonical slash commands')
    x.add_argument('--category')
    x.add_argument('--json', action='store_true')
    x.set_defaults(func=cmd_commands)

    x = sub.add_parser('command-help', help='Show help for one slash command')
    x.add_argument('name')
    x.set_defaults(func=cmd_command_help)

    x = sub.add_parser('find-command', help='Discover commands for a natural-language intent')
    x.add_argument('query', nargs='+')
    x.add_argument('--limit', type=int, default=5)
    x.set_defaults(func=cmd_find_command)

    x = sub.add_parser('command', help='Resolve a slash invocation into a capability prompt')
    x.add_argument('invocation', nargs=argparse.REMAINDER)
    x.set_defaults(func=cmd_command)

    x = sub.add_parser('generate-commands', help='Regenerate command reference and adapter artifacts')
    x.set_defaults(func=cmd_generate_commands)

    x = sub.add_parser('checkpoint', help='Create a bounded project checkpoint')
    _add_runtime_location(x)
    x.add_argument('--session', required=True)
    x.add_argument('--label', default='')
    x.add_argument('--context', default='{}', help='JSON object; raw transcripts are not accepted')
    x.set_defaults(func=cmd_checkpoint)

    x = sub.add_parser('resume', help='Validate and resume a checkpoint')
    _add_runtime_location(x)
    x.add_argument('checkpoint_id')
    x.add_argument('--allow-stale', action='store_true')
    x.add_argument('--max-age', type=int)
    x.set_defaults(func=cmd_resume)

    x = sub.add_parser('context', help='Show the bounded context for a checkpoint')
    _add_runtime_location(x)
    x.add_argument('checkpoint_id')
    x.set_defaults(func=cmd_context)

    x = sub.add_parser('history', help='List project runtime events')
    _add_runtime_location(x)
    x.add_argument('--session')
    x.add_argument('--event-type')
    x.set_defaults(func=cmd_history)

    x = sub.add_parser('learn', help='Record a project-scoped inert observation')
    _add_runtime_location(x)
    x.add_argument('statement')
    x.add_argument('--source', required=True)
    x.add_argument('--source-session')
    x.add_argument('--trust', choices=['HIGH', 'MEDIUM', 'LOW'], default='LOW')
    x.add_argument('--evidence', action='append', default=[])
    x.set_defaults(func=cmd_learn)

    x = sub.add_parser('instincts', help='List project-scoped instincts')
    _add_runtime_location(x)
    x.set_defaults(func=cmd_instincts)

    x = sub.add_parser('evolve', help='Correlate observations or prepare an inert candidate')
    _add_runtime_location(x)
    x.add_argument('--minimum-sources', type=int, default=2)
    x.add_argument('--instinct-id')
    x.add_argument('--capability-type', choices=['skill', 'workflow', 'policy', 'routing-rule'], default='skill')
    x.add_argument('--content', default='{}')
    x.add_argument('--scope', choices=['project', 'global'], default='project')
    x.add_argument('--project-evidence', action='append',
                    help='namespace with a staged project receipt for --scope global; '
                         'must also be listed in learning/registry.yaml promotion.federated_projects')
    x.set_defaults(func=cmd_evolve)

    x = sub.add_parser('promote', help='Stage a hash-bound candidate after all governance gates')
    _add_runtime_location(x)
    x.add_argument('candidate_id')
    x.add_argument('--expected-hash', required=True)
    x.add_argument('--gates-file')
    x.add_argument('--reviews-file')
    x.add_argument('--authority-signature', help='HMAC receipt from the configured external governance authority')
    x.set_defaults(func=cmd_promote)

    x = sub.add_parser('prune', help='Report retention candidates; archive is explicit')
    _add_runtime_location(x)
    x.add_argument('--archive', action='store_true')
    x.set_defaults(func=cmd_prune)

    x = sub.add_parser('eval', help='Run deterministic capability evaluations')
    x.add_argument('--list', action='store_true')
    x.add_argument('--definition', default='exact-answer-smoke')
    x.add_argument('--outputs', help='JSON mapping of case id to repeated outputs')
    x.add_argument('--smoke', action='store_true')
    x.add_argument('--execute', action='store_true', help='execute the allow-listed native behavioral runner')
    x.add_argument('--attempts', type=int, default=3)
    x.add_argument('-k', type=int, default=1)
    x.set_defaults(func=cmd_eval)

    x = sub.add_parser('verify', help='Run trusted project-aware verification checks')
    x.add_argument('--manifest')
    x.add_argument('--repo', default='.')
    x.add_argument('--timeout', type=int, default=300)
    x.set_defaults(func=cmd_verify)

    x = sub.add_parser('security-scan', help='Run the deterministic read-only platform scanner (exit 0 clean, 1 findings, 2 incomplete scan, 3 error/invalid config)')
    x.add_argument('path', nargs='?', default='.')
    x.set_defaults(func=cmd_security_scan)

    x = sub.add_parser('adapters', help='Show harness capability support honestly')
    x.add_argument('adapter', nargs='?', choices=['claude', 'codex', 'gemini', 'generic'])
    x.set_defaults(func=cmd_adapters)

    x = sub.add_parser('sync', help='Plan, apply, or roll back managed harness artifacts')
    x.add_argument('adapter', choices=['claude', 'codex', 'gemini', 'generic'])
    x.add_argument('target')
    mode = x.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--rollback', action='store_true')
    x.set_defaults(func=cmd_sync)

    from .skillhub_cli import register as _register_hub
    _register_hub(sub)
    from .factory_cli import register as _register_factory
    _register_factory(sub)
    from .engineering_cli import register as _register_engineering
    _register_engineering(sub)
    from .mission_control_cli import register as _register_mc
    _register_mc(sub)
    from .radar_cli import register as _register_radar
    _register_radar(sub)
    from .artifacts_cli import register as _register_artifacts
    _register_artifacts(sub)
    from .observability_cli import register as _register_obs
    _register_obs(sub)
    from .sbom_cli import register as _register_sbom
    _register_sbom(sub)
    from .platform_ops_cli import register as _register_ops
    _register_ops(sub)
    from .release_gate_cli import register as _register_release_gate
    _register_release_gate(sub)
    from .branch_protection import register as _register_branch_protection
    _register_branch_protection(sub)
    return p


def main():
    from .onboarding import configure_stdio
    configure_stdio()
    args = build_parser().parse_args()
    try:
        raise SystemExit(args.func(args))
    except (FileNotFoundError, ValueError, KeyError, OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(2)


if __name__ == '__main__':
    main()
