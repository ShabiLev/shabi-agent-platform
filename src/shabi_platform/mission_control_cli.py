"""``shabi mission-control ...`` subcommands (registered from cli.py via ``register(subparsers)``)."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
from pathlib import Path

from .mission_control.config import McError, load_config
from .mission_control.store import MissionControlStore, project_id_for_repo, report_markdown


def _store(args) -> MissionControlStore:
    return MissionControlStore(getattr(args, "home", None), demo=bool(getattr(args, "demo", False)))


def write_secret_file(path: Path, text: str) -> Path:
    """Write a secret to a NEW owner-only file (0600 on POSIX, owner-only ACL on Windows); the secret is never printed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    if os.name == "nt":
        from .execution.keys import _restrict_windows
        _restrict_windows(path)
    else:
        os.chmod(path, 0o600)
    return path


def cmd_serve(args) -> int:
    from .mission_control.server import BindRefused, is_loopback, make_server
    store = _store(args)
    cfg = store.cfg["server"]
    port = int(args.port if args.port is not None else cfg["default_port"])
    host = args.host or cfg["bind_host"]
    token = secrets.token_urlsafe(32) if args.enable_ingest else None
    try:
        httpd = make_server(store, host, port, ingest_token=token, allow_remote=args.allow_remote, allowed_hosts=tuple(args.allowed_host or ()))
    except BindRefused as exc:
        print(f"ERROR: {exc}")
        return 2
    except OSError as exc:
        print(f"ERROR: cannot listen on {host}:{port}: {exc}. Choose another port with --port.")
        return 2
    actual = httpd.server_address[1]
    read_token = getattr(httpd, "read_token", None)
    if not is_loopback(host):
        print(f"WARNING: bound to non-loopback address {host}. Local project data is reachable from your network over PLAIN HTTP "
              "(no TLS): the read token and all data cross the network in clear text. Use an SSH tunnel or a TLS proxy.")
        if read_token:
            rp = write_secret_file(store.home / "read-token", read_token)
            print(f"Read token written to {rp} (owner-only). Every /api/ GET needs it in the X-MC-Read-Token header; the dashboard page itself cannot send it.")
    print(f"Mission Control listening on http://{httpd.server_address[0]}:{actual}/  (read-only{'; ingestion ENABLED' if token else ''})")
    if args.demo:
        print("DEMO MODE: fixture data is shown and clearly labelled DEMO; it is not read from any project.")
    ids = store.project_ids()
    if not ids and not args.demo:
        print("No projects or events recorded yet. Use 'shabi mission-control register' and/or 'shabi mission-control ingest'.")
    if token:
        tp = write_secret_file(store.home / "ingest-token", token)
        print(f"Ingest token (this session only, send as X-MC-Token) written to {tp} (owner-only); it is never printed.")
    print(f"Mission Control home: {store.home}")
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("stopping")
    finally:
        httpd.server_close()
    return 0


def _read_events(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    stripped = text.strip()
    if not stripped:
        return []
    if stripped[0] == "[" or (stripped[0] == "{" and "\n" not in stripped):
        doc = json.loads(stripped)
        if isinstance(doc, dict) and isinstance(doc.get("events"), list):
            return doc["events"]
        return doc if isinstance(doc, list) else [doc]
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                raise McError(f"line {n}: not valid JSON") from None
    return out


def cmd_ingest(args) -> int:
    store = _store(args)
    events = _read_events(Path(args.file))
    for e in events:
        if isinstance(e, dict) and "project_id" not in e and args.project:
            e["project_id"] = args.project
    pids = {e.get("project_id") for e in events if isinstance(e, dict)}
    if not events:
        print("no events found in file; nothing ingested")
        return 0
    if len(pids) != 1 or None in pids:
        raise McError("every event must carry the same project_id (or pass --project)")
    res = store.ingest(next(iter(pids)), events)
    print(json.dumps({"project": next(iter(pids)), **res}))
    return 0


def cmd_ingest_run(args) -> int:
    """Ingest a run as signed Mission Control events (explicit operator step; the runner does not call this).

    The saved result JSON is only a POINTER (its ``plan.id``): it is unsigned and hand-editable, so nothing in it is trusted. The run
    is loaded through a signed PlanStore with the runner's evidence verification (``load_verified_run``) and the verdict is derived
    from the verified task states. Unsigned/unverifiable runs are refused."""
    from .mission_control.run_events import events_from_verified_plan, load_verified_run
    path = Path(args.file)
    if not path.is_file() or path.stat().st_size > 5_000_000:
        raise McError(f"result file not found or too large: {args.file}")
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise McError("result file is not valid JSON") from None
    plan_id = getattr(args, "plan_id", None) or (((result.get("plan") or {}).get("id")) if isinstance(result, dict) and isinstance(result.get("plan"), dict) else None)
    if not plan_id:
        raise McError("cannot tell which run to verify: pass --plan-id (the result file carries no plan id)")
    state_dir = getattr(args, "state_dir", None)
    repo = getattr(args, "repo", None)
    if not state_dir or not repo:
        raise McError("ingest-run needs --state-dir and --repo to verify the run's signed plan and evidence (unsigned results are refused)")
    plan = load_verified_run(state_dir, str(plan_id), repo)
    run_id = args.run_id or "run-" + hashlib.sha256(json.dumps(plan, sort_keys=True, default=str).encode()).hexdigest()[:12]
    events = events_from_verified_plan(plan, project_id=args.project, run_id=run_id)
    res = _store(args).ingest(args.project, events)
    print(json.dumps({"project": args.project, "run_id": run_id, "events": len(events), **res}))
    return 0


def cmd_register(args) -> int:
    store = _store(args)
    pid = args.project or (project_id_for_repo(args.repo) if args.repo else None)
    if not pid:
        raise McError("pass --project and/or --repo")
    entry = store.registry.register(pid, name=args.name, repo=args.repo, plan=args.plan, state_root=args.state_root,
                                    namespace=args.namespace, checkpoints=args.checkpoints, backlog=args.backlog)
    print(json.dumps({"project": pid, **entry}, indent=2))
    return 0


def cmd_report(args) -> int:
    store = _store(args)
    model = store.model(args.project)
    if model is None:
        raise McError(f"unknown project {args.project!r}; run 'shabi mission-control status'")
    rep = model.report()
    out = json.dumps(rep, indent=2, sort_keys=True) if args.format == "json" else report_markdown(rep)
    if args.out:
        Path(args.out).write_text(out, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(out)
    return 0


def cmd_status(args) -> int:
    store = _store(args)
    rows = store.projects()
    if args.json:
        print(json.dumps({"home": str(store.home), "projects": rows}, indent=2))
        return 0
    print(f"Mission Control home: {store.home}")
    if not rows:
        print("no projects or events recorded")
        return 0
    for r in rows:
        m = store.model(r["id"])
        s = m.summary()
        ev = s["integrity"]
        print(f"- {r['id']} [{r['mode']}] freshness={s['freshness']['status']} tasks={s['tasks']['total']} "
              f"events={ev.get('events', 0)} quarantined={ev.get('quarantined', 0)}")
        if not ev.get("events") and not m.src.plan:
            print("    no events recorded")
    return 0


def register(sub) -> None:
    p = sub.add_parser("mission-control", help="Local-first Mission Control (read-only dashboard, event ingestion, redacted reports)")
    ms = p.add_subparsers(dest="mc_cmd", required=True)
    common = argparse_common()

    x = ms.add_parser("serve", parents=[common], help="Serve the dashboard on localhost")
    x.add_argument("--port", type=int, default=None)
    x.add_argument("--host", default=None, help="bind address (loopback only unless --allow-remote)")
    x.add_argument("--demo", action="store_true", help="also serve clearly-labelled DEMO fixture data")
    x.add_argument("--enable-ingest", action="store_true", help="enable the token-protected POST ingestion endpoint (off by default)")
    x.add_argument("--allow-remote", action="store_true", help="allow a non-loopback bind (prints a warning; exposes local data)")
    x.add_argument("--allowed-host", action="append", help="extra Host header value accepted with --allow-remote")
    x.set_defaults(func=cmd_serve)

    x = ms.add_parser("ingest", parents=[common], help="Validate, redact and append events from a JSON/JSONL file")
    x.add_argument("file")
    x.add_argument("--project")
    x.set_defaults(func=cmd_ingest)

    x = ms.add_parser("ingest-run", parents=[common], help="Ingest a saved execution-runner result JSON as signed events (idempotent)")
    x.add_argument("file")
    x.add_argument("--project", required=True)
    x.add_argument("--run-id", dest="run_id", help="session id for the run (default: derived from the verified plan hash)")
    x.add_argument("--plan-id", dest="plan_id", help="plan id of the run to verify (default: plan.id in the result file)")
    x.add_argument("--state-dir", dest="state_dir", help="runner state dir that holds runs/<plan>/plan.json and evidence (required)")
    x.add_argument("--repo", help="repository the run executed in (needed to bind evidence to its identity) (required)")
    x.set_defaults(func=cmd_ingest_run)

    x = ms.add_parser("register", parents=[common], help="Register a project and where its local runtime state lives")
    x.add_argument("--project")
    x.add_argument("--name")
    x.add_argument("--repo")
    x.add_argument("--plan", help="path to the persisted plan JSON (its directory holds run.json and evidence/)")
    x.add_argument("--state-root", dest="state_root", help="runtime state root (runtime events live under projects/<namespace>/events)")
    x.add_argument("--namespace", help="runtime project namespace (see RuntimeStateService)")
    x.add_argument("--checkpoints", help="checkpoint directory")
    x.add_argument("--backlog", help="backlog.yaml path")
    x.set_defaults(func=cmd_register)

    x = ms.add_parser("report", parents=[common], help="Export a redacted report")
    x.add_argument("--project", required=True)
    x.add_argument("--format", choices=["json", "md"], default="json")
    x.add_argument("--out")
    x.set_defaults(func=cmd_report)

    x = ms.add_parser("status", parents=[common], help="Show projects, freshness and log integrity")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_status)


def argparse_common():
    import argparse
    c = argparse.ArgumentParser(add_help=False)
    c.add_argument("--home", help="Mission Control home directory (default: per-user state dir or $SHABI_MC_HOME)")
    return c
